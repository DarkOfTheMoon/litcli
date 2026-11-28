Gate: cf
Key: a DOI, acm:<DOI> or ACM Digital Library URL

# ACM Digital Library

Subscription fulltext for the ACM Digital Library (`10.1145/`), read-only. Only a DOI / `acm:<DOI>` / item URL is
resolved, always to `doi:<DOI>`.

- The site sits behind a Cloudflare managed challenge: page and PDF endpoint answer a non-JS client 403 +
  `cf-mitigated: challenge` — the site checking for a JS-capable client, not your IP being refused.
- The session travels as a `cookie` + `user_agent` pair: the clearance cookie is bound to both the UA and the
  egress IP, and a cookie alone is a construction error.
- A `/doi/…` in the URL carries the DOI and is the better key; the `fullHtml` full-text view carries it too and
  is extracted as well.
- The page parses through `citation_*`; the PDF order is `citation_pdf_url` → a `/doi/pdf/<DOI>` anchor (only one
  naming the same DOI counts — related-item cards carry the same shape) → a `/doi/pdf/<DOI>` template rewrite.
- The PDF wants the same entitled session; an unentitled or expired one reports why and gives the link, and
  `fetch` continues through `tail_only`.
- `fetch` auto-tries only the `10.1145/` prefix once; with `[backends.acm]` configured it takes part for every
  DOI.
- A hit is marked `kind="acm"`, `access="entitled"`.
- `capabilities` advertises `read` only (no `attachment`).
- Compliance: subscription fulltext only, one DOI at a time, low rate.
