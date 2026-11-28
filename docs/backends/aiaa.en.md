Gate: cf
Key: a DOI, aiaa:<DOI> or AIAA article URL

# AIAA

Subscription fulltext for AIAA (`arc.aiaa.org`, `10.2514/`), read-only. Only a DOI / `aiaa:<DOI>` / item URL is
resolved, always to `doi:<DOI>`.

- The site sits behind a Cloudflare managed challenge: page and PDF endpoint answer a non-JS client 403 +
  `cf-mitigated: challenge`.
- The session travels as a `cookie` + `user_agent` pair: the clearance cookie is bound to both the UA and the
  egress IP, and a cookie alone is a construction error.
- A `/doi/…` in the URL carries the DOI and is the better key.
- The page parses through `citation_*`; the PDF order is `citation_pdf_url` → a `/doi/pdf/<DOI>` anchor (only one
  naming the same DOI counts — related-item cards carry the same shape) → a `/doi/pdf/<DOI>` template rewrite.
- An unentitled or expired session reports why and gives the link, and `fetch` continues through `tail_only`.
- `fetch` auto-tries only the `10.2514/` prefix once; with `[backends.aiaa]` configured it takes part for every
  DOI.
- A hit is marked `kind="aiaa"`, `access="entitled"`.
- `capabilities` advertises `read` only (no `attachment`).
- Compliance: subscription fulltext only, one DOI at a time, low rate.
