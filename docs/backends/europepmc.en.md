Gate: none
Key: a DOI, a PMC/PMID, europepmc/<id> or an article URL

# Europe PMC

Biomedical metadata over the EBI REST API, read-only, no key. `search` uses the `TITLE` / `AUTH` / `JOURNAL` /
`PUB_YEAR` fields.

- An open-access record puts its **JATS XML** (`…/fullTextXML`) in `attachments` for `fetch` to use as the
  legitimate full text; `capabilities` is `read`+`refs`+`citing`. The XML is a URL, not a local copy, so
  `attachment` stays off.
- A non-OA in-EPMC record answers 500 for `fullTextXML`; its body lives only on the page.
- The europepmc.org web pages sit behind a Cloudflare managed challenge (Turnstile): plain HTTP, fake browser
  headers, and both headless and headful Chromium were measured unable to pass it, so links are built from
  identifiers instead of taken from the page.
- The two edge directions are boxed differently: citations under `citationList`, references under
  `referenceList`; reading the wrong box is empty forever.
- The lite `authorString` is "Family Initials" — `_creators` reads the last token as given, which preserves a
  multi-word family intact; a `Jr`-style suffix goes into the family, and a group author becomes its own entry
  instead of merging into the preceding one.
- `pageSize` over 1000 answers 200 + a silent `{"errCode": 404}`, so it is clamped to 1000.
- `get` accepts a DOI, `PMC…`/`PMID`, `europepmc/<id>` and an article URL (the URL yields its identifier, which
  is then treated as a bare id).
