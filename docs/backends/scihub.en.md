Gate: ddos-guard
Key: a DOI, doi:<DOI>, a doi.org URL or scihub/<DOI>

# Sci-Hub

Full-text fallback, read-only, **DOI only**. Public copies, not an OA licence — the output has to say so. Off
by default: it takes part only with `fetch --scihub` or `[backends.scihub]`, and sits last in the legitimate
full-text chain.

- Since 2026 the home form accepts only a DOI/URL and the old `/search?query=` returns an empty body, so `search`
  yields a single item for a DOI-shaped query and `[]` for a keyword one.
- Both walls are passable locally: the DDoS-Guard cookie wall is carried by a per-call cookie jar (the same
  session a browser would hold), and the ALTCHA proof of work is solved with the local `hashlib`
  (`solve_altcha`, SHA-256/384/512), rewritten or bypassed in no way.
- The challenge runs as `challenge → solution → reload` inside that one jar; 404/503 are page states, not
  transport failures, which is why it does not inherit `HttpBackend`.
- Mirrors are tried in `.ru` / `.st` / `.se` order; one mirror's "not here" says nothing about the ones that
  never answered, so when both kinds of failure occur the message is "no mirror answered", not "not in the
  library".
- The page is asked for `citation_pdf_url` first, then the `#pdf` container's `<embed>` / `<iframe>`.
- A literal `et., al.` in the author list is not a person and is dropped.
- `capabilities` deliberately advertises `read` only, never `attachment`, so the chain does not mistake it for a
  local attachment and let it outrank Unpaywall.
- One DOI at a time, low rate.
