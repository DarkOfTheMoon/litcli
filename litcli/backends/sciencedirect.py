"""ScienceDirect article reader (sciencedirect.com), read-only.

ScienceDirect has no key-free search API: the site's search UI is JavaScript-driven and the
API (``api.elsevier.com``) needs a key. What *is* fetchable without one is the article page
itself, so this backend resolves a known identifier (DOI, PII or article URL) to one item
and, when the session is entitled, to the article's PDF link.

Whether the PDF actually comes back depends on the caller's session: a subscribed, on-campus,
VPN or logged-in client gets it, an anonymous one gets a Cloudflare challenge page instead
(the one that carries ``CPE00001`` / "Are you a robot"). The backend does not log in; it accepts the cookies of a
session you already entitled in your browser (``[backends.sciencedirect] .cookie``/`.cookie_file`,
inline or Netscape ``cookies.txt``), and names what happened when they are missing or stale.

``capabilities`` is deliberately ``{"read"}`` only (like Sci-Hub) so the fulltext chain never
mistakes a ScienceDirect hit for a local-store attachment.

The markup is parsed by pure functions (:func:`normalize_key`, :func:`page_to_item`,
:func:`extract_pdf_url`) so a site change touches only the thin
adapter, and every branch is testable offline with a literal page snippet.
"""
from __future__ import annotations

import json
import re
import urllib.parse
from typing import ClassVar
from urllib.parse import urlparse

from ..errors import BadInput, BotWall, NotFound, for_status
from ..models import AcademicItem, normalize_author_name
from ._cf_gate import gate_message, load_cookie as _load_cookie, parse_cookie as _parse_cookie
from ._gated import (
    GatedBackend,
    _fields,
    _ld_fields,
    _ld_records,
    _metas,
    _title_from_tag,
    _unescaped_when_safe,
    doi_from,
    hosts_match,
)

_SITE = "https://www.sciencedirect.com"
_ARTICLE = f"{_SITE}/science/article"

# A browser-ish UA: the site treats obviously scripted clients more harshly.
_UA = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
       "Chrome/120.0 Safari/537.36 (litcli)")

_BLOCK_MSG = gate_message("ScienceDirect", "sciencedirect")


#: A bare PII: "S" + digits (an "X" checksum may appear) + more digits. Elsevier prints the
#: separators in URLs (``S0045-7825(05)00073-3``) and PIIs are also written without them.
_PII_RE = re.compile(r"^S[\dX]{4,}[0-9X]\d+$", re.I)
#: A PII embedded in an article / linkinghub URL (``/pii/<ID>``, ``/retrieve/pii/<ID>``).
_URL_PII_RE = re.compile(r"(?:/pii/|/retrieve/pii/)([A-Za-z0-9()\-]+)", re.I)
#: The two forms a downloaded PDF's own URL names the article by: a ``pii=`` query parameter and
#: the ``1-s2.0-<PII>`` path segment. A file the browser saved for you carries neither ``/pii/``
#: nor a DOI, and it is the thing in hand when the signed link is still fresh.
_QUERY_PII_RE = re.compile(r"[?&]pii=([A-Za-z0-9()\-]+)", re.I)
_ASSET_PII_RE = re.compile(r"/1-s2\.0-([A-Za-z0-9()\-]+)/", re.I)
_NON_ALNUM_RE = re.compile(r"[^A-Za-z0-9]")


def _canonical_pii(raw: str) -> str:
    """A PII with the URL separators stripped (``S0045-7825(05)00073-3`` → ``S0045782505000733``)."""
    return _NON_ALNUM_RE.sub("", raw or "").upper()

#: Hosts an Elsevier-hosted PDF may legitimately live on. ``sciencedirectassets.com`` (the PDF
#: CDN) stays out of ``_COOKIE_HOSTS``: a browser marks ``cf_clearance`` host-only too, so it
#: gets no cookie there. Add it to both lists if the CDN ever checks the session.
_ALLOWED_HOSTS = ("sciencedirect.com", "sciencedirectassets.com",
                  "elsevier.com", "elsevierhealth.com")

_PDFURL_RE = re.compile(r"""pdfUrl["']?\s*[:=]\s*["']([^"']+)["']""", re.I)
#: The PDF anchor a served article page actually carries: ``/science/article/pii/<PII>/pdfft``
#: with a session-scoped md5 token. Related-article cards on the same page carry it too, hence
#: the PII captured alongside so only the article's own link is taken.
_PDFFT_RE = re.compile(
    r"""["'](/?science/article/pii/([A-Za-z0-9()\-]+)/pdfft\?md5=[0-9a-f]{32}&(?:amp;)?pid=[^"']+)["']""",
    re.I)
