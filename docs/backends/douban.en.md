Gate: browser
Key: a subject id, douban/<id>, subject/<id> or a Douban book URL

# Douban

Douban book search, read-only, `item_type="book"`. There is no public API (`api.douban.com/v2/book/search`
answers 400 without an app key), so, as with CNKI, Playwright renders the pages.

- Scraping is weaker than CNKI's: the search page's SSR injects `window.__DATA__` directly (top-level `count` /
  `error_info` / `items`), and a card already carries title / url / id / rating / abstract (one
  "author / publisher / year / price" line), so `headless` defaults to **True**.
- Only risk control (`检测到异常流量`) needs a visible browser; nothing is bypassed — a re-run retries it.
- `search` returns **candidate** cards only; a rating stays in `extra` and is not promoted to a metadata field.
- `get` opens `book.douban.com/subject/<id>/` and reads `#info`: it is block-level, so `innerText` separates the
  pairs with `\n`, **not `|`**; `_parse_info` splits each `label: value` line.
- The full record (author list / ISBN / publisher / pages / year) is completed only by `get`.
- Parsing is split into pure functions (`window_data_to_items` / `_parse_info` / `_subject_to_item`) against the
  Playwright adapter (`_read_payload` / `_wait_for_info`); `#info` is filled by JS, so the wait is on content,
  not on node existence.
- `count: 0` with no `error_info` is a real empty result; a page with no `__DATA__` is risk control or a layout
  change and raises `BotWall`.
- Public bibliographic metadata only, at a low rate.
