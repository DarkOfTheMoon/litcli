"""The shared shape of the *guarded* publisher readers.

ACM, APS, IOP, Taylor & Francis, AIAA (Cloudflare managed challenge) and IEEE Xplore (AWS WAF,
and now F5's traffic shield) serve the article only to a session that got past the site's bot
gate — and, beyond it, only to a session the user entitled in their own browser. They share
one body of logic: the key shapes, the Highwire ``citation_*`` page parse, the PDF link pick
and the OA marker.

What stays with a subclass is only what is site-specific: its host, its URL shapes, its PDF
path, its title suffix, and — where a site differs — a hook override. The page parse and the
PDF pick are module-level pure functions so a site module can expose them under its own name
(some are bound with the site's constants) and every branch stays testable offline.

The gate itself (``_open``, the memo, the refusal reason rebased to :class:`BotWall` /
:class:`Paywalled`) lives in :class:`~litcli.backends._entitled.EntitledBackend`; this layer
adds only the constant-driven page fetch, the item read and the PDF download. The page parsers
it and the arms bind are in :mod:`litcli.backends._parse`, re-exported here so an arm has one
import home.
"""
from __future__ import annotations

import re
import urllib.parse
from typing import ClassVar, NoReturn

from .. import provenance
from ..browser import looks_like_pdf
from ..errors import BotWall, NotFound, Paywalled, Unavailable
from ..models import AcademicItem
from ..transport import HttpError
from ._cf_gate import gate_message, waf_gate_message
from ._entitled import EntitledBackend
from ._parse import (
    _DOI_FIND_RE as _DOI_FIND_RE,
    _DOI_PREFIX_RE as _DOI_PREFIX_RE,
    _DOI_RE as _DOI_RE,
    _DOI_TAIL as _DOI_TAIL,
    _FORMS_TAG_RE as _FORMS_TAG_RE,
    _META_NAMES as _META_NAMES,
    _SUBTITLE_RE as _SUBTITLE_RE,
    _TAG_RE as _TAG_RE,
    _TITLE_SEP_RE as _TITLE_SEP_RE,
    _TITLE_TAG_RE as _TITLE_TAG_RE,
    _WS_RE as _WS_RE,
    OA_MARKERS as OA_MARKERS,
    OA_RE as OA_RE,
    _as_list as _as_list,
    _clean_doi as _clean_doi,
    _creators_from_ld as _creators_from_ld,
    _dc_fields as _dc_fields,
    _fields as _fields,
    _first as _first,
    _ld_fields as _ld_fields,
    _ld_record as _ld_record,
    _ld_records as _ld_records,
    _mentions as _mentions,
    _metas as _metas,
    _pages as _pages,
    _record_doi as _record_doi,
    _text as _text,
    _title_from_tag as _title_from_tag,
    _unescaped_when_safe as _unescaped_when_safe,
    doi_from as doi_from,
    extract_pdf_url as extract_pdf_url,
    hosts_match as hosts_match,
    is_open_access as is_open_access,
    normalize_key as normalize_key,
    page_to_item as page_to_item,
)

#: A browser-ish default UA: a challenge is bound to the UA that cleared it.
_DEFAULT_UA = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
               "Chrome/131.0 Safari/537.36")

#: The cookie that actually carries the clearance, named in the construction error.
_GATE_NAMES = {
    "cf": "the Cloudflare clearance cookie (cf_clearance)",
    "waf": "the WAF token cookies (aws-waf-token, or F5's TS*/incap_ses_*)",
}


