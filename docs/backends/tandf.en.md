Gate: cf
Key: a DOI, tandf:<DOI> or Taylor & Francis URL

# Taylor & Francis Online

Subscription fulltext for Taylor & Francis Online (`10.1080/`), read-only. Only a DOI / `tandf:<DOI>` / item URL
is resolved, always to `doi:<DOI>`.

- The site sits behind a Cloudflare managed challenge: the article page and the `/doi/pdf/` endpoint both answer
  a non-JS client 403 + `cf-mitigated: challenge`.
- The session travels as a `cookie` + `user_agent` pair: the clearance cookie is bound to both the UA and the
  egress IP, and a cookie alone is a construction error.
- The `tandfonline.com/doi/…` path carries the DOI and is the better key.
- The page parses through `citation_*`; the PDF order is `citation_pdf_url` → a `/doi/pdf/<DOI>` anchor (only one
  naming the same DOI counts — related-item cards carry the same shape) → a `/doi/pdf/<DOI>` template rewrite.
- An open-access item carries the "This is an Open Access article … Creative Commons" block and is marked
  `access=oa`.
- An unentitled or expired session reports why and gives the link, and `fetch` continues through `tail_only`.
- `fetch` auto-tries only the `10.1080/` prefix once; with `[backends.tandf]` configured it takes part for every
  DOI.
- A hit is marked `kind="tandf"`, `access="entitled"`.
- `capabilities` advertises `read` only (no `attachment`).
- Compliance: subscription fulltext only, one DOI at a time, low rate.
