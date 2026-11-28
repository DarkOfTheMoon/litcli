"""ACM Digital Library reader (dl.acm.org), read-only.

The site is behind a Cloudflare managed challenge (verified 2026-11-23: the page and the
``/doi/pdf/`` endpoint both answer ``403`` with ``cf-mitigated: challenge``), so the backend
carries in the cookies of a session the user already cleared in their own browser
(``[backends.acm] .cookie``/``.cookie_file`` plus that browser's own ``.user_agent``, which
the ``cf_clearance`` cookie is bound to) and names the gate when they are missing.

A key is a DOI or an ``dl.acm.org/doi/…`` URL; the URL path carries the DOI, so it normalizes
straight to the DOI. Metadata and the PDF link come from the page's ``citation_*`` tags, with
``/doi/pdf/<DOI>`` as the rewrite. The shared shape lives in :mod:`._gated`.
"""
from __future__ import annotations

import re
from functools import partial

from ._cf_gate import load_cookie as _load_cookie, parse_cookie as _parse_cookie
from ._gated import (
    GatedBackend,
    extract_pdf_url as _extract_pdf_url,
    normalize_key as _normalize_key,
    page_to_item as _page_to_item,
)

_SITE = "https://dl.acm.org"
_COOKIE_HOSTS = ("dl.acm.org", "acm.org")
_ALLOWED_HOSTS = ("acm.org",)

_URL_RE = re.compile(r"^https?://dl\.acm\.org/\S*$", re.I)
#: ``fullHtml`` is the full-text HTML view and carries the DOI like the other ``/doi/`` views.
_URL_DOI_RE = re.compile(
    r"/doi/(?:fullHtml/|full/|abs/|pdf/|epdf/)?(10\.\d{4,9}/[^?#\s]+)", re.I)
_PDF_PATH_RE = re.compile(r"""(/doi/(?:pdf|epdf)/10\.\d{4,9}/[^"'?#\s]+)""", re.I)

_KEY_FORMS = "a DOI, acm:<DOI> or ACM Digital Library URL"


def normalize_key(key: str) -> str:
    """Classify a key and return ``doi:<DOI>`` or ``url:<ACM URL>``."""
    return _normalize_key(key, tag="acm", url_re=_URL_RE, forms=_KEY_FORMS,
                          embedded_doi_re=_URL_DOI_RE)


#: The four site-bound readers, as partials of the shared ones.
extract_pdf_url = partial(_extract_pdf_url, site=_SITE, pdf_path_re=_PDF_PATH_RE,
                          template=_SITE + "/doi/pdf/{doi}", hosts=_ALLOWED_HOSTS,
                          tag="acm")
page_to_item = partial(_page_to_item, source="acm", title_suffix="ACM Digital Library")
parse_cookie = partial(_parse_cookie, hosts=_COOKIE_HOSTS)
load_cookie = partial(_load_cookie, hosts=_COOKIE_HOSTS, name="acm")


class AcmBackend(GatedBackend):
    """Resolve a DOI / ACM URL to one item and, when entitled, its PDF link."""

    DEFAULT_NAME = "acm"
    SITE = _SITE
    SITE_NAME = "ACM Digital Library"
    GATE_NAME = "the ACM Digital Library clearance cookie"
    KEY_PREFIX = "acm"
    KEY_FORMS = _KEY_FORMS
    TITLE_SUFFIX = "ACM Digital Library"
    ALLOWED_HOSTS = _ALLOWED_HOSTS
    COOKIE_HOSTS = _COOKIE_HOSTS
    URL_RE = _URL_RE
    EMBEDDED_DOI_RE = _URL_DOI_RE
    PDF_PATH_RE = _PDF_PATH_RE
    PDF_URL_TEMPLATE = _SITE + "/doi/pdf/{doi}"
