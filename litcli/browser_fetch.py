"""Fetching a file through the session's own tab, and the one clock its stages share.

The bytes come from the browser, never from ``httpx``: an entitlement clearance is bound to
the browser and the egress IP, so lifting the cookies out is a race. :class:`litcli.browser.
Session` keeps a thin ``download`` that hands its tab over; the wait rules are all here.
"""
from __future__ import annotations

import contextlib
import time
from pathlib import Path

from . import browser_nav
from .backends._cf_gate import is_challenge_page
from .browser_nav import PlaywrightError, PlaywrightTimeoutError, looks_like_pdf


def _still_coming(page) -> bool:
    """Whether the page is still the challenge rather than something to read.

    Mid-exchange ``content()`` raises; an unreadable page is the exchange in progress, not an
    answer, so it counts as still coming. Anything else — an inline viewer, an article page, a
    sign-in page — is a document, and a document is the answer whether the bytes are in it or
    the lack of entitlement is.
    """
    try:
        return is_challenge_page(page.content())
    except PlaywrightError:
        return True


#: The ceiling on the page work of one item. A clock cannot tell "no entitlement" from "still
#: downloading" — the document can, so the wait ends the moment the page is a document rather
#: than a challenge; this only bounds a challenge that never resolves. It is one clock for the
#: whole item (navigation, challenge, then the last-resort request), not one per stage: three
#: stages of five minutes each held a run for a quarter of an hour on a single dead link. The
#: awaited transfer itself is not timed; it ends when the artifact lands or Chrome gives up.
_DOWNLOAD_WAIT = 300.0

#: The navigation's share of :data:`_DOWNLOAD_WAIT`. It waits only for the commit, so this is
#: ample for the ones that do answer; an answer that never comes still leaves most of the clock
#: to the fallback request, which is where a dead navigation's file can still turn up.
_NAV_WAIT = 60.0

#: The least the last-resort request gets when the clock above is spent — the budget the
#: navigation had. A request cut to the leftover second is as good as not made, and it can only
#: be reached after the loop has already waited the rest out.
_FALLBACK_WAIT = 60.0

#: How long a viewer shell under the route it was asked for is given to redirect into the file
#: (~2 s in practice; a bot check in between takes longer). Past it the shell is taken as the
#: answer, so an in-place HTML refusal does not sit out the whole ceiling above.
_REDIRECT_GRACE = 30.0


#: Returned by :func:`_goto_allowing_download` when the navigation became a download.
_DOWNLOAD_STARTED = object()


def _goto_allowing_download(page, url: str, **kw):
    """``page.goto`` that survives a navigation that stops being a navigation.

    An attachment navigation raises "Download is starting" and never loads: that one is reported
    as ``_DOWNLOAD_STARTED`` so the caller knows to wait for the file. One aborted outright
    (``net::ERR_ABORTED``, what doi.org does when it hands back the file) is a plain ``None`` —
    whatever the page shows is the answer. A navigation that never gets an answer at all is a
    ``None`` too: the endpoint accepted the request, so it is still worth one direct request.
    """
    try:
        return page.goto(url, **kw)
    except PlaywrightTimeoutError:
        return None
    except PlaywrightError as e:
        message = str(e)
        if "Download is starting" in message:
            return _DOWNLOAD_STARTED
        if "ERR_ABORTED" in message:
            return None
        # A challenge under this address reloads its own document; that is the gate being
        # worked on, and the request context still gets the file once the wait is over.
        if "interrupted by another navigation" in message:
            return None
        raise


def fetch(session, url: str) -> bytes:
    """Navigate to a file URL and return its bytes.

    Whether the endpoint is still working, refused for want of entitlement, or rendering the
    file inline is written in the page, not in elapsed time: a challenge keeps it coming and
    is waited out, any other document is already the answer. An answer that is not a download
    — Chrome's inline viewer, a redirect back to `/abs/`, a sign-in page — is re-requested
    through the session's own request context, which hands back the bytes rather than the
    viewer's HTML; the caller sorts the PDF from the refusal.
    """
    page = session._page()
    # The tab is shared by every item of a run, so an address that has not moved is the
    # *previous* item's document: a navigation that died without a word leaves it up, and
    # reading it as the answer hands the previous file back for this one.
    before = page.url
    caught: list = []

    def collect(download):  # a plain function: Playwright tags handlers with an attribute
        caught.append(download)

    # The navigation takes its timeout from the context default, so it is raised here and put
    # back (the other waits of the session keep their 30 s). The artifact itself has no
    # timeout of its own and is awaited until it lands: a slow transfer is a wait, not a no.
    context = session._runtime.context
    try:
        # Inside the try: a browser closed between the page and here fails this copy, not
        # the walk.
        context.set_default_timeout(_DOWNLOAD_WAIT * 1000)
        page.on("download", collect)
        #: The whole item runs against one clock, so no stage can spend the next one's. The
        #: navigation takes its own share of it, and at most the clock whole (a test pins
        #: the clock lower than the share).
        deadline = time.monotonic() + _DOWNLOAD_WAIT
        response = _goto_allowing_download(page, url, wait_until="commit",
                                           timeout=min(_NAV_WAIT, _DOWNLOAD_WAIT) * 1000)
        settled = time.monotonic() + _REDIRECT_GRACE
        while not caught:
            # A started download leaves the previous document up, which says nothing, so it
            # is the one case that keeps waiting without looking at the page.
            if response is not _DOWNLOAD_STARTED:
                landed = page.url
                # An answered navigation -- a response, whatever it says -- put this
                # item's document in the tab even when the address string is the same as
                # it was. Only a navigation that never answered leaves the previous one.
                fresh = landed != before or response is not None
                if looks_like_pdf(landed) and fresh:
                    break  # the file itself is up, where it was sent to
                # A route can answer with the shell of its own viewer and redirect to the
                # file a moment later (`/am/pii/…` → a signed CDN address). Told apart by
                # the address having moved: a shell still under the route is a wait, a
                # document at another address is the answer (`/abs/`, a sign-in page).
                coming = _still_coming(page)
                if landed != url and fresh and not coming:
                    break
                if not coming and time.monotonic() >= settled:
                    break  # the route kept its shell: take it, it is not going to move
            left = deadline - time.monotonic()
            if left <= 0:
                break
            # Read off the nav module, not a frozen import: one patch point governs both paths.
            page.wait_for_timeout(min(browser_nav._CHALLENGE_POLL, left) * 1000)
        if caught:
            saved = caught[0].path  # a str already on the offline stand-in
            return Path(saved() if callable(saved) else saved).read_bytes()
        # The bytes come from the address the navigation landed on: the route it started at
        # answers a bare request with its bot check, the file's own address does not.
        landed = page.url
        fresh = landed != before or response is not None
        target = landed if fresh and looks_like_pdf(landed) else url
        # The request context ignores the setting above and keeps its own 30 s, so its
        # timeout is named here: the clock's remainder, but never less than what the
        # navigation itself was given — by this point the loop may have spent it all.
        answer = context.request.get(
            target, headers={"Accept": "application/pdf"},
            timeout=max(_FALLBACK_WAIT, deadline - time.monotonic()) * 1000)
        return answer.body()
    finally:
        with contextlib.suppress(PlaywrightError):
            context.set_default_timeout(None)  # back to the library default
            page.remove_listener("download", collect)
