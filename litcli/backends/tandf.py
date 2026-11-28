"""Taylor & Francis Online reader (www.tandfonline.com), read-only.

The site is behind a Cloudflare managed challenge (verified 2026-11-23: the article page and
the ``/doi/pdf/`` endpoint both answer ``403`` with ``cf-mitigated: challenge``), so the
backend carries in the cookies of a cleared browser session (``[backends.tandf] .cookie``/
``.cookie_file`` plus that browser's own ``.user_agent``) and names the gate when they are
missing.

A key is a DOI or a ``tandfonline.com/doi/…`` URL (the path carries the DOI). Open-access
articles carry the "This is an Open Access article … Creative Commons" block and are marked as
such. The shared shape lives in :mod:`._gated`.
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

_SITE = "https://www.tandfonline.com"
_COOKIE_HOSTS = ("www.tandfonline.com", "tandfonline.com")
_ALLOWED_HOSTS = ("tandfonline.com",)

_URL_RE = re.compile(r"^https?://(?:www\.)?tandfonline\.com/\S*$", re.I)
_URL_DOI_RE = re.compile(r"/doi/(?:full/|abs/|pdf/|epdf/)?(10\.\d{4,9}/[^?#\s]+)", re.I)
_PDF_PATH_RE = re.compile(r"""(/doi/(?:pdf|epdf)/10\.\d{4,9}/[^"'?#\s]+)""", re.I)

_KEY_FORMS = "a DOI, tandf:<DOI> or Taylor & Francis URL"


def normalize_key(key: str) -> str:
    """Classify a key and return ``doi:<DOI>`` or ``url:<Taylor & Francis URL>``."""
    return _normalize_key(key, tag="tandf", url_re=_URL_RE, forms=_KEY_FORMS,
                          embedded_doi_re=_URL_DOI_RE)


#: The four site-bound readers, as partials of the shared ones.
extract_pdf_url = partial(_extract_pdf_url, site=_SITE, pdf_path_re=_PDF_PATH_RE,
                          template=_SITE + "/doi/pdf/{doi}", hosts=_ALLOWED_HOSTS,
                          tag="tandf")
page_to_item = partial(_page_to_item, source="tandf", title_suffix="Taylor & Francis Online")
parse_cookie = partial(_parse_cookie, hosts=_COOKIE_HOSTS)
load_cookie = partial(_load_cookie, hosts=_COOKIE_HOSTS, name="tandf")


class TandfBackend(GatedBackend):
    """Resolve a DOI / Taylor & Francis URL to one item and, when entitled, its PDF link."""

    DEFAULT_NAME = "tandf"
    SITE = _SITE
    SITE_NAME = "Taylor & Francis Online"
    GATE_NAME = "the Taylor & Francis clearance cookie"
    KEY_PREFIX = "tandf"
    KEY_FORMS = _KEY_FORMS
    TITLE_SUFFIX = "Taylor & Francis Online"
    ALLOWED_HOSTS = _ALLOWED_HOSTS
    COOKIE_HOSTS = _COOKIE_HOSTS
    URL_RE = _URL_RE
    EMBEDDED_DOI_RE = _URL_DOI_RE
    PDF_PATH_RE = _PDF_PATH_RE
    PDF_URL_TEMPLATE = _SITE + "/doi/pdf/{doi}"
