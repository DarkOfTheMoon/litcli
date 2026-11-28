Gate: waf
Key: a DOI, ieee:<DOI> or IEEE Xplore article URL

# IEEE Xplore

Subscription fulltext for IEEE Xplore (`10.1109/`), read-only. Only a DOI / `ieee:<DOI>` / article URL is
resolved, a DOI to `doi:<DOI>`. It is not behind Cloudflare but behind a **WAF** challenge.

- The challenge has two shapes (since 2026-11): AWS WAF's empty `202` + `window.gokuProps`, and F5's traffic
  shield serving `<APM_DO_NOT_TOUCH>` + a `/TSPD/…` script. The matching session cookie is `aws-waf-token`, or
  F5's `TS*`/`incap_ses_*`.
- The session travels as a `cookie` + `user_agent` pair: the challenge cookie is bound to both the UA and the
  egress IP, and a cookie alone is a construction error.
- Unlike the publishers that embed a DOI in the path, the URL carries an internal article number
  (`/document/<arnumber>`), so a URL key stays `url:` until the page names its DOI in `citation_doi`.
- The PDF endpoint is `/stampPDF/getPDF.jsp?tp=&arnumber=<id>`; an unentitled session is redirected to
  `/Xplore/login.jsp?…&authDecision=…` (an HTML body, never a 403), which is how "the session is not entitled"
  is reported.
- The page has no short page to gate on, and open access is the badge class alone: every Xplore page says
  "Open Access" in its navigation, so the words do not count.
- `fetch` auto-tries only the `10.1109/` prefix once; with `[backends.ieee]` configured it takes part for every
  DOI, and a failed download continues through `tail_only`.
- A hit is marked `kind="ieee"`, `access="entitled"`.
- `capabilities` advertises `read` only (no `attachment`).
- Compliance: subscription fulltext only, one DOI at a time, low rate.