#: The accepted-manuscript route of a bronze / open-archive article. It has no token of its
#: own (it is not entitlement-gated) and redirects to the file; related cards name other PIIs.
_AM_RE = re.compile(r"""/science/article/am/pii/([A-Za-z0-9()\-]+)""", re.I)
#: The PDF itself sits behind a second Elsevier acceptance gate (``craft/challenge/pdf``,
#: ``cra-ch-clearance``) that only a browser clears; a page-level session is not enough.
_PDF_GATE_MSG = ("the PDF sits behind a second ScienceDirect acceptance gate that only a "
                 "browser clears: open the article in your entitled browser and download the "
                 "PDF from there")


# --- pure helpers (no network) ---

def normalize_key(key: str) -> str:
    """Classify a key and return ``pii:<ID>`` (upper-cased) or ``doi:<DOI>``.

    Accepts a DOI, ``PII:<id>``, a bare PII, or a full ScienceDirect / linkinghub article
    URL. A DOI needs one network hop (``https://doi.org/<doi>``) before a PII is known, so
    it stays a distinct form here; :meth:`ScienceDirectBackend.get` resolves it.
    """
    k = (key or "").strip()
    if not k:
        raise BadInput("[sciencedirect] empty key")
    for prefix in ("sciencedirect/", "sciencedirect:"):
        if k.lower().startswith(prefix):
            k = k[len(prefix):].strip()
    embedded = _URL_PII_RE.search(k)
    if embedded:
        return f"pii:{_canonical_pii(embedded.group(1))}"
    for pattern in (_QUERY_PII_RE, _ASSET_PII_RE):
        found = pattern.search(k)
        if found:
            return f"pii:{_canonical_pii(found.group(1))}"
    if k.lower().startswith("pii:"):
        k = k[len("pii:"):].strip()
    if _PII_RE.match(_canonical_pii(k)):
        return f"pii:{_canonical_pii(k)}"
    doi = doi_from(k)
    if doi:
        return f"doi:{doi}"
    raise BadInput(f"[sciencedirect] not a DOI, PII or ScienceDirect URL: {key!r}")



def extract_pdf_url(page_html: str, pii: str = "") -> str:
    """Return the article's PDF link, or "" when the page carries none.

    A served article page carries no ``pdfUrl`` key: an entitled (or open-archive) article
    shows a ``pdfft?md5=…&pid=…`` anchor instead, whose md5 is a short-lived session token.
    Older/alternate markup may still carry ``pdfUrl`` (JSON or a JS literal, escaped as
    ``\\/``) or a ``citation_pdf_url`` meta; those win when present. Related-article cards on
    the same page carry both shapes as well, so when ``pii`` is given only a link naming that
    PII counts. The result must point at an Elsevier host — a third party here means the page
    handed back something unexpected. Raising on a bad host keeps that visible; an empty
    return means "not entitled / needs a login".
    """
    text = page_html or ""
    want = _canonical_pii(pii)
    raw = ""
    for match in _PDFURL_RE.finditer(text):
        candidate = _unescaped_when_safe(match.group(1))
        if not candidate:
            continue
        # The asset URL embeds the PII (``1-s2.0-<PII>/main.pdf``): a card's URL does not match.
        if not want or want in _canonical_pii(candidate):
            raw = candidate
            break
    if not raw:
        raw = _unescaped_when_safe((_metas(text).get("citation_pdf_url") or [""])[0])
    if not raw:
        first = ""
        for match in _PDFFT_RE.finditer(text):
            candidate = match.group(1)
            if not first:
                first = candidate
            if not want or _canonical_pii(match.group(2)) == want:
                raw = _unescaped_when_safe(candidate)
                break
        if not raw and not want:
            raw = _unescaped_when_safe(first)
    if not raw:
        # A bronze / open-archive article has no pdfft of its own: the page offers its accepted
        # manuscript instead, which redirects to the file. The version of record (pdfft) wins
        # above; this is the fallback when there is none.
        for match in _AM_RE.finditer(text):
            if not want or _canonical_pii(match.group(1)) == want:
                raw = _SITE + "/science/article/am/pii/" + match.group(1)
                break
    if not raw:
        return ""
    if raw.startswith("//"):
        raw = "https:" + raw
    elif raw.startswith("/"):
        raw = _SITE + raw
    if not hosts_match(raw, _ALLOWED_HOSTS):
        host = urlparse(raw).hostname or raw
        raise RuntimeError(f"[sciencedirect] PDF link is not on an Elsevier host: {host}")
    return raw


