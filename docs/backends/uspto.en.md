Gate: none
Key: a patent number

# USPTO

USPTO patent full-text search (`POST api.uspto.gov/api/v1/patent/search`), read-only, **key-gated** (free
registration at developer.uspto.gov). Public patent records in the key-free Crossref/OpenAlex corpora approach
zero, so this backend is the primary patent channel.

- With no `api_key` configured, `search`/`get` raise `AuthRequired` and the CLI degrades instead of hard-failing.
- 401/403 also become `AuthRequired`, naming the `api_key` check (usually an invalid or unauthorized key).
- The request body is `{"query": {"fq": ["<term>"]}, "start": 0, "limit": n}`; a patent's identity is its
  application number/title, so field filters do not participate.
- `get` queries `fq=patent_id:<key>` for an exact match — **unverified**: no live response confirmed that the
  server treats `patent_id` as an exact field (the parser reads the official `patent_patent_id`), so a changed
  alias would turn every key into a miss rather than an error.
- Record fields follow the official docs and degrade when missing (PatentsView-style aliases are tolerated too).
- `url` points at the Google Patents browse page, not a download.
- Automatic full-text PDF fetch is not promised: the download endpoint needs separate authorization, so
  `get_attachment` raises `Unsupported`.
