Gate: none
Key: an arXiv id (the stored key drops any version suffix)

# arXiv

Metadata search over arXiv's open API (Atom/XML), read-only; it can additionally hand back PDF direct links
as attachments. Items are normalized by arXiv id.

- arXiv throttles per IP and answers a burst with `HTTP 429 Rate exceeded.`; 429/5xx go through the base
  class's exponential backoff.
- Once the 429 retries are spent it does not raise the bare status but says the network is being throttled,
  to retry shortly or set `mailto` in `[backends.arxiv]` for the polite pool.
- The UA is descriptive (tool name plus an optional contact address) and `[backends.arxiv].mailto` rides in
  it; pacing is one request per three seconds by default.
- Free text goes out as an unquoted `all:` (so arXiv ANDs the tokens instead of treating a natural phrase as
  an exact string and finding nothing).
- `ti:`/`au:` values are quoted: an unquoted multi-word value (say `Droniou, J.`) becomes a bare OR over the
  whole corpus.
- A year is translated into `submittedDate:[YYYY01010000 TO YYYY12312359]`, the parts joined with `AND`.
- The key goes into an `id:` query as given (a version still matches); only the stored item key is shortened
  (`2006.12345v1` → `2006.12345`), and `get` raises `KeyError` on a miss.
- `get_attachment` downloads `arxiv.org/pdf/<id>` directly.
