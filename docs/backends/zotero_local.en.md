Gate: none
Key: a local Zotero item key

# Zotero local library

The Zotero 10 local API (`localhost:23119/api`; `users/0` is the local-library alias), read + write +
attachments, and **no zotero.org Web API key**. A request while the app is down fails with a hint to start
Zotero.

- `search` uses `qmode=everything`: the default `titleCreatorYear` skips the abstract field, and a term that
  only the abstract carries (or a Chinese one) needs it to hit. Field filters fold into the single `q`.
- Write requests (POST/PATCH/DELETE) carry `If-Unmodified-Since-Version` for concurrency control and echo
  back `Zotero-Server-ID`.
- `Zotero-Server-ID` comes from an `/api` response header, not from the `/connector/ping` body (that one is the
  HTML "Zotero is running"); it is fetched once by a tiny GET and cached.
- Reads use `localhost` as the key; writes need a local authorization key: with no `api_key` configured the
  backend calls `/api/local/authorize` to raise the UI prompt, and `litcli backends authorize zotero` walks the
  same chain and writes the key back to `[backends.zotero].api_key`.
- A write body is a bare JSON array (not the Web API's `{"items": [...]}`); a 200 can still carry `failed`, and
  the reason lives there — an empty key is not success.
- `delete` uses DELETE; `attach` creates a link-mode attachment: a local path → `linked_file`, a URL →
  `linked_url`, never a file copy.
- `/items?collection=X` is actually ignored and returns the whole library, so collection members are attributed
  locally from each item's `collections` field; a recursive listing expands the collection tree first.
- Attachment read: a key that is itself an attachment returns its file, otherwise the first PDF among the
  parent item's children.
- `ping()` gives `backends status` a lightweight single-item GET probe.
