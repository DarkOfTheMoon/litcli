"""``analyze cache``: inspect, drop or rebuild the snapshot.

``--stats`` is the default so a bare ``analyze cache`` answers instead of guessing. ``--drop``
also removes the WAL sidecar files; ``--rebuild`` drops and rebuilds in one go and prints the
version it landed on.
"""
from __future__ import annotations

import json

from .cmd import emit, shared


def run(store, backend, args) -> int:
    if getattr(args, "drop", False):
        store.drop()
        emit(args, f"dropped {store.path}")
        return 0
    if getattr(args, "rebuild", False):
        store.drop()
        version = store.ensure(backend, rebuild=True)
        stats = store.stats()
        emit(args, f"rebuilt {store.path} version={version} items={stats['items']}")
        return 0
    stats = store.stats()
    if getattr(args, "format", "table") == "json":
        emit(args, json.dumps({"path": str(store.path), "items": stats["items"],
                               "collections": stats["collections"], "external": stats["external"],
                               "version": stats["version"], "built": stats["built"]},
                              ensure_ascii=False))
        return 0
    age = "never" if stats["built"] == "-" else f"{stats['built']} (epoch s)"
    emit(args, f"path={store.path}\n"
               f"items={stats['items']} collections={stats['collections']} external={stats['external']}\n"
               f"version={stats['version']} built={age}")
    return 0


def cmd_entry(cfg, args) -> int:
    if getattr(args, "drop", False) or getattr(args, "rebuild", False):
        # Drop/rebuild manage the file themselves; do not let ``shared`` rebuild first, and a
        # drop needs no library at all (the snapshot is purely local).
        from ...analysis.store import Store
        from .cmd import store_path
        backend = None if getattr(args, "drop", False) else _backend(cfg, args)
        return run(Store(store_path()), backend, args)
    store, backend = shared(cfg, args)
    return run(store, backend, args)


def _backend(cfg, args):
    from ...config import get_backend

    backend = get_backend("zotero", cfg)
    backend.ensure_running()
    return backend


#: The CLI handler name the dispatcher imports.
cmd = cmd_entry
