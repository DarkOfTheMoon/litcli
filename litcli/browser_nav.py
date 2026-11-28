"""Reading a page through the session's own tab: navigate, wait the challenge out, report.

The bodies here are the page path's whole story; :class:`litcli.browser.Session` keeps thin
methods that hand over its tab, so a caller still reads ``session.page(url)`` and the patch
points stay on the session. The Playwright names live here because this is where a page
failure first means something: an exchange still in progress or a browser that went away.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from urllib.parse import urlparse

from .backends._cf_gate import is_challenge_page

try:  # optional dependency: the module stays importable without Playwright
    from playwright._impl._errors import TargetClosedError  # not exported by sync_api
    from playwright.sync_api import Error as PlaywrightError, TimeoutError as PlaywrightTimeoutError
except ImportError:  # pragma: no cover - exercised through the missing-Playwright test
    class PlaywrightTimeoutError(Exception):  # type: ignore[no-redef]
        """Stand-in so the download path reads the same either way."""

    PlaywrightError = OSError  # type: ignore[misc]
    TargetClosedError = OSError  # type: ignore[misc]


def _site_root(url: str) -> str:
    """The origin of ``url`` (scheme + host), the page a sign-in clears first."""
    return urlparse(str(url or ""))._replace(path="/", query="", fragment="").geturl()


def looks_like_pdf(url: str) -> bool:
    """True when ``url`` is a file's own address.

    After a navigation lands on a PDF, Chrome keeps that file's address in the page URL: it is
    how a route that turned into the file is told from one that bounced back to a page (``/abs/``,
    a sign-in page), and where the bytes then come from.
    """
    return urlparse(str(url or "")).path.lower().endswith(".pdf")


#: A managed challenge replaces itself in about ten seconds here; give it that and more, up to
#: the navigation timeout -- a challenge answered with a re-navigation before it finishes is
#: answered one load too early.
_CHALLENGE_WAIT = 30.0
_CHALLENGE_POLL = 0.5

#: Warm-up cycles a challenge on the user's profile gets. The clearance the root sets lands
#: on the load after it, so a single cycle can come back challenged; a second is what a
#: bare re-run of the command would have given it, without the caller having to know.
_WARM_CYCLES = 2


@dataclass
class PageResponse:
    """What a page navigation hands back -- the fields callers of a page need.

    Shaped like the ``httpx`` response the HTTP path returns, so a reader can switch between the
    two without caring which one it got: the same ``status``/``status_code``, ``text``,
    ``content``, ``url`` and ``headers``. ``history`` is empty (the browser follows redirects
    inside ``goto`` and only the landing is observable).
    """

    status: int
    text: str
    url: str
    headers: dict[str, str] = field(default_factory=dict)

    @property
    def status_code(self) -> int:
        return self.status

    @property
    def content(self) -> bytes:
        return self.text.encode("utf-8", "replace")

    @property
    def history(self) -> tuple:
        return ()


def navigate(session, url: str) -> PageResponse:
    """Navigate and hand back the answer, warming the site root when a challenge survives.

    On the user's own profile a challenge that survives the retry gets warm-up cycles: the
    site root, then the address again. The challenge rides the signed-in chain, so the
    root's own exchange sets the clearance the article then loads with.
    """
    answer = session._navigate(url)
    page = session._page()
    for _ in range(_WARM_CYCLES):
        if not (session._user_profile and is_challenge_page(answer.text)):
            break
        try:
            session._goto(page, _site_root(url))
            session._settle(page)
        except PlaywrightError:
            pass  # the challenge reloads its own document over the warm-up; the address tries
        answer = session._navigate(url)
    return answer


def navigate_once(session, url: str) -> PageResponse:
    """Navigate and hand back the answer (a gate page included; it is not an error here).

    A challenge that solves itself is waited out first: the first paint is the
    interstitial, not the answer -- it is replaced by the page on its own a few seconds
    later, and judging the first paint makes every gated host read as unusable while it is
    one automatic reload away from the article. A challenge still up after the wait earns
    one more navigation: the clearance the exchange sets belongs to the next load.
    """
    page = session._page()
    before = page.url  # a shared tab: an address that does not move is the last item's
    response = session._goto(page, url)
    text = session._settle(page)
    if is_challenge_page(text):
        try:
            response = session._goto(page, url) or response
            text = session._settle(page)
        except PlaywrightError:
            pass  # keep the gated answer already in hand
    # The redirect target, not the address asked for: the route may have become the file.
    # A navigation that never answered leaves the tab on the previous item's address --
    # that address is where the text in hand came from, so the caller's own url is the
    # honest answer once the tab has not moved.
    landed = page.url or (response.url if response is not None else url)
    if response is None and page.url == before:
        landed = url
    status = response.status if response is not None else 403
    if looks_like_pdf(landed) or (text and not is_challenge_page(text)):
        # The solved document where the interstitial answered, or the file itself: both are
        # the answer, and a viewer's shell is not an error page.
        status = 200
    return PageResponse(status=status, text=text, url=landed,
                        headers=dict(response.headers) if response is not None else {})


def goto(page, url: str):
    """Navigate, waiting only for the DOM.

    A managed challenge keeps a subresource open for longer than the navigation timeout, so
    `load` never fires while the page is already usable; waiting for `load` reports that
    host as one that never answered. A timeout is not fatal here either: the document may
    still have arrived, and the settle loop reads whatever is there.
    """
    try:
        return page.goto(url, wait_until="domcontentloaded")
    except PlaywrightTimeoutError:
        return None
    except PlaywrightError as e:
        # A challenge reloads its own document over the navigation; that is the exchange
        # in progress, and the settle loop reads whatever document is in hand after it.
        if "ERR_ABORTED" not in str(e) and "interrupted by another navigation" not in str(e):
            raise
        return None


def settle(page) -> str:
    """Read the document until the challenge is gone, or the wait runs out.

    Mid-exchange the document is being replaced and ``content()`` raises "the page is
    navigating and changing the content"; an unreadable page is the challenge still in
    progress, not an answer, so it is read again rather than escaped.
    """
    text = ""
    deadline = time.monotonic() + _CHALLENGE_WAIT
    while True:
        try:
            text = page.content()
            challenged = is_challenge_page(text)
        except PlaywrightError:
            challenged = True
        if not challenged or time.monotonic() >= deadline:
            return text
        time.sleep(_CHALLENGE_POLL)
