"""The page parsers shared by the gated arms (pure functions, no network).

Every arm reads the same Highwire ``citation_*`` / JSON-LD / ``dc.*`` page into one
:class:`~litcli.models.AcademicItem`, picks its PDF link out of that page, and normalises its
key. Those readers are pure and identical across sites, so they live here; an arm binds the
site's own constants (its PDF path, its title suffix) and exposes the reader under its name.
:mod:`litcli.backends._gated` re-exports the set and adds the backend class.
"""
from __future__ import annotations

import html as html_mod
import json
import re
import urllib.parse
from urllib.parse import urlparse

from ..errors import BadInput
from ..models import AcademicItem, extract_year, normalize_author_name
from ._cf_gate import metas as _metas

_TITLE_TAG_RE = re.compile(r"<title\b[^>]*>(.*?)</title>", re.S | re.I)
#: How a library-platform ``<title>`` separates its parts (a pipe, or a spaced dash).
_TITLE_SEP_RE = re.compile(r"\s*\|\s*|\s+[—–]\s+")
#: A subtitle segment (``Part II``, ``Volume 3``, a roman numeral) is content, not site chrome.
_SUBTITLE_RE = re.compile(
    r"^(?:part|volume|vol|chapter|section|appendix|supplement|no|number)\b"
    r"|^[IVXLCDM]{1,6}$", re.I)
_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")
#: A JSON-LD block: the reader-type script the article parsers mine for fields.
_LD_RE = re.compile(
    r'<script\b[^>]*type=["\']application/ld\+json["\'][^>]*>(.*?)</script>', re.S | re.I)

#: A DOI after any of the accepted prefixes (``doi:``, a ``doi.org`` URL, the site's own
#: ``name:``/``name/`` form), which may stack.
_DOI_PREFIX_RE = re.compile(
    r"^(?:(?:https?://(?:dx\.)?doi\.org/|doi:\s*|[a-z]+[:\/]\s*)\s*)+", re.I)
_DOI_RE = re.compile(r"^10\.\d{4,9}/[^\s?#]+$")
#: A DOI in running text (a ``doi.org`` hop leaves the host before it).
_DOI_FIND_RE = re.compile(r"10\.\d{4,9}/[^\s?#]+")
#: Characters a DOI picks up from running text / a URL tail but does not own.
_DOI_TAIL = ".,;:)]}/"
#: The site prefix a documented-forms string names: the ``acm`` in ``", acm:<DOI> "``.
_FORMS_TAG_RE = re.compile(r",\s*([^,\s:]+):")

#: Every marker of an open-access item: the licence wording, or the site's own badge class
#: (IEEE/IOP stamp ``open-access`` on the *document's* badge only; their nav says "Open
#: Access" on every page but carries no such class). The bare ``creative-commons__description``
#: *class* is not enough on its own: related-item cards on the same page carry that class too,
#: so the block must also say what it is. A parameterised set keeps the marker in one place.
OA_MARKERS = ("is an open access article",
              r"creative-commons__description[^>]*>\s*this (?:is|article)",
              "distributed under the terms of the creative commons",
              r"""class=["'][^"']*\bopen-access""")
OA_RE = re.compile("|".join(OA_MARKERS), re.I)


def is_open_access(page_html: str) -> bool:
    """True when the page carries one of the open-access markers.

    Module-level so a test can call the check without an instance; the class method is the
    same check.
    """
    return bool(OA_RE.search(page_html or ""))


def hosts_match(url: str, hosts: tuple[str, ...]) -> bool:
    """True when ``url``'s host is one of ``hosts`` (or a subdomain of one)."""
    host = (urlparse(url).hostname or "").lower()
    return any(host == s or host.endswith("." + s) for s in hosts)


def _unescaped_when_safe(url: str) -> str:
    return html_mod.unescape((url or "").replace("\\/", "/")).strip()


def _mentions(text: str, needle: str) -> bool:
    """True when ``needle`` occurs in ``text`` as a whole token.

    Used to tell this item's own PDF anchor from a related-item card's: both carry a DOI or an
    internal id, and only the exact one matches. A dot *and more digits* after the match also
    counts as "inside" a longer DOI (``10.1145/1`` must not match ``10.1145/1.2``), while a
    dot before a suffix is a real boundary (``…/10.1063/5.0123456.pdf``).
    """
    start = text.find(needle)
    while start != -1:
        before = text[start - 1] if start else ""
        end = start + len(needle)
        after = text[end] if end < len(text) else ""
        longer = after == "." and text[end + 1:end + 2].isdigit()
        if not before.isalnum() and not after.isalnum() and not longer:
            return True
        start = text.find(needle, start + 1)
    return False


