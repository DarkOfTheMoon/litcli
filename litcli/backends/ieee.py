"""IEEE Xplore reader (ieeexplore.ieee.org), read-only.

The site answers a plain HTTP client with a **WAF JavaScript challenge** (verified 2026-11-23,
and again 2026-11-24 after Xplore moved behind an F5 traffic-shield domain: an empty ``202``
carrying ``window.gokuProps``, or a ``200`` page carrying ``<APM_DO_NOT_TOUCH>`` and a
``/TSPD/…`` script instead of the article), so the backend carries in the cookies of a session
the user already passed in their own browser — chiefly ``aws-waf-token`` — together with that
browser's own ``.user_agent``, which the token is bound to
(``[backends.ieee] .cookie``/``.cookie_file``).

A key is a DOI or an ``ieeexplore.ieee.org/document/<arnumber>`` URL; unlike the DOI-in-path
publishers the URL carries an internal article number, so a URL key stays a URL until the page
names its DOI in ``citation_doi``. The PDF endpoint is
``/stampPDF/getPDF.jsp?tp=&arnumber=<id>``, and a session that is not entitled is redirected
to ``/Xplore/login.jsp?…&authDecision=…`` (an HTML body, never a 403). The shared shape lives
in :mod:`._gated`.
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

_SITE = "https://ieeexplore.ieee.org"
_COOKIE_HOSTS = ("ieeexplore.ieee.org", "ieee.org")
_ALLOWED_HOSTS = ("ieeexplore.ieee.org",)

_URL_RE = re.compile(r"^https?://ieeexplore\.ieee\.org/\S*$", re.I)
_PDF_PATH_RE = re.compile(
    r"""(/(?:stampPDF/getPDF\.jsp|stamp/stamp\.jsp)\?tp=&arnumber=\d+)""", re.I)
#: The badge class is what counts, not the words: Xplore's nav says "Open Access" on every
#: page. The shared marker set carries that class token (see :data:`._gated.OA_MARKERS`).

_KEY_FORMS = "a DOI, ieee:<DOI> or IEEE Xplore article URL"


def normalize_key(key: str) -> str:
    """Classify a key and return ``doi:<DOI>`` or ``url:<IEEE Xplore URL>``."""
    return _normalize_key(key, tag="ieee", url_re=_URL_RE, forms=_KEY_FORMS)


#: The four site-bound readers, as partials of the shared ones.
extract_pdf_url = partial(
    _extract_pdf_url, site=_SITE, pdf_path_re=_PDF_PATH_RE, hosts=_ALLOWED_HOSTS, tag="ieee",
    template=_SITE + "/stampPDF/getPDF.jsp?tp=&arnumber={id}")
page_to_item = partial(_page_to_item, source="ieee", title_suffix="IEEE Xplore")
parse_cookie = partial(_parse_cookie, hosts=_COOKIE_HOSTS)
load_cookie = partial(_load_cookie, hosts=_COOKIE_HOSTS, name="ieee")


class IeeeBackend(GatedBackend):
    """Resolve a DOI / IEEE Xplore URL to one item and, when entitled, its PDF link."""

    DEFAULT_NAME = "ieee"
    SITE = _SITE
    SITE_NAME = "IEEE Xplore"
    GATE_KIND = "waf"
    GATE_NAME = "the IEEE Xplore WAF token cookies (aws-waf-token, or F5's TS* ones)"
    KEY_PREFIX = "ieee"
    KEY_FORMS = _KEY_FORMS
    TITLE_SUFFIX = "IEEE Xplore"
    ALLOWED_HOSTS = _ALLOWED_HOSTS
    COOKIE_HOSTS = _COOKIE_HOSTS
    URL_RE = _URL_RE
    PDF_PATH_RE = _PDF_PATH_RE
    PDF_URL_TEMPLATE = _SITE + "/stampPDF/getPDF.jsp?tp=&arnumber={id}"
    ITEM_ID_RE = re.compile(r"(?:/document/|arnumber=)(\d+)")

    def _not_entitled_reason(self, landed: str, response) -> str:
        # UNVERIFIED: Xplore has no distinct short-page URL to gate on (no ``_short_page``), so a
        # related-card badge on a paywalled document is indistinguishable from the page's own
        # marker here. Checked against a real paywalled Xplore page carrying an OA neighbour.
        if "login.jsp" in str(response.url):
            return ("the endpoint redirected to the Xplore login page, so the session is not "
                    "entitled to this item (missing, expired, or not subscribed)")
        return "the session is not entitled to this item (expired, or not subscribed)"
