Gate: cf
Key: a DOI, springer:<DOI> or a SpringerLink article URL

# SpringerLink

Subscription fulltext for SpringerLink (Springer Nature: `10.1007/`, `10.1186/`, `10.1140/`, `10.1038/`,
`10.1617/`, `10.1057/`), read-only. Only a DOI / `springer:<DOI>` / article or chapter URL is resolved, always to
`doi:<DOI>`.

- The code carries `GATE_KIND = "cf"`, but the page is **not behind Cloudflare in practice**: the article page
  answers 200 anonymously with the full `citation_*` metadata (including `citation_pdf_url`), so metadata and
  gold-OA downloads need no configuration.
- A DOI lives under exactly one of three page kinds (`/article/`, `/chapter/`, `/referenceworkentry/`; the other
  two 404), so the kinds are probed in turn and the one that answers becomes the item `url`; a chapter or
  reference-work entry is recorded as `chapter`.
- A gold-OA article serves `%PDF` anonymously and is marked `access=oa` (an existing `access` is not overwritten).
- Only a paid article's PDF wants a session: the endpoint first 303s to `idp.springer.com/authorize?…`
  (`response_type=cookie`) for an `idp_session`, which the jar carries through; an unsubscribed session ends back
  on the article page (HTML, a silent degradation), and an empty `sim-inst-token` is the anonymous/unsubscribed
  signal.
- The session reuses the cookie parsing and the cookie+UA pair check (a session is bound to its UA). With none
  configured, the hit's status says `needs a configured session (none set)`.
- URL normalization accepts Nature's `/articles/<slug>` (synthesized as `10.1038/<slug>`) and BMC's
  `/articles/<DOI>`, and strips sub-page tails such as `/figures/1`. The PDF host allowlist includes
  `nature.com` / `biomedcentral.com` (Nature-branded content serves its PDF from nature.com).
- `fetch` auto-tries only the house prefixes, after wiley and before the landing page; a failed download
  continues through `tail_only`. `get` turns a 404 into `NotFound`, so `search` returns empty instead of erroring.
- A hit is marked `kind="springer"`, `access="entitled"`; `capabilities` advertises `read` only (no `attachment`).
- Compliance: subscription or OA fulltext only, one DOI at a time, low rate.
