Gate: browser
Key: a CNKI result URL, or free text to run as a search

# CNKI

CNKI Chinese title-metadata search, read-only. It does not inherit the HTTP base: Playwright drives a
**visible** Chromium reusing the user's **logged-in** separate profile (`~/.config/litcli/cnki-chrome`, not the
main Chrome). Only public metadata is taken from the result list; paywalled full text stays out of scope.

- CNKI always answers a headless client with a slider captcha (the probe lands on `/verify/home`), so `headless`
  defaults to False; the user solves the slider in the visible browser and nothing is bypassed
  programmatically.
- The `kw` simple-search box matches the whole string as one fuzzy term (`风电叶片复合材料疲劳损伤寿命预测` run
  together yields 0 hits); whitespace and `+` mean OR, and only `*` means AND.
- Before submission `kw_expression` splits every CJK run of 5+ characters with jieba and joins the words with
  `*`; a query that already carries `*`/`+`/AND/OR/NOT is left as typed. Without jieba the run goes out as-is.
- Parsing is two layers: the pure `rows_to_items` (virtual row dicts → items, offline-testable) against the thin
  `_virtualize_rows` adapter; a CNKI redesign touches only the adapter.
- A whole CJK author string becomes the family, with `given` empty.
- Rows that never render split two ways: still on the slider raises `BotWall`, otherwise "the layout may have
  changed".
- `get` opens the detail page for its title; a slider or login page raises a clear `KeyError` rather than
  fabricating a record.
