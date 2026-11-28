Gate: cf
Key: a DOI, cambridge:<DOI> or Cambridge Core URL

# Cambridge Core

Subscription fulltext for Cambridge Core (`10.1017/`), read-only. Only a DOI / `cambridge:<DOI>` / item URL is
resolved.

- The code carries `GATE_KIND = "cf"`, but there is **only the `__cf_bm` bot-management cookie — no Cloudflare
  challenge in practice**: metadata and `citation_pdf_url` are readable from an anonymous session all along.
- A CC-licensed OA item serves `%PDF` anonymously and is marked `access=oa` (an existing `access` is not
  overwritten).
- A paid item only reaches the `/abs/` short page through `doi.org` — the full page and the `/abs/` short page are
  the two entitlement/authorization landing points; its PDF endpoint 302s an anonymous client back to the item
  page (HTML, a silent degradation, never a 403).
- A URL key's path carries Cambridge's own product id, not the DOI, so the URL stays `url:`; once the page is
  read, `citation_doi` supplies the DOI and the chain can continue.
- The PDF is taken from `citation_pdf_url` with the `/div-class-title-…` description tail cut off, leaving the
  short path; the host allowlist is `cambridge.org`.
- An item under `/books/` is recorded as `chapter`.
- With no session configured, the hit's status says `needs a configured session (none set)`. `get_attachment`
  reports an HTML answer with the reason and the link, and `fetch` continues through `tail_only`.
- `fetch` auto-tries only the `10.1017/` prefix once; with `[backends.cambridge]` configured it takes part for
  every DOI.
- A hit is marked `kind="cambridge"`, `access="entitled"`; `capabilities` advertises `read` only (no `attachment`).
- Compliance: subscription or OA fulltext only, one DOI at a time, low rate.