class GatedBackend(EntitledBackend):
    """Base for a reader on a bot-gated site the user clears in their own browser.

    The clearance cookie is bound to the browser's ``user_agent`` and its egress IP, so the two
    travel together and a missing one is a construction error. Every page request goes through
    :meth:`_open`, which turns a challenge into :class:`BotWall`; the PDF download judges the
    same way (:class:`Unavailable`) and reports an entitled-but-refused answer as
    :class:`Paywalled`.
    """

    #: The cookie name in the construction error (derived from GATE_KIND if blank).
    GATE_NAME = ""
    #: The publisher's name in the gate message.
    SITE_NAME = ""
    #: The site base URL (for a redirect/check message and the PDF rewrite).
    SITE = ""
    #: Hosts the cookie export may carry (defaults to ``ALLOWED_HOSTS`` when left empty).
    COOKIE_HOSTS: ClassVar[tuple[str, ...]] = ()
    #: An item URL on this site; a DOI embedded in a ``/doi/`` path; an anchor path that is a PDF.
    URL_RE: ClassVar[re.Pattern | None] = None
    EMBEDDED_DOI_RE: ClassVar[re.Pattern | None] = None
    PDF_PATH_RE: ClassVar[re.Pattern | None] = None
    #: The last-resort PDF URL (``{site}``/``{doi}`` filled in).
    PDF_URL_TEMPLATE = ""
    #: The item id in a landed URL, for correlating the PDF anchor with this item.
    ITEM_ID_RE: ClassVar[re.Pattern | None] = None
    #: The documented key forms, spelled into the bad-key message; the message's tag is the
    #: ``", <prefix>:"`` form the string names (a subclass that overrides ``normalize_key``
    #: outright, as ScienceDirect does, never reads it).
    KEY_FORMS = "a DOI or an article URL"
    #: The ``source``/prefix name (``acm:``, ``acm/``, ``doi:``).
    KEY_PREFIX = ""
    #: What the site calls itself in a page-title suffix.
    TITLE_SUFFIX = ""
    #: True where the page names its PDF link even without a session (SpringerLink, Cambridge).
    ANONYMOUS_PAGES = False
    #: The default backend name (the registry passes it, a bare construction does not).
    DEFAULT_NAME = ""
    UA = _DEFAULT_UA
    headers: ClassVar[dict] = {
        "Accept": "text/html,application/xhtml+xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
    }
    #: Hold a page-per-second slot; ``rate`` allows a four-request burst from the limiter.
    min_interval = 1.0
    rate = 4

    def __init__(self, name: str = "", timeout: float | None = None,
                 delay: float | None = None, cookie: str = "", cookie_file: str = "",
                 user_agent: str = "", session=None,
                 retries: int | None = None, retry_after_cap: float | None = None, **_unused):
        name = name or self.DEFAULT_NAME
        self.GATE_NAME = self.GATE_NAME or _GATE_NAMES.get(self.GATE_KIND, "") \
            or "the session cookie"
        if not self.BLOCK_MSG:
            self.BLOCK_MSG = self._gate_message(name)
        super().__init__(name=name, timeout=timeout, delay=delay, cookie=cookie,
                         cookie_file=cookie_file, user_agent=user_agent, session=session,
                         retries=retries, retry_after_cap=retry_after_cap)

    def _gate_message(self, name: str) -> str:
        if self.GATE_KIND == "waf":
            return waf_gate_message(self.SITE_NAME, name)
        return gate_message(self.SITE_NAME, name)

    # -- pure-function bindings ------------------------------------------------

    def normalize_key(self, key: str) -> str:
        return normalize_key(key, url_re=self.URL_RE, forms=self.KEY_FORMS,
                             embedded_doi_re=self.EMBEDDED_DOI_RE,
                             fallback_tag=self.KEY_PREFIX)

    def item_id(self, url: str) -> str:
        # The whole URL, not just its path: a site may carry the id in the query.
        match = self.ITEM_ID_RE.search(url or "") if self.ITEM_ID_RE else None
        return match.group(1) if match else ""

    def is_open_access(self, page_html: str) -> bool:
        """The shared marker set (a site with another marker overrides this)."""
        return is_open_access(page_html)

    def extract_pdf_url(self, page_html: str, doi: str = "", want_id: str = "") -> str:
        return extract_pdf_url(page_html, doi=doi, want_id=want_id, site=self.SITE,
                               pdf_path_re=self.PDF_PATH_RE, template=self.PDF_URL_TEMPLATE,
                               hosts=self.ALLOWED_HOSTS, tag=self.KEY_PREFIX)

    def item_type(self, url: str, key: str = "") -> str:
        """The item type for a landed URL (a site that has more than articles overrides it)."""
        return "article"

    def _target(self, key: str) -> str:
        """What :meth:`_page` is called with (a site whose key needs resolving overrides it).

        The default is the normalized key itself: a DOI-key site's page fetch already knows
        both key shapes, so the target is the key.
        """
        return self.normalize_key(key)

    def _key_id(self, target: str) -> str:
        """The id the page's PDF link has to name (empty when the key names none of its own)."""
        return doi_from(target)

    def _ident(self, normalized: str) -> str:
        """The site's own id out of a normalized key (what follows ``doi:`` or ``url:``)."""
        return normalized.split(":", 1)[-1]

    def _no_such_item(self, key: str, e: HttpError) -> NoReturn:
        """Answer 404/410 as :class:`NotFound` and re-raise the rest (both read paths share it).

        It never returns, so a caller's ``except HttpError`` needs no ``raise`` of its own.
        """
        if e.status in (404, 410):
            raise NotFound(f"[{self.name}] no such item: {key}") from e
        raise e

    def _tdm_pdf(self, normalized: str) -> tuple[bytes | None, str]:
        """A token API that can serve the bytes with no page at all (default: none)."""
        return None, ""

    def _no_pdf_msg(self, landed: str) -> str:
        """The refusal when the item page names no PDF link."""
        return f"[{self.name}] the item page carries no PDF link: {landed}"

    def _pdf_link(self, body: str, item: AcademicItem, landed: str) -> str:
        """The page's PDF link, or "" (an unexpected host must not cost the metadata)."""
        try:
            return self.extract_pdf_url(body, item.doi, self.item_id(landed))
        except RuntimeError:
            return ""

    def _finish_item(self, item: AcademicItem, body: str, landed: str, *,
                     mark_oa: bool = True, require_title: bool = True,
                     identified: bool = True) -> AcademicItem:
        """Guard a sign-in wall, attach the PDF link and, when the page says so, mark the item OA.

        The one tail every ``get`` shares. ``mark_oa`` is off for a site that records no
        open-access signal, ``require_title`` for one whose identity can be complete without a
        title (ScienceDirect resolves a DOI to its PII, so an untitled page still has one).
        ``identified`` says whether anything identifies the item at all: a page that had to be
        keyed by its own URL and carries no DOI is still identified by that key.
        """
        if not item.title and (require_title or not identified):
            raise RuntimeError(f"[{self.name}] could not parse the item page: {landed}")
        self._guard_sign_in(body, landed, item.title)
        pdf_url = self._pdf_link(body, item, landed)
        if pdf_url:
            item.attachments = [pdf_url]
        if mark_oa and self.is_open_access(body) and not self._short_page(landed):
            # The chain labels the hit from this: an open-access item is not a subscription
            # copy, so its note and its "needs a session" advice would both be wrong. A licence
            # block on the paywalled *short* page can be a related-item card's, hence the check.
            item.extra = {**item.extra, "open_access": True}
            item.access = provenance.OA
        return item

    def page_to_item(self, page_html: str, key: str, url: str = "") -> AcademicItem:
        return page_to_item(page_html, key, url, source=self.name, title_suffix=self.TITLE_SUFFIX,
                            item_type=lambda u, k: self.item_type(u, k))

    # -- network ---------------------------------------------------------------

    def _page(self, normalized: str) -> tuple[str, str]:
        """Fetch the item page as ``(html, landed url)``, turning a gate into one clear error.

        ``normalized`` is an already-normalized key (:meth:`normalize_key`); the callers
        normalize once and pass the result. The page is memoized per key: the PDF download and
        the item read share one request. A DOI goes through ``doi.org``; the landed URL is kept
        because the item id in it is not derivable from the DOI.
        """
        hit = self._memo.get(normalized)
        if hit is not None:
            return hit
        if normalized.startswith("url:"):
            url = normalized[len("url:"):]
        else:
            url = f"https://doi.org/{urllib.parse.quote(normalized[len('doi:'):], safe='/')}"
        response = self._open(url)  # a gate is turned into BotWall; 404 propagates
        landed = str(response.url) or url
        if not self.matches_url(landed) and not looks_like_pdf(landed):
            # A route may serve the file itself from a CDN host; that is this item, not a miss.
            raise NotFound(f"[{self.name}] DOI does not resolve to an {self.SITE_NAME} item: "
                           f"{normalized}")
        self._memo[normalized] = (response.text, landed)
        return response.text, landed

    # -- Backend ---------------------------------------------------------------

    def get(self, key: str) -> AcademicItem:
        """Fetch one item by DOI or URL and, when the page names one, its PDF link.

        A 404 is turned into :class:`NotFound` so a search treating the key as a candidate
        yields nothing instead of an error.
        """
        normalized = self._target(key)
        try:
            body, landed = self._page(normalized)
        except HttpError as e:
            self._no_such_item(key, e)
        item = self.page_to_item(body, normalized, landed)
        pdf_landing = looks_like_pdf(landed)
        if pdf_landing and not item.doi and doi_from(normalized):
            # The route served the file, so there is no page to parse a title off: the key's own
            # DOI is the identity, and it lets the item through without one.
            item.doi = doi_from(normalized)
        if normalized.startswith("url:") and item.doi:
            # The URL named only an internal id; the page named the real identity, which also
            # becomes the memo key so the PDF download reuses this page.
            item.key = f"doi:{item.doi}"
            self._memo[f"doi:{item.doi}"] = (body, landed)
        return self._finish_item(item, body, landed, require_title=not pdf_landing,
                                 identified=bool(item.doi) or pdf_landing)

    def get_attachment(self, key: str) -> bytes:
        """Download the item PDF (only a session the site lets through serves it).

        The order is the item's: a token API that serves bytes without a page, then the page
        itself. A gated page is the one failure that is reported differently when the token
        route answered (its own refusal is the useful text then), so the gate case is caught
        around both steps.
        """
        target = self._target(key)
        data, why = self._tdm_pdf(target)
        if data is not None:
            return data
        try:
            page, landed = self._page(target)
        except HttpError as e:
            self._no_such_item(key, e)
        except BotWall:
            if not why:
                raise
            raise Unavailable(why) from None
        try:
            # A route that landed on the file itself needs no link picked out of it.
            url = landed if looks_like_pdf(landed) \
                else self.extract_pdf_url(page, self._key_id(target), self.item_id(landed))
        except RuntimeError:  # the link was on an unexpected host: the token's word is better
            if not why:
                raise
            raise Unavailable(why) from None
        if not url:
            raise Paywalled(why or self._no_pdf_msg(landed))
        try:
            return self._gated_download(url, page, landed)
        except HttpError as e:
            self._no_such_item(key, e)
        except Unavailable:
            if not why:
                raise
            raise Unavailable(why) from None
