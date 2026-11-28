Gate: none
Key: a DOI, doi:<DOI>, a doi.org URL or opencitations:<DOI>

# OpenCitations

OpenCitations COCI: CC0, no key, **DOI pairs only** (the reference graph Crossref deposits). It answers `refs`
and `citing` and nothing else — no metadata.

- `capabilities` has no `read`: `get` merely restores the DOI as a bare item and cannot fill a row.
- That is exactly what makes it useful when a metadata source is throttled or down; the DOI returns to the walk
  and `expansion._titled` hydrates it from a source that has `read`.
- A row has `citing`/`cited` columns; each direction takes the opposite one.
- `/:;()._` inside a DOI is not escaped.
- `search` answers only a query starting with `10.`; a keyword one returns `[]`.
- It never carries an attachment, so the full-text chain is unaffected.
