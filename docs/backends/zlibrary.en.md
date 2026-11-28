Gate: browser
Key: a book hash, book/<hash>, zlibrary/<path> or a Z-Library URL

# Z-Library

Book search and download from the shadow library, read-only, `item_type="book"`. Public copies, not an OA
licence. The pages are server-rendered, so it uses the `Session`/cookie transport shared with scihub, with its
own pacing, and needs no Playwright.

- It does not inherit `HttpBackend`, so it has neither its `_throttle` nor its tenacity retries.
- Before use it passes the site's "Checking your browser" proof of work: the constant is decoded out of an
  obfuscated string, the marker byte sits at `int(constant[0], 16)` of the digest, and `sha1(constant+n)` passes
  when `[i]==0xB0 && [i+1]==0x0B`; success writes `c_token`/`c_time` cookies and reloads.
- The marker position is keyed to the first hex digit, so a token is valid only for the page that issued it and
  is never cached across pages.
- The entry domain rotates: `z-library.by` 302s to the live front host and drops the path. Only the entry is
  configured; `_resolve_base` discovers the host from the redirect, mirrors are tried in order, and the path is
  appended to the discovered host.
- `search` runs a quoted query for `<z-bookcard>` candidates and post-filters title/author; `get` reads the
  `bookProperty` blocks plus `h1.book-title` / `i.authors`, with JSON-LD as a fallback only.
- ISBN-13 wins; `pages` is empty when it is `"0"`.
- `get_attachment` takes `/dl/<hash>` and verifies the `%PDF` magic; anonymous downloads have a daily quota (204
  or `限额已用完`) and say so when spent.
- Optional `email`/`password` log in through `POST /login` (`site_mode=books`); a failure is noted once and not
  retried per call.
- `capabilities` advertises `read` only (same reason as scihub).
- One book at a time, low rate.
