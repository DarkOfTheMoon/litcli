"""``analyze items``: rank one subtree by evidence, with pinned seeds and an enrichment budget.

Enrichment order is deliberate: the seeds first (``c`` needs their references), then the rows
with the most type/recency weight, up to the effort cap. Everything the run did not fetch keeps
its local axes and prints ``-`` for the fetched ones, so an unbudgeted row never reads as a zero
and the tail states how many of the rows were actually enriched.
"""
from __future__ import annotations

import json

from ...analysis import external, render, score
from ...analysis.profile import for_rows
from ...analysis.resolve import Ambiguous, path_map, resolve
from .cmd import items_of, shared

#: Requests each effort level allows for this family.
CAPS = {"low": 300, "medium": 1000, "high": 3000, "max": 12000}

#: Seeds whose references feed the co-citation axis; a longer ``--seed`` list still gets pinned.
SEED_LIMIT = 5

#: Separator between a reason's numbers, matching the audit style of ``--why``.
_SEED_PREFIX = "seed="


def _is_doi(spec: str) -> bool:
    return spec.startswith("10.") or "/" in spec


def _subtree(rows: list[dict], nodes: list[dict], key: str) -> list[dict]:
    """Rows filed under ``key`` or any of its descendants."""
    parent = {n["key"]: n["parent"] for n in nodes}

    def under(coll: str) -> bool:
        cur, seen = coll, set()
        while cur and cur not in seen:
            if cur == key:
                return True
            seen.add(cur)
            cur = parent.get(cur)
        return False

    return [r for r in rows if any(under(c) for c in (r.get("collections") or []))]


def _seed_rows(all_rows: list[dict], seeds: list[str]) -> tuple[list[dict], list[str]]:
    """The seed rows and the specs that matched nothing (kept so the user sees the typo)."""
    by_key = {r["key"]: r for r in all_rows}
    by_doi = {(r.get("doi") or ""): r for r in all_rows if r.get("doi")}
    found, missing = [], []
    for spec in seeds:
        hit = by_doi.get(spec) if _is_doi(spec) else by_key.get(spec)
        if hit is None:
            missing.append(spec)
        elif hit not in found:
            found.append(hit)
    return found, missing


def _enrich(row: dict, budget: external.Budget, store) -> tuple[bool, dict | None]:
    """The row's echo from the cache or the source; ``(was fetched now, payload)``."""
    doi = row.get("doi") or ""
    if not doi:
        return False, None
    cached = store.get_external(doi)
    if cached is not None:
        return False, cached
    payload = external.fetch_work(doi, budget)
    if payload is None:
        return False, None
    store.put_external(doi, payload)
    return True, payload


def run(store, backend, args) -> int:
    rows_all = items_of(store, args)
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
    rows = _subtree(rows_all, nodes, key)
    if not rows:
        print(f"[{paths.get(key, key)}] matched 0 items")
        return 1

    seed_specs = [s for s in (getattr(args, "seed", None) or [])]
    seed_rows, missing_seeds = _seed_rows(rows_all, seed_specs)
    seed_keys = {r["key"] for r in seed_rows}
    # A seed may live outside the subtree; it is shown (pinned) all the same.
    known = {r["key"] for r in rows}
    rows.extend(r for r in seed_rows if r["key"] not in known)
    for spec in missing_seeds:
        print(f"[seed missing] {spec}")

    profile = for_rows(rows)
    budget = external.Budget({"openalex": CAPS.get(args.effort or "medium", CAPS["medium"])})
    needed = sum(1 for r in rows if r.get("doi"))
    enriched = 0
    hits = 0

    def enrich(row: dict) -> dict | None:
        nonlocal enriched, hits
        fetched, payload = _enrich(row, budget, store)
        enriched += 1 if fetched else 0
        hits += 1 if (payload is not None and not fetched) else 0
        row["cited_by_count"] = (payload or {}).get("cited_by")
        if payload and payload.get("trend"):
            row["trend"] = payload["trend"]
        return payload

    seed_refs: list[set[str]] = []
    seed_payloads = []
    for index, row in enumerate(seed_rows):
        payload = enrich(row)
        seed_payloads.append(payload)
        if index >= SEED_LIMIT:   # §7: only the first five seeds feed the co-citation axis
            continue
        refs = set((payload or {}).get("refs") or [])
        if refs:
            seed_refs.append(refs)

    # Seeds first (their refs feed ``c``), then by type/recency weight, never a seed twice.
    rest = [r for r in rows if r["key"] not in seed_keys]
    rest.sort(key=lambda r: (-(profile.type_weight.get(r.get("type") or "", 0.2)),
                             -score.axes(r, profile, [], {})["b"]))
    refs_by_doi: dict[str, set[str]] = {}
    for row in rest:
        if budget.hit_cap:
            break
        payload = enrich(row)
        if payload:
            refs_by_doi[row.get("doi") or ""] = set(payload.get("refs") or [])

    ordered = []
    for row in seed_rows + rest:
        parts = score.axes(row, profile, seed_refs, refs_by_doi)
        parts["cited_by"] = row.get("cited_by_count")
        parts["age"] = (score.scoring.CURRENT_YEAR - int(row["year"])
                        if str(row.get("year") or "").isdigit() else None)
        if row["key"] in seed_keys:
            verdict, reason = "seed", f"{_SEED_PREFIX}{row.get('doi') or row['key']}"
            if not row.get("doi"):
                reason += " seed-nodoi"
        else:
            verdict, reason = score.judge(parts, row.get("type") or "", row.get("cited_by_count") is not None)
        flags = "nodoi" if not row.get("doi") else ""
        ordered.append({
            "key": row["key"], "doi": row.get("doi") or "", "title": row.get("title") or "",
            "type": row.get("type") or "", "flags": flags,
            "parts": parts, "verdict": verdict, "reason": reason,
            "score": round(score.total(parts, profile), 3),
            "cited": row.get("cited_by_count"),
            "age": score.scoring.CURRENT_YEAR - int(row["year"]) if str(row.get("year") or "").isdigit() else None,
            "co": parts.get("c"),
            "is_seed": row["key"] in seed_keys,
        })
    ordered.sort(key=lambda r: (0 if r["is_seed"] else 1, -r["score"],
                                0 if r["parts"].get("a") is not None else 1, r["key"]))
    shown = ordered if not args.limit else ordered[: args.limit]

    if args.format == "json":
        lines = [json.dumps(render.item_row(r, r["parts"], r["verdict"], r["reason"]),
                            ensure_ascii=False) for r in shown]
    else:
        lines = [render.table([dict(r, score=f"{r['score']:.2f}") for r in shown])]
    lines.append(render.tail(len(rows), needed, budget.spent(), hits, enriched=enriched))
    text = "\n".join(lines)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as fh:
            fh.write(text + "\n")
    else:
        print(text)
    return 0


def cmd_entry(cfg, args) -> int:
    store, backend = shared(cfg, args)
    return run(store, backend, args)


#: The CLI handler name the dispatcher imports.
cmd = cmd_entry
