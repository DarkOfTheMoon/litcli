Gate: none
Key: a DOI, a doi.org URL, an openalex.org work URL or a bare W-id

# OpenAlex

The open scholarly graph on `api.openalex.org` (papers, books, patents), read-only. An abstract arrives as an
inverted index and has to be rebuilt.

- It answers all three graph axes, and it is the only source that answers them inline: `refs` / `citing` /
  `related` can all run here.
- The key-free daily budget is **shared per egress IP**; the 429 reads `Insufficient budget`, resets at UTC
  midnight, and backoff is useless. An `[backends.openalex] api_key` (appended as `?api_key=`) replaces it with
  the key's own budget.
- A 403 body names the real cause (`key_not_activated` and the like) and is carried into the message along
  with the status, so it is no longer read as a bot wall.
- `url` is a real landing page (`https://doi.org/<doi>` → the OA landing page → the openalex.org page), never
  a bare DOI.
- `per_page` is capped at 200 server-side; `filter` is split on commas, so a value containing one (an author
  such as `Bonaventura, J.`) must be double-quoted or the whole query 400s.
- `references` / `related` read the parent work's inline W-id list, fetch the FULL set in 50-id batches, then
  rank and truncate: ranking by citations requires the full set, or the highest-cited works past the list's
  front are silently lost. `references` always ranks by citations; `related` keeps the inline order by default.
- A failed batch costs only its own ids; only "nothing at all came back" re-raises, so a 429 and "this paper
  cites nothing" stay distinguishable in the CLI.
- `citing` is one request: `filter=cites:<W-id>&sort=cited_by_count:desc`.
- A work without a DOI keeps its W-id as the key and is still addressable by `get`.
- `get_attachment` takes the `best_oa_location` legal OA PDF link.
