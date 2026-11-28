Gate: none
Key: a DOI, a 40-character paper id or a paper URL

# Semantic Scholar

The Semantic Scholar graph API, read-only, no key (`x-api-key` raises the rate). The first fallback after
OpenAlex.

- It answers all three axes: `related` uses its recommendations endpoint as the semantic-neighbour stand-in.
- An identifier normalizes to one of three shapes — `DOI:<doi>`, a 40-character paperId, or a paper URL; a 404
  becomes `NotFound`.
- The edges have no sort parameter, so results rank locally by citations and then truncate.
- The recommendations endpoint can hand the seed itself back; it is removed by paperId or DOI.
- The shared key-free pool is throttled hard, which is why the chain puts it after OpenAlex rather than before.
- An attachment is carried only when the page has a legal PDF; the URL prefers the DOI.
- `search` is free-text; field filters do not participate.