def _ld_is_this_article(rec: dict, fields: dict, want_doi: str, pii: str) -> bool:
    """Whether a JSON-LD record names this article (by the page's DOI or the key's PII).

    A related-item card ships its own record on the same page; without this check the first
    titled record wins and renames the article after a card.
    """
    got = doi_from(fields["doi"]).lower().rstrip(".")
    if got:
        return bool(want_doi) and got == want_doi
    if not pii:
        return False
    # Only the identity slots, not the whole record (which carries the abstract).
    where = rec.get("url") or rec.get("@id") or rec.get("identifier")
    return pii in _canonical_pii(where if isinstance(where, str) else json.dumps(where))


def page_to_item(page_html: str, key: str) -> AcademicItem:
    """Parse an article page into an item; ``key`` must be ``pii:<ID>``.

    A JSON-LD article/chapter record is preferred over the ``citation_*`` meta only when
    it names this article; otherwise the meta is the truth and the record may fill its gaps.
    ``dc.*`` and finally the ``<title>`` tag follow. Every field is optional — :meth:`get`
    decides what a usable record needs.
    """
    text = page_html or ""
    pii = key[len("pii:"):] if key.lower().startswith("pii:") else ""
    metas = _metas(text)
    # The arm's own name table (a PII rides beside the DOI) and raw values: the caller decides
    # what the identifier is. ``_ld_fields(raw=True)`` below is the same shape for records.
    fields = _fields(metas, raw=True, extra={
        "container": ("dc.journal",), "page": ("citation_page",)})
    want_doi = doi_from(fields["doi"]).lower().rstrip(".")
    # Parsed lazily and stopped at the first record naming this article: an article page also
    # carries one record per related-article card.
    first = matched = None
    for rec in _ld_records(text):
        cand = _ld_fields(rec, raw=True)
        if first is None:
            first = cand
        if cand["title"] and _ld_is_this_article(rec, cand, want_doi, pii):
            matched = cand
            break
    if matched is not None:
        for name, value in fields.items():  # meta may still hold something the record lacks
            if value and not matched[name]:
                matched[name] = value
        fields = matched
    elif not fields["title"] and first is not None:
        fields = first  # no identity meta at all: a record is the only source
    if not fields["title"]:
        fields["title"] = _title_from_tag(text, "ScienceDirect")
    creators = [normalize_author_name(a) for a in fields["creators"]]
    # A dc.identifier may be a doi.org URL; keep the bare DOI when it is one.
    doi = doi_from(fields["doi"]) or fields["doi"].strip()
    return AcademicItem(
        source="sciencedirect",
        key=f"pii:{pii}" if pii else key,
        title=fields["title"],
        creators=[c for c in creators if c["family"] or c["given"]],
        year=fields["year"],
        abstract=fields["abstract"],
        doi=doi,
        url=f"{_ARTICLE}/pii/{pii}" if pii else "",
        container_title=fields["container"],
        volume=fields["volume"],
        issue=fields["issue"],
        page=fields["page"],
        publisher=fields["publisher"],
        item_type="article",
        extra={"pii": pii} if pii else {},
    )


#: Hosts of the session cookies that are worth carrying (a browser cookie export lists others).
_COOKIE_HOSTS = ("www.sciencedirect.com", "linkinghub.elsevier.com", "sciencedirect.com",
                 "elsevier.com")


def parse_cookie(raw: str) -> dict[str, str]:
    """Parse a cookie header / Netscape export, keeping only Elsevier/sciencedirect rows."""
    return _parse_cookie(raw, _COOKIE_HOSTS)


def load_cookie(cookie: str = "", cookie_file: str = "") -> str:
    """The cookie string from an inline string and/or a cookie file (both merged)."""
    return _load_cookie(cookie, cookie_file, _COOKIE_HOSTS, "sciencedirect")