def _text(value) -> str:
    """Strip tags/entities and collapse whitespace."""
    return _WS_RE.sub(" ", html_mod.unescape(_TAG_RE.sub(" ", str(value or "")))).strip()


def _pages(first: str, last: str, single: str) -> str:
    """The page range from a first/last pair, else the one page string the site prints.

    The explicit pair wins; then the site's own rendered range (it is more than a first page
    can say); a lone first page is the last resort. The parts are stripped first: a meta value
    arrives with the page's own whitespace.
    """
    first, last, single = first.strip(), last.strip(), single.strip()
    if first and last and last != first:
        return f"{first}-{last}"
    return single or first


def _title_from_tag(page_html: str, title_suffix: str = "") -> str:
    """The page's ``<title>`` as an item title, or "" when it has none.

    A library-platform title tag is ``<title> | <journal> | <site>``: drop the site and journal
    chrome, but keep a subtitle segment (``| Part II``) — that one is content, and a greedy
    tail strip used to eat it along with the rest. Only a *trailing* site name is chrome, so a
    dash inside the title itself survives.
    """
    title_tag = _TITLE_TAG_RE.search(page_html or "")
    if not title_tag:
        return ""
    title = _text(title_tag.group(1))
    if not title_suffix:
        return title
    title = re.sub(rf"\s*(?:[|—–-]\s*)?{re.escape(title_suffix)}\s*$", "", title, flags=re.I)
    segments = [s.strip() for s in _TITLE_SEP_RE.split(title) if s.strip()]
    while len(segments) > 1 and not _SUBTITLE_RE.match(segments[-1]):
        segments.pop()
    return " | ".join(segments).strip()


def _first(metas: dict[str, list[str]], *names: str) -> str:
    """The first non-blank value under any of ``names``, or "".

    A meta value of only spaces is no value: the caller wants the next name, not the blank.
    """
    for name in names:
        values = metas.get(name) or []
        if values and values[0].strip():
            return values[0]
    return ""


def _as_list(value) -> list:
    """A JSON-LD value as a list: a lone object or scalar is one item, ``None`` is none."""
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


#: The shared meta-name table, in priority order; ``dc.*`` is every site's last resort.
_META_NAMES = {
    "title": ("citation_title", "dc.title"),
    "container": ("citation_journal_title", "citation_conference_title", "citation_inbook_title",
                  "citation_book_title", "dc.source"),
    "volume": ("citation_volume",),
    "issue": ("citation_issue",),
    "page": ("citation_firstpage", "citation_lastpage", "citation_pages"),
    "year": ("citation_publication_date", "citation_online_date", "citation_date",
             "citation_year", "dc.date"),
    "doi": ("citation_doi", "dc.identifier"),
    "abstract": ("citation_abstract", "dc.description"),
    "publisher": ("citation_publisher", "dc.publisher"),
}


def _fields(metas: dict[str, list[str]], *, extra: dict[str, tuple[str, ...]] | None = None,
            override: dict[str, tuple[str, ...]] | None = None,
            raw: bool = False, csl_creators: bool = False) -> dict:
    """Read the item fields out of ``citation_*`` meta, falling back to ``dc.*``.

    The knobs cover what the arms differ in. ``extra`` widens one field's name table with the
    site's own spellings, tried after the shared ones (Elsevier prints ``citation_page`` and
    ``dc.journal``); a bare string is one name. ``override`` replaces the shared table for one
    field, for an arm whose platform names the shared order would lose against (SpringerLink
    and Wiley file the journal and the publication date under names this table reads first,
    so their own names have to go ahead of it). ``raw`` keeps the ``doi``/``publisher`` values
    verbatim, for a site whose identifier may be an internal id (a PII) and whose caller
    decides what it holds.
    ``csl_creators`` returns author name dicts instead of the page's strings, for an arm that
    hands the list straight to the item.
    """
    extra = {key: (value,) if isinstance(value, str) else value
             for key, value in (extra or {}).items()}
    names = {key: (*((override or {}).get(key) or shared), *(extra.get(key) or ()))
             for key, shared in _META_NAMES.items()}
    creators = [a for a in (metas.get("citation_author")
                            or metas.get("dc.creator") or []) if a.strip()]
    return {
        "title": _text(_first(metas, *names["title"])),
        "creators": [normalize_author_name(a) for a in creators] if csl_creators else creators,
        "container": _text(_first(metas, *names["container"])),
        "volume": _text(_first(metas, *names["volume"])),
        "issue": _text(_first(metas, *names["issue"])),
        # The page table reads first, last, then the site's own rendered forms.
        "page": _pages(_first(metas, names["page"][0]), _first(metas, names["page"][1]),
                       _first(metas, *names["page"][2:])),
        "year": extract_year(_first(metas, *names["year"])),
        "doi": _first(metas, *names["doi"]) if raw else doi_from(_first(metas, *names["doi"])),
        "abstract": _text(_first(metas, *names["abstract"])),
        "publisher": (_first(metas, *names["publisher"]) if raw
                      else _text(_first(metas, *names["publisher"]))),
    }


