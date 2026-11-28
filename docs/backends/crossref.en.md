Gate: none
Key: a DOI, doi:<DOI>, a doi.org URL or crossref:<DOI>

# Crossref

Authoritative open metadata for DOI-registered works (papers, books, proceedings, patents) on
`api.crossref.org/works`, read-only, no key; a `mailto` buys a better quota.

- Search goes through `query.bibliographic`; `--title/--author/--container` map to `query.title` /
  `query.author` / `query.container-title`, and `--year` becomes a whole-year `from-pub-date` +
  `until-pub-date` window.
- JATS/HTML tags in an abstract are stripped.
- Access is backward only: `refs` uses the publisher-deposited `reference[]`, and Crossref has no forward
  (cited-by) endpoint.
- A reference entry with a DOI keeps it; one without keeps its unstructured text as the title, which is
  still enough to score and show.
- A key is a DOI: the `doi:` / `DOI:` / `https://doi.org/` / `crossref:` prefixes are stripped before the
  lookup — keeping one would spell a DOI as "doi:10.…", which 404s.
- Record types map to CSL: `posted-content` is a preprint and still becomes `article`.
- Patent records are near zero here; patents go through `uspto`.
