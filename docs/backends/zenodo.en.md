Gate: none
Key: a numeric record id, zenodo/<id>, a zenodo.org record URL or a DOI

# Zenodo

Record search and file resolution on Zenodo (the CERN open repository), read-only, no key, everything openly
licensed. Datasets, software, theses and reports register a DOI here — material the article indexes cannot
reach.

- `resource_type.type` maps to `item_type` (dataset / software / thesis / …).
- `get` accepts a numeric id, `zenodo/<id>`, a `zenodo.org/(api/)records/<id>` URL, and a DOI such as
  `10.5281/zenodo.<id>`.
- PDF files (judged by the `key` suffix — `mimetype` is often absent in search results and the content URL ends
  in `/content`) go into `attachments` for `fetch` to take the open file.
- Parsing is the pure `record_to_item`.
- Anonymous search rejects `size` > 25 with a 400, so results page in 25-record batches.
- `--year` goes into the query as a `publication_date` range, with an exact-year local backstop.
