Gate: anubis
Key: a handle, doab/<handle> or a DOAB handle URL

# DOAB

DOAB (open-access books) search, read-only, `item_type="book"`, no key. Legitimate OA books, filling the book
slot that is not a shadow library.

- The instance uses **Anubis**, and the two walls are handled separately: `/rest/*` answers every non-JS client
  403 (`You address is not allowed to access this API.`), so search goes through the wall-free OpenSearch Atom
  feed (`/open-search/*`) instead.
- `/handle/*` is a **solvable** proof of work: `sha256(randomData + n)` with `difficulty` leading hex zeros,
  exchanged at `api/pass-challenge?id&response&nonce&redir` for an auth cookie, after which pages read
  normally. The work is done with the local `hashlib`, nothing rewritten or bypassed.
- The cookie is reused through the jar and the challenge solved once; Anubis also serves the check with a 200,
  and the refetch goes past the cache so a stale challenge is never kept.
- Details sit in `<h5>label</h5>value` blocks (ISBN / publisher / pages / DOI / Download Url(s) / Rights…); the
  title comes from the `page-header` `h1`/`h2` and degrades to `<title>`.
- Publisher/imprint handles mixed into the feed (title `Untitled`, no date/summary) are dropped by
  `is_imprint_placeholder`; `get` reports "not a book" on `DC.type=publisher`.
- Authors come from every `DC.creator`/`DC.contributor` meta: the `<h5>Author(s)</h5>` block puts each person in
  its own `<div>`, so the generic block regex only sees the first.
- `get_attachment` tries every Download Url in turn and counts only `%PDF` magic (on some records the first link
  is a DOI/publisher landing page); it fails only when none is a PDF.
- `--year` is a post-filter that pages through for enough matches.
- The pure functions `solve_challenge` / `page_to_item` / `feed_to_items` / `entry_to_item` cover the thin
  adapter; `link.get("href")` — Element's `[]` is a child index.
