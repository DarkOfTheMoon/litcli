"""IOP Publishing reader (iopscience.iop.org), read-only.

The site is behind a Cloudflare managed challenge (verified 2026-11-23: the article page and
the ``/pdf`` endpoint both answer ``403`` with ``cf-mitigated: challenge``), so the backend
carries in the cookies of a cleared browser session (``[backends.iop] .cookie``/
``.cookie_file`` plus that browser's own ``.user_agent``) and names the gate when they are
missing.

A key is a DOI or an ``iopscience.iop.org/article/<DOI>`` URL. Unlike the ``/doi/pdf/<DOI>``
publishers the PDF endpoint is ``/article/<DOI>/pdf``. IOP publishes a large open-access
volume (all of ``J. Phys. Conf. Ser.``); the CC licence block marks those items. The shared
shape lives in :mod:`._gated`.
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

_SITE = "https://iopscience.iop.org"
_COOKIE_HOSTS = ("iopscience.iop.org", "iop.org")
_ALLOWED_HOSTS = ("iop.org",)

_URL_RE = re.compile(r"^https?://iopscience\.iop\.org/\S*$", re.I)
_URL_DOI_RE = re.compile(
    r"/article/(10\.\d{4,9}/[^?#\s]+?)(?:/(?:pdf|meta|abs|full))?/?$", re.I)
#: An IOP DOI suffix carries slashes of its own (``10.1088/1674-1137/aea10c``), so the tail is
#: matched lazily up to the literal ``/pdf`` instead of stopping at the first segment.
_PDF_PATH_RE = re.compile(r"""(/article/10\.\d{4,9}/[^?#\s]+?/pdf)""", re.I)
#: The OA marker set is the shared one (:data:`._gated.OA_MARKERS`, which carries the badge
#: class IOP stamps on open-access documents).

_KEY_FORMS = "a DOI, iop:<DOI> or IOPscience article URL"


def normalize_key(key: str) -> str:
    """Classify a key and return ``doi:<DOI>`` or ``url:<IOPscience URL>``."""
    return _normalize_key(key, tag="iop", url_re=_URL_RE, forms=_KEY_FORMS,
                          embedded_doi_re=_URL_DOI_RE)


#: The four site-bound readers, as partials of the shared ones.
extract_pdf_url = partial(_extract_pdf_url, site=_SITE, pdf_path_re=_PDF_PATH_RE,
                          template=_SITE + "/article/{doi}/pdf", hosts=_ALLOWED_HOSTS,
                          tag="iop")
page_to_item = partial(_page_to_item, source="iop", title_suffix="IOPscience")
parse_cookie = partial(_parse_cookie, hosts=_COOKIE_HOSTS)
load_cookie = partial(_load_cookie, hosts=_COOKIE_HOSTS, name="iop")


class IopBackend(GatedBackend):
    """Resolve a DOI / IOPscience URL to one item and, when entitled, its PDF link."""

    DEFAULT_NAME = "iop"
    SITE = _SITE
    SITE_NAME = "IOPscience"
    GATE_NAME = "the IOPscience clearance cookie"
    KEY_PREFIX = "iop"
    KEY_FORMS = _KEY_FORMS
    TITLE_SUFFIX = "IOPscience"
    ALLOWED_HOSTS = _ALLOWED_HOSTS
    COOKIE_HOSTS = _COOKIE_HOSTS
    URL_RE = _URL_RE
    EMBEDDED_DOI_RE = _URL_DOI_RE
    PDF_PATH_RE = _PDF_PATH_RE
    PDF_URL_TEMPLATE = _SITE + "/article/{doi}/pdf"
