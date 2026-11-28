Gate: cf
Key: a DOI, a PII or a ScienceDirect URL

# ScienceDirect

Subscription fulltext for Elsevier DOI prefixes (`10.1016/`, `10.1006/`, `10.1053/`, `10.1067/`).
Read-only: only a DOI / `PII:<id>` / bare PII / full article URL is resolved — a URL or PII normalizes to
`pii:<ID>`, a DOI stays `doi:<DOI>` and `get` trades it for a PII over one `doi.org` hop before fetching the page.

- An unauthenticated session is silently rewritten to `/abs/` by `X-ARTICLE-REDIRECT`, leaving
  metadata only — a normal degradation, not an error.
- A Cloudflare block is 403 + `cf-mitigated: challenge` + the body `Are you a robot` / `__cf_chl` /
  `CPE00001`; `challenge-platform` does not count, the normal page carries that script too. This is
  the site checking for a JS-capable client, not your IP being refused.
- A served page has no `pdfUrl` key: when entitled it gives a `/pdfft?md5=…&pid=…` anchor whose md5
  is a short-lived, session-scoped token; related-item cards carry `pdfft` too, so only the anchor
  whose PII matches counts.
- The PDF sits behind a second acceptance gate (`craft/challenge/pdf`, `cra-ch-clearance`): a
  page-level session is not enough for a bare client to get `%PDF`. `fetch` downloads through the
  backend's own session and reports the link when blocked.
- The session travels as a `cookie` + `user_agent` pair: the clearance cookie is bound to both the
  UA and the egress IP and lives for minutes to hours, and a cookie alone is a construction error.
  The zone does not accept a headless browser (measured 2026-11-24) — only the copy taken in a
  visible one.
- An open-archive (bronze) article has no `pdfft` anchor and offers an `/am/pii/…` accepted-
  manuscript link instead: `fetch` takes it and pulls the bytes from the landed address.
- `fetch` auto-tries only Elsevier DOI prefixes (`10.1016/`, `10.1006/`, `10.1053/`, `10.1067/`); with
  `[backends.sciencedirect]` configured it takes part for every DOI.
- Compliance: subscription fulltext only, one DOI at a time, low rate.