# --- JSON-LD and Dublin Core readers (pure; shared with the three JSON-LD arms) ---

def _ld_records(page_html: str):
    """Yield each JSON-LD record on the page that describes a scholarly article or chapter."""
    for blob in _LD_RE.findall(page_html or ""):
        try:
            data = json.loads(blob.strip())
        except (ValueError, TypeError):
            continue
        for rec in _as_list(data):
            if not isinstance(rec, dict):
                continue
            kinds = " ".join(str(t) for t in _as_list(rec.get("@type"))).lower()
            if "article" in kinds or "chapter" in kinds:
                yield rec


def _record_doi(rec: dict) -> str:
    """The bare DOI a JSON-LD record names, or ""."""
    for cand in _as_list(rec.get("identifier")):
        if isinstance(cand, dict):
            cand = cand.get("value")
        doi = doi_from(str(cand or ""))
        if doi:
            return doi
    return ""


def _ld_record(page_html: str, want: str = "") -> dict:
    """The best scholarly record: one naming ``want`` if there is one, else the first.

    A page can carry a related-work record ahead of its own (``NewsArticle``/``Article`` both
    count as scholarly), so a record of another DOI must not win just by coming first. A
    reader that validates each record itself takes :func:`_ld_records` instead.
    """
    fallback = {}
    for rec in _ld_records(page_html):
        if want and _record_doi(rec).lower().rstrip(".") == want:
            return rec
        fallback = fallback or rec
    return fallback


def _creators_from_ld(rec: dict) -> list[dict[str, str]]:
    """The record's authors as CSL name dicts (a plain string author counts as a name)."""
    creators = []
    for author in _as_list(rec.get("author")):
        if isinstance(author, dict):
            name = _text(author.get("name")) or " ".join(
                p for p in (author.get("givenName"), author.get("familyName")) if p)
            if name:
                creators.append(normalize_author_name(name))
        elif isinstance(author, str) and author.strip():
            creators.append(normalize_author_name(author))
    return creators


def _ld_fields(rec: dict, *, raw: bool = False) -> dict:
    """Read the fields we keep out of one JSON-LD record.

    ``raw`` is the Elsevier shape: its identifier is a PII as often as a DOI and its creator
    objects split the name, so the values stay strings, the given/family pair is joined here,
    and ``pagination`` is read as the rendered page form. The DOI's own reading is the caller's.
    """
    part = rec.get("isPartOf") if isinstance(rec.get("isPartOf"), dict) else {}
    publisher = rec.get("publisher")
    if isinstance(publisher, dict):
        publisher = publisher.get("name")
    identifier = rec.get("identifier") or rec.get("doi") or ""
    if isinstance(identifier, list):  # schema.org allows an array; the first value is the DOI
        identifier = identifier[0] if identifier else ""
    if isinstance(identifier, dict):
        identifier = identifier.get("value") or ""
    if raw:
        creators = []
        for author in _as_list(rec.get("author")):
            name = (author.get("name") or " ".join(
                p for p in (author.get("givenName"), author.get("familyName")) if p)
                if isinstance(author, dict) else str(author))
            if name and str(name).strip():
                creators.append(str(name))
    else:
        creators = _creators_from_ld(rec)
    return {
        "title": _text(rec.get("headline") or rec.get("name")),
        "creators": creators,
        "abstract": _text(rec.get("description") or rec.get("abstract")),
        "doi": str(identifier or "") if raw else _record_doi(rec),
        "container": _text(part.get("name")),
        "volume": _text(part.get("volumeNumber")),
        "issue": _text(part.get("issueNumber")),
        "page": _pages(str(rec.get("pageStart") or ""), str(rec.get("pageEnd") or ""),
                       str(rec.get("pagination") or "")),
        "publisher": str(publisher or "") if raw else _text(publisher),
        "year": extract_year(str(rec.get("datePublished") or "")),
    }


