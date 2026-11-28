"""AIAA reader (arc.aiaa.org), read-only.

The site is behind a Cloudflare managed challenge (verified 2026-11-23: the page and the
``/doi/pdf/`` endpoint both answer ``403`` with ``cf-mitigated: challenge``), so the backend
carries in the cookies of a cleared browser session (``[backends.aiaa] .cookie``/
``.cookie_file`` plus that browser's own ``.user_agent``) and names the gate when they are
missing.

A key is a DOI or an ``arc.aiaa.org/doi/…`` URL (the path carries the DOI). The shared shape
lives in :mod:`._gated`.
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

_SITE = "https://arc.aiaa.org"
_COOKIE_HOSTS = ("arc.aiaa.org", "aiaa.org")
_ALLOWED_HOSTS = ("aiaa.org",)

_URL_RE = re.compile(r"^https?://arc\.aiaa\.org/\S*$", re.I)
_URL_DOI_RE = re.compile(r"/doi/(?:abs/|full/|pdf/|epdf/)?(10\.\d{4,9}/[^?#\s]+)", re.I)
_PDF_PATH_RE = re.compile(r"""(/doi/(?:pdf|epdf)/10\.\d{4,9}/[^"'?#\s]+)""", re.I)

_KEY_FORMS = "a DOI, aiaa:<DOI> or AIAA article URL"


def normalize_key(key: str) -> str:
    """Classify a key and return ``doi:<DOI>`` or ``url:<AIAA URL>``."""
    return _normalize_key(key, tag="aiaa", url_re=_URL_RE, forms=_KEY_FORMS,
                          embedded_doi_re=_URL_DOI_RE)


#: The four site-bound readers, as partials of the shared ones.
extract_pdf_url = partial(_extract_pdf_url, site=_SITE, pdf_path_re=_PDF_PATH_RE,
                          template=_SITE + "/doi/pdf/{doi}", hosts=_ALLOWED_HOSTS,
                          tag="aiaa")
page_to_item = partial(_page_to_item, source="aiaa", title_suffix="AIAA")
parse_cookie = partial(_parse_cookie, hosts=_COOKIE_HOSTS)
load_cookie = partial(_load_cookie, hosts=_COOKIE_HOSTS, name="aiaa")


class AiaaBackend(GatedBackend):
    """Resolve a DOI / AIAA URL to one item and, when entitled, its PDF link."""

    DEFAULT_NAME = "aiaa"
    SITE = _SITE
    SITE_NAME = "AIAA"
    GATE_NAME = "the AIAA clearance cookie"
    KEY_PREFIX = "aiaa"
    KEY_FORMS = _KEY_FORMS
    #: ``get`` parses through ``self.page_to_item``, so the class needs the same tail the
    #: module partial strips; without it a title-tag-only page keeps the site chrome.
    TITLE_SUFFIX = "AIAA"
    ALLOWED_HOSTS = _ALLOWED_HOSTS
    COOKIE_HOSTS = _COOKIE_HOSTS
    URL_RE = _URL_RE
    EMBEDDED_DOI_RE = _URL_DOI_RE
    PDF_PATH_RE = _PDF_PATH_RE
    PDF_URL_TEMPLATE = _SITE + "/doi/pdf/{doi}"
