Gate: cf
Key: a DOI, iop:<DOI> or IOPscience article URL

# IOPscience

Subscription fulltext for IOPscience (`10.1088/`), read-only. Only a DOI / `iop:<DOI>` / item URL is resolved,
always to `doi:<DOI>`.

- The site sits behind a Cloudflare managed challenge: page and PDF endpoint answer a non-JS client 403 +
  `cf-mitigated: challenge` — and this gate covers open-access items too.
- The session travels as a `cookie` + `user_agent` pair: the clearance cookie is bound to both the UA and the
  egress IP, and a cookie alone is a construction error.
- An IOP DOI suffix carries slashes of its own (`10.1088/1674-1137/aea10c`), so a DOI in a URL is matched
  lazily up to `/pdf` or the end of the path, not stopped at the first segment.
- The page parses through `citation_*`; the PDF order is `citation_pdf_url` → an `/article/<DOI>/pdf` anchor →
  the same template rewrite.
- An unentitled or expired session reports why and gives the link, and `fetch` continues through `tail_only`.
- `fetch` auto-tries only the `10.1088/` prefix once; with `[backends.iop]` configured it takes part for every
  DOI.
- A hit is marked `kind="iop"`, `access="entitled"`.
- `capabilities` advertises `read` only (no `attachment`).
- Compliance: subscription fulltext only, one DOI at a time, low rate.