def _dc_fields(metas: dict[str, list[str]]) -> dict:
    """Read the fields we keep out of ``dc.*`` meta (the last resort before the title tag)."""
    return {
        "title": _text(_first(metas, "dc.title")),
        "creators": [normalize_author_name(a) for a in metas.get("dc.creator") or []
                     if a.strip()],
        "abstract": _text(_first(metas, "dc.description")),
        "doi": doi_from(_first(metas, "dc.identifier")),
        "container": _text(_first(metas, "dc.source")),
        "volume": "",
        "issue": "",
        "page": "",
        "publisher": _text(_first(metas, "dc.publisher")),
        "year": extract_year(_first(metas, "dc.date")),
    }


# --- key normalization (a pure function; the site passes its own shapes) ---

def _clean_doi(value: str) -> str:
    """Decode a DOI, cut a query/fragment off it and drop the separators text trails along."""
    return urllib.parse.unquote(
        re.split(r"[?#\s]", value or "", maxsplit=1)[0]).rstrip(_DOI_TAIL)


def doi_from(key: str, *, prefix_re: re.Pattern | None = None) -> str:
    """Return a bare DOI from a DOI-shaped key (a ``doi.org``/``site:`` form included).

    A plain page URL is searched too: the prefix strip leaves ``//host/...`` behind, which is
    not DOI-shaped, yet the path may well carry the DOI the page names. Either way a query
    tail (``?download=true``), a fragment and a trailing separator are cut off: ``doi.org``
    would otherwise be handed ``xyz.123%3Fdownload=true``. ``prefix_re`` is the site's own
    documented prefix form, where it names one.
    """
    k = _clean_doi((prefix_re or _DOI_PREFIX_RE).sub("", (key or "").strip()).strip())
    if _DOI_RE.match(k):
        return k
    found = _DOI_FIND_RE.search(key or "")
    return _clean_doi(found.group(0)) if found else ""


def normalize_key(key: str, *, tag: str = "", url_re: re.Pattern | None = None, forms: str,
                  embedded_doi_re: re.Pattern | None = None, fallback_tag: str = "") -> str:
    """Classify a key and return ``doi:<DOI>`` or ``url:<item URL>``.

    ``tag`` names the site in the message and defaults to the prefix ``forms`` documents
    (``", acm:<DOI>"`` -> ``acm``), then to ``fallback_tag`` — for a site whose documented forms
    name no ``site:`` shape, so dropping an override cannot silently lose the label. ``url_re``
    is the site's item-URL shape; a site without one still gets DOI and prefixed keys.

    A pasted URL may embed the DOI (``/doi/<DOI>``) — the DOI is then the better key — or
    percent-encode it, which the DOI shapes do not match; the key is decoded once, up front.
    """
    if not tag:
        found = _FORMS_TAG_RE.search(forms or "")
        tag = found.group(1) if found else fallback_tag
    k = (key or "").strip()
    if k.lower().startswith("url:"):  # an already-normalized key keeps its kind
        k = k[len("url:"):].strip()
    k = re.sub(rf"^(?:{tag}[:\/]\s*)+", "", k, flags=re.I).strip()
    if not k:
        raise BadInput(f"[{tag}] empty key (expected {forms})")
    if "%" in k:  # a pasted key may be percent-encoded, a whole URL included: decode it once
        k = urllib.parse.unquote(k)
    if url_re and url_re.match(k):
        # The URL carries the DOI in its path: that is the better key. A percent-encoded DOI
        # slash (``10.1002%2Fa%2Fb``) does not match the DOI shape, which is why the key was
        # decoded above; the ``url:`` fallback therefore carries the decoded form too.
        embedded = embedded_doi_re.search(k) if embedded_doi_re else None
        if not embedded and ("?" in k or "#" in k):
            # Some site shapes anchor the DOI at the URL end; a query/fragment tail would hide
            # it. Search the path alone.
            embedded = (embedded_doi_re.search(re.split(r"[?#]", k, maxsplit=1)[0])
                        if embedded_doi_re else None)
        if embedded:
            return f"doi:{urllib.parse.unquote(embedded.group(1)).rstrip(_DOI_TAIL)}"
        return f"url:{k.split('#', 1)[0]}"
    doi = doi_from(k)  # already cut out of ``_DOI_TAIL``
    if doi:
        return f"doi:{doi}"
    raise BadInput(f"[{tag}] not a DOI, {forms}: {key!r}")


