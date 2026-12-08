"""``data``: local-store reads and writes (get/add/set/del/attach/tree/members).

Writes go through the backend's ``_require("write")``, so a read-only backend raises
``NotSupportedError`` and the CLI reports it as ``[skipped]``.
"""
from __future__ import annotations

import json
import sys

from .. import fulltext as fulltext_mod, metadata
from ..citation import render_intext
from ..config import get_backend
from ..errors import BadInput
from ..models import AcademicItem, normalize_author_name
from ..provenance import stamp
from .keys import normalize_export_key, resolve_backend, split_source
from .render import flatten, present

# Fields ``data add --to`` may fill when the target is blank. ``aggregate._merge_two`` fills the
# same bibliographic ones (plus title, which it never needs to merge) but is not reused: it works
# on items, not on the patch dict, and appends creators differently.
_MERGE_FIELDS = ("title", "abstract", "year", "doi", "url", "container_title", "volume",
                 "issue", "page", "publisher", "isbn", "edition")


def _resolve(cfg, args):
    """The backend and bare key: an explicit --backend wins, then the key's own source prefix."""
    return resolve_backend(cfg, args.backend, args.key, fallback="zotero")


def _writable(backend) -> None:
    """Fail fast and loudly before a write: the local store must be up (no silent no-op)."""
    ensure_running = getattr(backend, "ensure_running", None)
    if ensure_running:
        ensure_running()


def cmd_data_get(cfg, args) -> int:
    backend, key = _resolve(cfg, args)
    if getattr(backend, "access", "") != "local":
        # "arxiv/1806.09180" resolves on arXiv but 404s on the DOI backends; the local API
        # wants its own item key, so only the public backends get the normalization.
        key = normalize_export_key(key, backend.name)
    item = stamp([backend.get(key)], backend)[0]
    print(present(item, args.format, no_cite=True))
    if args.format == "table" and item.abstract:
        print(f"\n  {item.abstract[:260]}")
    if args.format == "table" and item.attachments:
        print(f"  attachments: {', '.join(item.attachments)}")
    return 0


def cmd_data_add(cfg, args) -> int:
    """Ingest metadata (``data add --title..`` / ``--csl``) or metadata + fulltext (``data add --pdf``).

    The only write entry point for metadata: with ``--pdf`` it extracts candidates heuristically,
    shows them for review, and writes only after an interactive confirmation. ``--force`` skips the
    dedup / completeness gate; ``--yes`` skips the interactive prompt (both together let you write
    without any prompt). ``--to`` merges into an existing item instead (blank fields only, missing
    authors appended, collections unioned) and skips the gate, since landing on a duplicate is the
    point there.
    Written entries pass the ``should_import`` dedup / completeness gate to prevent the local
    store from exploding.
    """
    backend = get_backend(args.backend or "zotero", cfg)
    _writable(backend)
    items: list[AcademicItem] = []
    if args.pdf:
        item = metadata.extract_metadata(args.pdf)
        item.source = backend.name
        items = [item]
        print("--- Heuristic extraction from PDF first page (for review) ---")
        print(f"  title: {item.title}")
        print(f"  authors: {', '.join(a.get('family','') for a in item.creators) or '-'}")
        print(f"  year: {item.year or '-'}")
        if item.abstract:
            print(f"  abstract: {item.abstract[:120]}")
        if not (item.title or item.creators or item.year):
            print("[warning] No fields were extracted; use --csl or fill them in by hand instead of writing blindly")
    elif args.csl:
        # A ``--format csljson`` export is a JSON array: take every record in it.
        with open(args.csl, encoding="utf-8") as f:
            csl = json.load(f)
        records = csl if isinstance(csl, list) else [csl]
        items = [AcademicItem.from_csl(record, source=backend.name) for record in records]
        if not items:
            print("[skipped] the CSL file holds no items")
            return 2
    else:
        creators = _creators_from_args(args.creator)
        items = [AcademicItem(
            source=backend.name, title=args.title, creators=creators, year=args.year,
            doi=args.doi, url=args.url, abstract=args.abstract, item_type=args.type,
        )]

    _, to = split_source(args.to) if args.to else ("", "")
    if to and len(items) > 1:
        raise BadInput("--to merges a single record; drop it for a batch, or merge the records one by one")

    # Dedup / completeness gate, per record (skipped with --force, and with --to since the point
    # there is to land on the duplicate): a batch import keeps the records that pass and names the
    # ones it dropped. Gated before the review prompt, so a record the library already has does not
    # ask for a confirmation it will not use.
    kept = []
    skipped = 0
    for item in items:
        if not (args.force or to):
            try:
                existing = backend.search(item.doi or item.title, limit=20)
            except Exception as exc:
                # An empty list would read as "no duplicate"; say the check did not run.
                existing = []
                print(f"[warning] duplicate check failed ({exc}); continuing unchecked",
                      file=sys.stderr)
            ok, reason = fulltext_mod.should_import(item, existing)
            if not ok:
                print(f"[skipped] {reason}")
                skipped += 1
                continue
        kept.append(item)

    # Heuristic metadata (--pdf) is noisy: confirm before mutating the library, unless --yes/--force.
    # In a non-interactive context (no TTY, piped) input() raises EOFError -> cancel (safe default).
    if kept and args.pdf and not (args.force or args.yes):
        if not sys.stdin.isatty():
            raise BadInput("no terminal for the y/N review; re-run with --yes to write the candidate as is")
        print("  Confirm writing this item to the library? [y/N]", end=" ", flush=True)
        try:
            answer = input().strip().lower()
        except (EOFError, KeyboardInterrupt):
            answer = "n"
        if answer not in ("y", "yes"):
            print("[skipped] user cancelled")
            return 2

    colls = _collection_keys(args)
    if to:
        existing = backend.get(to)
        fields = _merge_fields(existing, items[0], colls)
        if not fields:
            # Nothing to write is a success: re-running the same merge must not break `&&` chains.
            print(f"[skipped] {to} already carries every field")
            return 0
        it = backend.patch(to, fields, item=existing)
        print(f"Merged [{backend.name}] {to} fields={','.join(sorted(fields))}")
        print(present(it, "table", no_cite=True))
        return 0
    for item in kept:
        key = backend.add(item, colls)
        print(f"Added [{backend.name}] key={key}")
    if skipped:
        print("  To force-add the skipped records, use --force")
        return 2
    return 0


