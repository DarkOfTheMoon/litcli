Gate: cf
Key: a DOI, wiley:<DOI> or a Wiley article URL

# Wiley Online Library

Subscription fulltext for Wiley Online Library (`10.1002/` and friends), read-only. Only a DOI / `wiley:<DOI>` /
article URL is resolved, always to `doi:<DOI>`. An optional `tdm_token` routes the PDF through the TDM API and
bypasses Cloudflare entirely.

- The site sits behind a Cloudflare managed challenge: page and PDF endpoint answer a non-JS client 403 +
  `cf-mitigated: challenge`.
- The session travels as a `cookie` + `user_agent` pair: the clearance cookie is bound to both the UA and the
  egress IP, and a cookie alone is a construction error.
- The TDM path is `api.wiley.com/onlinelibrary/tdm/v1/articles/<enc DOI>` with a `Wiley-TDM-Client-Token` header:
  OA or subscribed content serves a PDF, unsubscribed answers 401/403 (the refusal is still reported, but only
  after the page path has failed too — a stale token must not kill a working cookie session).
- `get` still reads metadata from the page; when the page is challenged and a token is configured it returns an
  item carrying only the TDM link (`extra["tdm_url"]`, while the displayed `url` stays the page, because the TDM
  endpoint answers 400 when opened in a browser).
- The page has no `pdfUrl` key, and `citation_pdf_url` is always present even when unsubscribed (pointing at the
  `/doi/pdf/<DOI>` HTML shell; the real bytes are at `/doi/pdfdirect/<DOI>`): the PDF takes a `pdfdirect` anchor
  naming the same DOI first, then `citation_pdf_url` or a `pdf` anchor, and rewrites them all to `pdfdirect`.
  Related-item cards carry the same shape, so only the DOI-matching anchor counts.
- An unsubscribed session's PDF endpoint silently 302s to `/doi/abs/` (the hop carries
  `atypon-access-denied: true`); a non-`%PDF` answer reports "not entitled or the session expired" and gives the
  link.
- **A download failure does not truncate the chain**: after a failed publisher download `fetch` continues from
  the landing page through `tail_only` (then `--scihub`), and only a fully empty chain reports the error link.
- `fetch` auto-tries only the Wiley prefixes once; with `[backends.wiley]` configured it takes part for every DOI.
- A hit is marked `kind="wiley"`, `access="entitled"`; `capabilities` advertises `read` only (no `attachment`).
- Compliance: subscription fulltext only, one DOI at a time, low rate.
