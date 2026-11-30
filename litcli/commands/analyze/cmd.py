"""Shared plumbing of the ``analyze`` family: one snapshot, one backend, nothing written.

Every analyzer starts with :func:`shared`. It is the only place that knows where the snapshot
lives and that the local store must be up; the command bodies then work on a plain ``Store``.
"""
from __future__ import annotations

from pathlib import Path

from ... import paths
from ...analysis.store import Store
from ...config import get_backend


def store_path(name: str = "analysis.sqlite"):
    """Where this user's analysis snapshot lives."""
    return paths._data_dir() / name


def shared(cfg, args) -> tuple[Store, object]:
    """The built snapshot and the local backend behind it."""
    backend = get_backend("zotero", cfg)
    backend.ensure_running()
    store = Store(store_path())
    store.ensure(backend, rebuild=bool(getattr(args, "rebuild", False)))
    return store, backend


def items_of(store: Store, args) -> list[dict]:
    """The snapshot rows this run counts, honouring ``--include-trashed``."""
    return store.items(include_trashed=bool(getattr(args, "include_trashed", False)))


def emit(args, text: str) -> None:
    """Print the report, or write it to ``--out`` and leave stdout alone."""
    out = getattr(args, "out", None)
    if isinstance(out, (str, Path)) and out:
        with open(out, "w", encoding="utf-8") as fh:
            fh.write(text + "\n")
        return
    print(text)
