# analyze: read-only analysis of the local library

[简体中文](analyze.md)

`analyze` produces read-only reports over the local Zotero library: structure, duplicates, tag vocabulary,
subtree ranking and external echo. It **never writes the library** — a run reads once through the
`iter_items_raw`/`iter_collections_raw` backend methods and lands a snapshot, after which every command reads
only the snapshot.

The command entry is the `litcli/commands/analyze/` package, scoring `litcli/analysis/score.py`, type weights
`litcli/analysis/profile.py`, collection resolution `litcli/analysis/resolve.py`, the snapshot
`litcli/analysis/store.py`, the external source `litcli/analysis/external.py`, and the output shapes
`litcli/analysis/render.py`.

## The snapshot

The snapshot is `$XDG_DATA_HOME/litcli/analysis.sqlite` (on Windows, `%LOCALAPPDATA%\litcli\analysis.sqlite`),
in WAL mode. Every command first compares the library's `Last-Modified-Version`: an unchanged version is
reused, a changed one rebuilds the whole file — via a sibling `.tmp` and `os.replace`, so an interruption
leaves no half snapshot. A snapshot over 30 days old is re-read even at the same version, and a corrupted file
is deleted and rebuilt.

The snapshot therefore always matches the current library version, which is exactly what the `version`/`built`
`analyze cache` reports state. Use `analyze cache --drop` / `--rebuild` to clear or force a rebuild.

## Commands

Every subcommand takes `--format table|json` (default `table`), `--out FILE` (write the report there instead
of stdout), and `--include-trashed` (count trashed items too). Under `--format json` each item, collection or
group is one object per line, `tree`/`tags`/`dupes` add a closing summary object, and `cache` is a single
object; the tail line stays plain text. Unmeasured values are `null`.

- `analyze tree`: the collection tree with per-node subtree item count, subcollection count and newest
  `dateAdded`. The closing block names where a cleanup starts: empty leaves `empty-leaves`, items filed under
  several roots `multi-collection`, unfiled items `standalone`.
- `analyze items <collection> [--seed KEY|DOI]... [--effort level] [--limit N]`: rank one subtree by evidence
  (all descendant collections included). `--seed` pins an item first (repeatable, DOI allowed) and feeds its
  references into the co-citation axis. `--limit` truncates display only (default 100, 0 = no cap), never
  participation. A collection may be given by key, unique name or unique path; a shared name lists every
  candidate with its path and exits 2.
- `analyze dupes`: likely double filings, grouped by normalized DOI then by normalized title + first author;
  only groups of two or more print.
- `analyze tags [--all-tags]`: tags by frequency, with `#`, `/` and `⛔` prefixed workflow tags kept apart;
  Zotero's automatic tags (`type == 1`) appear only under `--all-tags`. The closing line states the untagged
  count and share.
- `analyze citations <collection> [--effort level] [--limit N]`: the outside echo of the DOI-bearing items in
  a subtree (total citations, last-five-year count, trend, first citing titles).
- `analyze cache`: snapshot stats; `--stats` is the default, `--drop` deletes the snapshot (WAL sidecars
  included), `--rebuild` rebuilds now and reports the version it landed on.

## Evidence axes and verdict bands

An `items` row carries four axes, used to order rows only, never to judge directly:

- `a` classicness: age-normalized citations (capped at 20 per year, clipped to 0..1). No citation count
  (unenriched) is `-`; a missing year scores 0, an unparseable year is `-`.
- `b` position in the subtree's year span, 0..1.
- `c` seed co-citation: the share of the row's references the seeds also cite. No references is `-`.
- `d` type weight from the profile table, with an academic floor of 1.0.

`None` always renders as `-` and counts as 0 in the total, so **an unmeasured row never outranks a measured
one**. The `core`/`edge`/`weak` bands follow the floor rule: an academic type is at least `edge`; `a` or `c`
must reach its floor to lift a row to `core`; and **a row nothing was fetched for never reaches `core`** — it
has no `a`/`c` and should not claim it.

Each `--format json` line is one object: `key`/`doi`/`title`/`score`/`axes`/`verdict`/`reason`/`seed_ref`.
Note `axes` is keyed `a`/`b`/`c`/`d` and also carries the judging inputs `cited_by`/`age`; the citation count
can equally be read from the snapshot or `data get`.

## Budget, cache and the tail line

`--effort low|medium|high|max` (default medium) caps **external requests**: 300/1000/3000/12000 for
`items`/`citations`. The budget counts requests, is not charged for a cache hit, and is charged for a failure;
work stops at the cap and the remaining rows keep their local axes with `-`, never a reported 0.

The only external source is OpenAlex (keyless). `items` enriches seeds first, then remaining rows by
type/recency weight, never the same row twice; `citations` enriches DOI-bearing rows only. Every echo fetched
is written back to the snapshot, so a repeat run hits the cache instead of the source.

Every command ends with the tail contract:

```
scanned=N with-doi=M coverage=X% requests={source=K} cache-hits=H
```

`items`/`citations` add `enriched=K needed=K` — rows enriched against rows that need an external lookup (the
DOI-bearing rows) — so a partly enriched table is not read as the whole thing. `coverage` is the share carrying a DOI, and
`citations` numbers cover DOI rows only: read it before reading the counts.

## Exit codes

`0` normal; `1` empty subtree, no duplicate group, no fulltext or zero results; `2` ambiguous/unknown
collection, Zotero not running, or a bad argument. Ambiguity (including two identically named siblings sharing
one path) lists every `path (key)` and exits, ready to paste back. On an empty library `tree` prints
`[empty library]` but keeps the existing collections and still exits `0`.

## Conventions

- Item scope is top-level only: child notes and annotations are not counted; standalone attachments are (visible as `attachment` in the `type` column).
- Read-only: `Store.ensure` and the six commands go through `iter_items_raw`/`iter_collections_raw`/
  `library_version` only, never `add`/`patch`/`delete`/`attach`.
- Subtrees are selected by ancestor chain; a seed may live outside the subtree (it is pinned all the same);
  `--limit` affects display only.
- The coverage denominator is the whole subtree, not the displayed rows.
