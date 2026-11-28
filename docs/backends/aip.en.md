Gate: cf
Key: a DOI, aip:<DOI> or AIP article URL

# AIP Publishing

Subscription fulltext for AIP Publishing (including ASA journals, `10.1063/`, `10.1121/`), read-only. Only a DOI /
`aip:<DOI>` / article URL is resolved, a DOI to `doi:<DOI>`.

- The site sits behind a Cloudflare managed challenge: page and `article-pdf` endpoint answer a non-JS client 403
  + `cf-mitigated: challenge`, so anonymous access basically gets nothing and a `cookie` + `user_agent` pair is
  practically required (`cf_clearance` is bound to the UA and the egress IP). With none configured, this gate is
  what the error names.
- The pair travels together: the clearance cookie is bound to both the UA and the egress IP, and a cookie alone
  is a construction error.
- A modern URL path carries the publisher's internal numeric id, not the DOI, so a URL key stays `url:` until the
  page names its DOI in `citation_doi`.
- A legacy `aip.scitation.org` `/doi/<DOI>` or `/doi/pdf/<DOI>` URL yields the DOI directly on normalization.
- The PDF has three steps: `citation_pdf_url` → an `/article-pdf/…` anchor correlated by item id (related cards
  do not count) → a `/doi/pdf/<DOI>` template rewrite.
- An unentitled or expired session reports why and gives the link, and `fetch` continues through `tail_only`.
- `fetch` auto-tries only the `10.1063/`, `10.1121/` prefixes once; with `[backends.aip]` configured it takes part
  for every DOI.
- A hit is marked `kind="aip"`, `access="entitled"`.
- `capabilities` advertises `read` only (no `attachment`).
- Compliance: subscription fulltext only, one DOI at a time, low rate.