class ScienceDirectBackend(GatedBackend):
    """Resolve a DOI / PII / article URL to one ScienceDirect item and its PDF link.

    The site gates content behind a Cloudflare check plus an entitlement decision, neither of
    which a plain HTTP client can answer alone. A session you already entitled in your own
    browser is therefore carried in as a cookie string (``[backends.sciencedirect]
    .cookie``/``.cookie_file``) and planted in its own hosts' cookie jar, so requests look
    like that browser's session — including after a redirect.
    """

    DEFAULT_NAME = "sciencedirect"
    SITE_NAME = "ScienceDirect"
    #: A PDF download is answered by Elsevier's own second gate, not the page gate.
    PDF_GATE_MSG = _PDF_GATE_MSG
    KEY_PREFIX = "sciencedirect"
    KEY_FORMS = "a DOI, a PII or a ScienceDirect URL"
    UA = _UA
    headers: ClassVar[dict] = {
        "Accept": "text/html,application/xhtml+xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
    }
    min_interval = 0.5
    rate = 2
    COOKIE_HOSTS = _COOKIE_HOSTS
    ALLOWED_HOSTS = _ALLOWED_HOSTS
    GATE_NAME = "the ScienceDirect clearance cookie"
    BLOCK_MSG = _BLOCK_MSG

    def __init__(self, name: str = "sciencedirect", timeout: float = 30.0,
                 cookie: str = "", cookie_file: str = "", user_agent: str = "",
                 session=None, retries: int | None = None, retry_after_cap: float | None = None,
                 **_unused):
        super().__init__(name=name, timeout=timeout, cookie=cookie, cookie_file=cookie_file,
                         user_agent=user_agent, session=session, retries=retries,
                         retry_after_cap=retry_after_cap)

    def normalize_key(self, key: str) -> str:
        """Replaces the inherited constant-driven hook: the key is a PII (or a DOI awaiting a
        PII redirect), not the generic DOI-or-URL shape."""
        return normalize_key(key)

    # -- network ---------------------------------------------------------------

    def _pii_for_doi(self, doi: str) -> str:
        """Follow a DOI's redirect to its PII (Elsevier answers a ``linkinghub`` URL)."""
        url = f"https://doi.org/{urllib.parse.quote(doi, safe='/')}"
        # A 302 is the expected answer, so it must not be treated as an error.
        response = self.fetch(url, follow_redirects=False, raise_for_status=False)
        if response.status_code == 403:
            # The DOI hop is gated too: name the hop, so the 403 is not read as the article's
            # own wall, then give the wall's remedy.
            raise BotWall(f"[{self.name}] doi.org answered 403 resolving {doi} to a PII — the "
                          f"resolver hop is behind the gate: {self.BLOCK_MSG}")
        if response.status_code >= 400:
            raise for_status(response.status_code,
                             f"[{self.name}] HTTP {response.status_code} resolving DOI {doi}")
        location = response.headers.get("location", "")
        embedded = _URL_PII_RE.search(location or "")
        if not embedded:
            raise NotFound(f"[{self.name}] DOI does not resolve to a ScienceDirect article: {doi}")
        return _canonical_pii(embedded.group(1))

    def _pii(self, key: str) -> str:
        normalized = normalize_key(key)
        return self._pii_for_doi(normalized[4:]) if normalized.startswith("doi:") \
            else normalized[4:]

    def _page(self, pii: str) -> tuple[str, str]:
        """Fetch the article page as ``(html, landed url)``, a gate becoming one clear error.

        Replaces the inherited ``_page`` because the page lives at ``/pii/<id>`` rather than
        under a DOI: the resolved PII arrives here already. The shared per-key memo is kept, so
        the fulltext chain's ``get`` and ``get_attachment`` share one request; the landed URL is
        kept because a route can answer with the file itself.
        """
        hit = self._memo.get(pii)
        if hit is not None:
            return hit
        url = f"{_ARTICLE}/pii/{urllib.parse.quote(pii)}"
        answer = self._open(url)
        hit = (answer.text, str(answer.url) or url)
        self._memo[pii] = hit
        return hit

    # -- Backend ---------------------------------------------------------------

    def get(self, key: str) -> AcademicItem:
        """Fetch one article by DOI, PII or article URL and normalize it to ``pii:<ID>``.

        Replaces the inherited ``get`` because a DOI has to be resolved to a PII through its
        redirect first, and the served page has no ``pdfUrl`` key: an entitled article carries
        a ``pdfft`` anchor instead, which goes into ``attachments`` so the fulltext chain can
        take the item without a second page read.
        """
        pii = self._pii(key)
        body, _landed = self._page(pii)
        item = page_to_item(body, f"pii:{pii}")
        # A DOI key has already been resolved to this PII, so the identity holds without a
        # title; and the page records no OA signal of its own (the pdfUrl is the only one).
        return self._finish_item(item, body, f"pii:{pii}", mark_oa=False, require_title=False,
                                 identified=bool(item.doi))

    def _pdf_link(self, body: str, item: AcademicItem, landed: str) -> str:
        try:
            return extract_pdf_url(body, item.key[len("pii:"):])
        except RuntimeError:  # an odd host must not cost the metadata
            return ""

    def _target(self, key: str) -> str:
        """The PII the page is fetched by: a DOI key is resolved through its redirect first."""
        return self._pii(key)

    def extract_pdf_url(self, page_html: str, doi: str = "", want_id: str = "") -> str:
        """Elsevier's own shapes (``pdfft``, ``pdfUrl``) are this module's parser's job."""
        return extract_pdf_url(page_html, doi)

    def _key_id(self, target: str) -> str:
        """Elsevier's PDF link names the PII, not a DOI."""
        return self._ident(target)

    def _no_pdf_msg(self, landed: str) -> str:
        return (f"[{self.name}] the article page carries no PDF link "
                f"(not entitled, or the session needs an off-campus login)")

    def _not_entitled_reason(self, landed: str, response) -> str:
        return _PDF_GATE_MSG
