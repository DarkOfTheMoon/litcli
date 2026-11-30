"""``analyze citations``: the external echo of a subtree, DOI rows only.

Every row states the total citations, the last five years' count, a trend verdict and the first
citing titles. Rows without a DOI cannot be looked up and are marked as such; the closing line
always states the DOI coverage so the numbers are never read as the whole subtree.
"""
from __future__ import annotations

import json

from ...analysis import external, render
from ...analysis.resolve import Ambiguous, path_map, resolve
from ...effort import LEVELS  # noqa: F401  (documented set the parser mirrors)
from ...scoring import CURRENT_YEAR
from .cmd import emit, items_of, shared

#: Requests each effort level allows for this family.
CAPS = {"low": 300, "medium": 1000, "high": 3000, "max": 12000}

#: How many citing titles one row prints.
SHOWN_CITING = 3


def _recent(series: dict[str, int], year: int, window: int = 5) -> int:
    return sum(series.get(str(y), 0) for y in range(year - window, year))


def run(store, backend, args) -> int:
    rows = items_of(store, args)
    nodes = store.collections()
    paths = path_map(nodes)
    try:
        key = resolve(nodes, args.collection)
    except Ambiguous as exc:
        if exc.candidates:
            print(f"[ambiguous] {args.collection!r} matches {len(exc.candidates)} collections:")
            for candidate in exc.candidates:
                print(f"  {paths.get(candidate, candidate)}  ({candidate})")
        else:
            print(f"[unknown collection] {args.collection!r}")
        return 2
    parent = {n["key"]: n["parent"] for n in nodes}

    def under(coll: str) -> bool:
        cur, seen = coll, set()
        while cur and cur not in seen:
            if cur == key:
                return True
            seen.add(cur)
            cur = parent.get(cur)
        return False

    rows = [r for r in rows if any(under(c) for c in (r.get("collections") or []))]
    if not rows:
        emit(args, f"[{paths.get(key, key)}] matched 0 items")
        return 1

    budget = external.Budget({"openalex": CAPS.get(args.effort or "medium", CAPS["medium"])})
    year = CURRENT_YEAR
    hits = 0
    shown = rows if not args.limit else rows[: args.limit]
    lines: list[str] = []
    enriched = 0

    # Enrich the whole subtree first: ``--limit`` truncates display, not the work.
    payloads: dict[str, dict | None] = {}
    for row in rows:
        doi = row.get("doi") or ""
        payload = store.get_external(doi) if doi else None
        if payload is not None:
            hits += 1
        elif doi and not budget.hit_cap:
            payload = external.fetch_work(doi, budget)
            if payload is not None:
                store.put_external(doi, payload)
                enriched += 1
        payloads[row["key"]] = payload

    for row in shown:
        doi = row.get("doi") or ""
        payload = payloads.get(row["key"])
        series = (payload or {}).get("series") or {}
        citing = ((payload or {}).get("citing") or [])[:SHOWN_CITING]
        if getattr(args, "format", "table") == "json":
            lines.append(json.dumps({
                "key": row["key"], "doi": doi, "title": row.get("title") or "",
                "cited_by": None if payload is None else payload.get("cited_by"),
                "recent_5y": None if payload is None else _recent(series, year),
                "trend": (payload or {}).get("trend"),
                "nodoi": not doi, "citing": citing}, ensure_ascii=False))
            continue
        lines.append(
            f"  {row['key']}  cited={'-' if payload is None else payload.get('cited_by')}"
            f"  recent-5y={'-' if payload is None else _recent(series, year)}"
            f"  trend={(payload or {}).get('trend') or '-'}  {'nodoi' if not doi else ''}"
            f"  {row.get('title') or ''}")
        for title in citing:
            lines.append(f"    <- {title}")
    lines.append(render.tail(len(rows), sum(1 for r in rows if r.get("doi")), budget.spent(), hits,
                             enriched=enriched))
    emit(args, "\n".join(lines))
    return 0


def cmd_entry(cfg, args) -> int:
    store, backend = shared(cfg, args)
    return run(store, backend, args)


#: The CLI handler name the dispatcher imports.
cmd = cmd_entry
