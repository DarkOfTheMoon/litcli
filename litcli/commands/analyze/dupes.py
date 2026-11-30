"""``analyze dupes``: items that are probably the same work filed twice.

Grouped by normalized DOI first, then by normalized title plus first author. Only groups of two
or more print; a DOI-less pair without a matching author is left alone rather than guessed.
"""
from __future__ import annotations

import json

from ...aggregate import norm_doi, norm_title
from ...analysis import render
from ...analysis.resolve import path_map
from .cmd import emit, items_of, shared


def _first_author(row: dict) -> str:
    # Stored creators are Zotero's raw dicts (``lastName``/``name``); snapshots written before
    # the normalized shape used ``family``, so all three are read.
    creators = row.get("creators") or []
    first = creators[0] if creators else {}
    return first.get("family") or first.get("lastName") or first.get("name") or ""


def _groups(rows: list[dict]) -> list[list[dict]]:
    """Duplicate groups, DOI-keyed first, then title-keyed for the rows a DOI did not cover."""
    groups: list[list[dict]] = []
    left = list(rows)
    for keyfunc in (lambda r: norm_doi(r.get("doi") or ""),
                    lambda r: f"{norm_title(r.get('title') or '')}|{_first_author(r).lower()}"):
        buckets: dict[str, list[dict]] = {}
        rest = []
        for row in left:
            key = keyfunc(row)
            if key and key != "|":
                buckets.setdefault(key, []).append(row)
            else:
                rest.append(row)
        for members in buckets.values():
            if len(members) > 1:
                groups.append(members)
        left = [row for members in buckets.values() if len(members) == 1 for row in members] + rest
    return groups


def run(store, args) -> int:
    rows = items_of(store, args)
    paths = path_map(store.collections())
    groups = _groups(rows)
    if getattr(args, "format", "table") == "json":
        lines = [json.dumps({"group": number, "key": row["key"], "doi": row.get("doi") or "",
                             "title": row.get("title") or "", "type": row.get("type") or "",
                             "added": row.get("date_added", "")[:10],
                             "collections": [paths.get(c, c) for c in row.get("collections") or []]},
                            ensure_ascii=False)
                 for number, members in enumerate(groups, 1) for row in members]
    else:
        lines = []
        for number, members in enumerate(groups, 1):
            lines.append(f"[{number}] {len(members)} copies  {members[0].get('title') or ''}")
            for row in members:
                colls = ", ".join(paths.get(c, c) for c in row.get("collections") or []) or "-"
                lines.append(f"  {row['key']}  {row.get('type') or '-'}"
                             f"  added={row.get('date_added', '')[:10] or '-'}  [{colls}]")
    lines.append(f"groups={len(groups)}")
    lines.append(render.tail(len(rows), sum(1 for r in rows if r.get("doi")), {}, 0))
    emit(args, "\n".join(lines))
    return 0 if groups else 1


def cmd_entry(cfg, args) -> int:
    store, _backend = shared(cfg, args)
    return run(store, args)


#: The CLI handler name the dispatcher imports.
cmd = cmd_entry
