Gate: none
Key: a DOI, doaj/<DOI>, a doi.org URL or a fulltext URL

# DOAJ

The DOAJ open-access journal article index (`doaj.org/api/search/articles`), read-only, no key. Every record is
OA by definition, and a hit hands over to the legitimate OA full-text chain.

- Queries are Lucene: `*` is the only accepted match-all (`*:*` is rejected as a disallowed Lucene feature).
- A URL used as an exact term has its Lucene reserved characters backslash-escaped (`?` and `&` unescaped
  answer 400).
- Free text and field values are quoted; `--title/--author/--container` map to `bibjson.title` /
  `bibjson.author.name` / `bibjson.journal.title`, and `--year` is `bibjson.year`.
- Parsing is the pure `record_to_item`: the API wrapper `{bibjson: …}` and a bare `bibjson` are both accepted,
  and a doi.org prefix in the identifier is stripped.
- `get` looks a DOI up; a record without one is keyed by its fulltext URL and found by `bibjson.link.url`.
- `pageSize` is capped at 100 server-side, so larger limits page.
