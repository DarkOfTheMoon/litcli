Gate: none
Key: an OL… id, or a /works/OL… / /books/OL… key

# OpenLibrary

Open book metadata from `openlibrary.org/search.json`, read-only, `item_type="book"`. Open books, covers and
previews.

- **Not built in by default**: some networks have no route to it, so it must be enabled explicitly in config.
- `search` is one free `q`; field words fold into it, and `limit` is capped at 100.
- `get` picks `<site>/works/<id>.json` or `<site>/books/<id>.json` from the key's shape and uses the last path
  segment as the identifier; a bare `OL…` id with no prefix defaults to `/works/`.
- A record carries only title/authors/first-publish year/cover id — no abstract and no DOI.
- Authors are split into family/given at the last token.
