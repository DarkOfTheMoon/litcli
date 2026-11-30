"""``analyze tree``: the collection tree with per-node load, age and cross-root attribution.

Counts include the subtree, so a root shows how much a whole branch carries. The closing block
names the things a cleanup starts from: empty leaves, items filed under several roots, orphans.
"""
from __future__ import annotations

import json

from ...analysis import render
from .cmd import emit, items_of, shared


def _counts(rows: list[dict], nodes: list[dict]) -> tuple[dict[str, int], dict[str, str]]:
    """``({collection key: items in its subtree}, {collection key: newest dateAdded})``."""
    parent = {n["key"]: n["parent"] for n in nodes}

    def chain(key: str) -> set[str]:
        out, cur, seen = set(), key, set()
        while cur and cur in parent and cur not in seen:
            seen.add(cur)
            out.add(cur)
            cur = parent.get(cur)
        return out

    totals = {key: 0 for key in parent}
    newest: dict[str, str] = {}
    for row in rows:
        # One row counts once per ancestor, however many of its collections lead there.
        touched: set[str] = set()
        for coll in row.get("collections") or []:
            touched |= chain(coll)
        for ancestor in touched:
            if ancestor in totals:
                totals[ancestor] += 1
                if row.get("date_added", "") > newest.get(ancestor, ""):
                    newest[ancestor] = row["date_added"]
    return totals, newest


def _root(key: str, parent: dict[str, str]) -> str:
    cur, seen = key, set()
    while cur in parent and parent[cur] and cur not in seen:
        seen.add(cur)
        cur = parent[cur]
    return cur


def run(store, args) -> int:
    rows = items_of(store, args)
    nodes = store.collections()
    parent = {n["key"]: n["parent"] for n in nodes}
    name = {n["key"]: n["name"] for n in nodes}
    totals, newest = _counts(rows, nodes)

    records: list[dict] = []

    def walk(key: str, depth: int) -> None:
        children = sorted((k for k in parent if parent[k] == key), key=lambda k: name[k].lower())
        records.append({"key": key, "name": name.get(key, ""), "parent": parent.get(key) or "",
                        "depth": depth, "items": totals.get(key, 0),
                        "subcollections": len(children),
                        "newest": newest.get(key, "")[:10] or "-"})
        for child in children:
            walk(child, depth + 1)

    roots = sorted((k for k in parent if not parent[k]), key=lambda k: name[k].lower())
    for root_key in roots:
        walk(root_key, 0)

    leaves = [k for k in parent if not any(parent[v] == k for v in parent)]
    leaves_empty = [k for k in leaves if not totals.get(k)]
    multi = sum(1 for row in rows
                if len({_root(c, parent) for c in row.get("collections") or [] if c in parent}) > 1)
    standalone = sum(1 for row in rows if not row.get("collections"))
    if getattr(args, "format", "table") == "json":
        lines = [json.dumps(r, ensure_ascii=False) for r in records]
        lines.append(json.dumps({"collections": len(nodes), "items": len(rows), "multi_collection": multi,
                                 "standalone": standalone, "empty_leaves": leaves_empty},
                                ensure_ascii=False))
    else:
        lines = [f"{'  ' * r['depth']}{r['key']}  items={r['items']}  subcollections={r['subcollections']}"
                 f"  newest={r['newest']}  {r['name']}" for r in records]
        lines.append(f"collections={len(nodes)} items={len(rows)} multi-collection={multi}"
                     f" standalone={standalone}")
        lines.append(f"empty-leaves={len(leaves_empty)}: {', '.join(leaves_empty) or '-'}")
    lines.append(render.tail(len(rows), sum(1 for r in rows if r.get("doi")), {}, 0))
    if not rows:
        lines.insert(0, '{"empty_library": true}' if getattr(args, "format", "table") == "json"
                     else "[empty library]")
    emit(args, "\n".join(lines))
    return 0


def cmd_entry(cfg, args) -> int:
    store, _backend = shared(cfg, args)
    return run(store, args)


#: The CLI handler name the dispatcher imports.
cmd = cmd_entry