def _creators_from_args(values) -> list[dict]:
    """``["Family, Given", ...]`` -> the creator dict shape the model uses (blanks dropped)."""
    return [normalize_author_name(v) for v in values if (v or "").strip()]


def _collection_keys(args) -> list[str]:
    """The given collection keys, de-duplicated, empty entries dropped (``--collection ""`` -> ``[]``)."""
    return list(dict.fromkeys(c for c in (args.collection or []) if c))


def _creator_key(creator) -> tuple:
    """Identity of a creator: family+given, the ``literal`` name standing in for the family.

    Read-back turns Zotero's single-field ``name`` into ``family``, so the two must share one
    slot or an institutional author is appended again on every re-run.
    """
    return (creator.get("family") or creator.get("literal", ""), creator.get("given", ""))


def _merge_fields(existing, candidate, collections) -> dict:
    """Fields to patch so ``candidate`` lands on ``existing`` without losing anything there.

    Blanks only: a value already present wins. Creators are appended when new (family+given,
    or the literal name), collections are unioned. Empty dict means there is nothing to write.
    """
    fields = {}
    for name in _MERGE_FIELDS:
        value = getattr(candidate, name, "")
        if value and not getattr(existing, name, ""):
            fields[name] = value

    seen = {_creator_key(c) for c in existing.creators}
    added = []
    for c in candidate.creators:
        key = _creator_key(c)
        if key != ("", "") and key not in seen:
            added.append(c)
            seen.add(key)
    if added:
        fields["creators"] = list(existing.creators) + added
    current = list((existing.extra or {}).get("collections") or [])
    union = current + [c for c in collections if c not in current]
    if union != current:
        fields["collections"] = union
    return fields


def cmd_data_set(cfg, args) -> int:
    backend, key = _resolve(cfg, args)
    _writable(backend)
    fields = {k: v for k, v in {
        "title": args.title, "abstract": args.abstract, "year": args.year,
        "doi": args.doi, "url": args.url,
    }.items() if v is not None}
    if args.creator is not None:
        fields["creators"] = _creators_from_args(args.creator)
    # A replacement list: ``--collection ""`` moves the item out of every collection.
    if args.collection is not None:
        fields["collections"] = _collection_keys(args)
    it = backend.patch(key, fields)
    print(f"Updated [{backend.name}] {key}")
    print(present(it, "table", no_cite=True))
    return 0


def cmd_data_del(cfg, args) -> int:
    backend, key = _resolve(cfg, args)
    _writable(backend)
    backend.delete(key)
    print(f"Deleted [{backend.name}] {key}")
    return 0