# --- page parse (pure) ---

def page_to_item(page_html: str, key: str, url: str = "", *, source: str, title_suffix: str,
                 item_type=None) -> AcademicItem:
    """Normalize an item page to an :class:`AcademicItem` (``citation_*`` → ``dc.*`` → title).

    ``key`` is the normalized key; the page's own ``citation_doi`` is the truth for ``doi``
    (a ``url:`` key names only an internal id). ``title_suffix`` is stripped off a title-tag
    fallback, and ``item_type`` turns the landed URL into a type where the site distinguishes
    one (a book chapter, say).
    """
    page = page_html or ""
    fields = _fields(_metas(page))
    if not fields["title"]:
        fields["title"] = _title_from_tag(page, title_suffix)
    doi = fields["doi"] or doi_from(key.split(":", 1)[-1])
    creators = [normalize_author_name(a) for a in fields["creators"]]
    return AcademicItem(
        source=source,
        key=key,
        title=fields["title"],
        creators=[c for c in creators if c["family"] or c["given"]],
        year=fields["year"],
        abstract=fields["abstract"],
        doi=doi,
        url=url or (key[len("url:"):] if key.startswith("url:") else ""),
        container_title=fields["container"],
        volume=fields["volume"],
        issue=fields["issue"],
        page=fields["page"],
        publisher=fields["publisher"],
        item_type=item_type(url, key) if item_type else "article",
    )


def extract_pdf_url(page_html: str, doi: str = "", want_id: str = "", *, site: str,
                    pdf_path_re: re.Pattern | None, template: str, hosts: tuple[str, ...],
                    tag: str) -> str:
    """Return the item's PDF link, or "" when the page carries none.

    The page's own ``citation_pdf_url`` meta is authoritative; older markup carries a plain
    anchor instead, and related-item cards on the same page carry the same shape — so an anchor
    naming this item's id (``want_id``) or its DOI (``doi``) wins, and only the page's first
    anchor is used when none does. ``doi`` is also the last-resort rewrite through ``template``.
    The result must stay on the site — a third party here means the page handed back something
    unexpected; raising keeps that visible.
    """
    text = page_html or ""
    # The item's own identity: its internal id where the site has one, else its DOI (which
    # these anchors embed verbatim). A related-item card on the same page differs in it.
    needles = [n for n in (want_id, doi) if n]
    raw = _unescaped_when_safe((_metas(text).get("citation_pdf_url") or [""])[0])
    if not raw and pdf_path_re:
        first = ""
        for candidate in pdf_path_re.findall(text):
            first = first or candidate
            if any(_mentions(candidate, n) for n in needles):
                raw = candidate
                break
        raw = _unescaped_when_safe(raw or first)
    if not raw and template:
        if "{id}" in template and want_id:
            raw = template.format(site=site, doi="", id=want_id)
        elif doi and "{doi}" in template:
            raw = template.format(site=site, doi=urllib.parse.quote(doi, safe="/"), id=want_id)
    if not raw:
        return ""
    # Cut back to the canonical path unless the regex only stops short of the *query tail*: an
    # endpoint like Xplore's stampPDF needs ``tag``/``isnumber`` beside ``arnumber``, while
    # Cambridge's ``/div-class-title-…-div.pdf`` tail after the ``.pdf`` adds nothing.
    match = pdf_path_re.search(raw) if pdf_path_re else None
    if match and not raw[match.end():].startswith(("?", "&")):
        raw = match.group(1)
    if raw.startswith("//"):
        raw = "https:" + raw
    elif raw.startswith("/"):
        raw = site + raw
    if not hosts_match(raw, hosts):
        host = urlparse(raw).hostname or raw
        raise RuntimeError(f"[{tag}] PDF link is not on the site: {host}")
    return raw
