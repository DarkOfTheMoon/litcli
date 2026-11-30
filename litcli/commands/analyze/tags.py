"""``analyze tags``: the tag vocabulary by frequency, workflow tags kept apart.

Workflow tags carry fixed prefixes (``#nosource``, ``/unread``, ``⛔ …``) and are separated so
they do not read as topics. Zotero's automatic tags (``type == 1``) are listed only with
``--all-tags``: they are mostly machine noise and would drown the vocabulary.
"""
from __future__ import annotations

import json

from ...analysis import render
from .cmd import emit, items_of, shared

#: Prefixes of tags the workflow writes.
WORKFLOW_PREFIXES = ("#", "/", "⛔")


def _kind(tag: str) -> str:
    return "workflow" if tag.startswith(WORKFLOW_PREFIXES) else "topical"


def run(store, args) -> int:
    rows = items_of(store, args)
    all_tags = bool(getattr(args, "all_tags", False))
    counts: dict[str, int] = {}
    kinds: dict[str, str] = {}
    untagged = 0
    for row in rows:
        tags = row.get("tags") or []
        if not tags:
            untagged += 1
            continue
        for entry in tags:
            tag = entry.get("tag") or ""
            if not tag or (entry.get("type") == 1 and not all_tags):
                continue
            counts[tag] = counts.get(tag, 0) + 1
    for tag in counts:
        kinds[tag] = _kind(tag)

    ordered = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))

    scanned = len(rows)
    share = round(100 * untagged / scanned) if scanned else 0
    if getattr(args, "format", "table") == "json":
        lines = [json.dumps({"tag": tag, "count": count, "kind": kinds[tag]}, ensure_ascii=False)
                 for tag, count in ordered]
        lines.append(json.dumps({"tags": len(counts), "untagged": untagged, "untagged_share": share}))
    else:
        lines = [f"  {count:>5}  {kinds[tag]:<8}  {tag}" for tag, count in ordered]
        lines.append(f"tags={len(counts)} untagged={untagged} untagged-share={share}%")
    lines.append(render.tail(scanned, sum(1 for r in rows if r.get("doi")), {}, 0, enriched=None))
    emit(args, "\n".join(lines))
    return 0 if scanned else 1


def cmd_entry(cfg, args) -> int:
    store, _backend = shared(cfg, args)
    return run(store, args)


#: The CLI handler name the dispatcher imports.
cmd = cmd_entry