def cmd_data_attach(cfg, args) -> int:
    backend, key = _resolve(cfg, args)
    _writable(backend)
    att_key = backend.attach(key, args.src)
    print(f"Attached fulltext [{backend.name}] {key} attachment-key={att_key or '-'} src={args.src}")
    return 0


def _collection_path_map(backend) -> dict:
    """Build a {key: "parent / child / grandchild"} path map from backend.collection_tree()."""
    nodes = backend.collection_tree()
    name = {n["key"]: n["name"] for n in nodes}
    parent = {n["key"]: n["parent"] for n in nodes}
    out = {}
    for k in name:
        parts, cur, seen = [], k, set()
        while cur and cur in name and cur not in seen:
            seen.add(cur)
            parts.insert(0, name[cur])
            cur = parent.get(cur)
        out[k] = " / ".join(parts)
    return out


def render_tree(nodes: list[dict]) -> str:
    """Render a collection node list as hierarchically indented tree text."""
    parent = {n["key"]: n["parent"] for n in nodes}
    name = {n["key"]: n["name"] for n in nodes}
    roots = [n["key"] for n in nodes if not parent.get(n["key"])]

    def depth(k: str) -> int:
        d, c = 0, k
        while c and c in parent:
            c = parent.get(c)
            d += 1
        return d

    lines = []
    seen = set()

    def walk(key: str, prefix: str, is_last: bool):
        if key in seen or not name.get(key):
            return
        seen.add(key)
        if depth(key) > 0:
            connector = "└─ " if is_last else "├─ "
            lines.append(f"  {prefix}{connector}{name[key]}  ({key})")
        else:
            lines.append(f"  {name[key]}  ({key})")
        child_keys = sorted([n["key"] for n in nodes if parent.get(n["key"]) == key],
                            key=lambda k: name[k].lower())
        child_prefix = prefix + ("   " if is_last else "│  ")
        for i, ck in enumerate(child_keys):
            walk(ck, child_prefix, i == len(child_keys) - 1)

    roots.sort(key=lambda k: name[k].lower())
    for i, rk in enumerate(roots):
        walk(rk, "", i == len(roots) - 1)
    return "\n".join(lines)


def cmd_data_tree(cfg, args) -> int:
    """List the collection tree (hierarchical indented display). Read-only."""
    backend = get_backend(args.backend or "zotero", cfg)
    nodes = backend.collection_tree()
    if not nodes:
        print("[no collections]")
        return 0
    print(render_tree(nodes))
    return 0


def cmd_data_collection(cfg, args) -> int:
    """Collection lifecycle: ``create <name>`` / ``rename <key> <name>`` / ``del <key>``."""
    backend = get_backend(args.backend or "zotero", cfg)
    _writable(backend)
    if args.coll_action == "create":
        key = backend.create_collection(args.name, parent=split_source(args.parent)[1] if args.parent else "")
        print(f"Created [{backend.name}] key={key} {args.name}")
        return 0
    key = split_source(args.key)[1]
    if args.coll_action == "rename":
        backend.rename_collection(key, args.name)
        print(f"Renamed [{backend.name}] {key} -> {args.name}")
    else:
        backend.delete_collection(key)
        print(f"Deleted [{backend.name}] {key}")
    return 0


def cmd_data_members(cfg, args) -> int:
    """List items in a collection (recursing into all subcollections by default). Read-only."""
    backend = get_backend(args.backend or "zotero", cfg)
    recursive = not getattr(args, "no_recursive", False)
    items = backend.collection_items(args.coll_key, recursive=recursive)
    # A limit of 0 or a negative one means "no cap" (``items[:-1]`` used to slice the tail off).
    shown = items[: args.limit] if (args.limit or 0) > 0 else items

    if args.format == "json":
        for it in shown:
            print(present(it, "json"))
        return 0

    path_map = _collection_path_map(backend)
    sel = path_map.get(args.coll_key, args.coll_key)
    note = (f"(of {len(items)} items, showing first {len(shown)})"
            if len(items) > len(shown) else "")
    print(f"[{sel}] matched {len(items)} items {note}")
    for it in shown:
        colls = it.extra.get("collections", []) or []
        subs = ", ".join(path_map.get(c, c) for c in colls
                         if path_map.get(c, c) and path_map.get(c, c) != sel) or "-"
        try:
            cite = render_intext([it])[0]
        except Exception:
            cite = ""
        names = [i.get("family", "") for i in it.creators if i.get("family")]
        authors = (", ".join(names[:3]) + (" et al." if len(names) > 3 else "")) or "Anon"
        print(f"  {it.key}  {authors}  {it.year or '-'}  {flatten(it.title)} | {subs}  {cite}")
    return 0
