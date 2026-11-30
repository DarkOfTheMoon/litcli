"""The local snapshot the analysis reads instead of the live library.

Keyed by Zotero's ``Last-Modified-Version``: a changed library always rebuilds, an unchanged one
is reused, and the rebuild happens in a temp file plus ``os.replace`` so a killed process leaves
either the old snapshot or the new one, never half of each. External citation payloads live in
their own table with a TTL, so a slow-changing echo survives between runs but never goes stale
for long.
"""
from __future__ import annotations

import json
import os
import re
import sqlite3
import tempfile
import time
from pathlib import Path

#: Days an external payload stays usable.
EXTERNAL_TTL_DAYS = 30

#: Days a whole snapshot stays usable at an unchanged version: the safety net for a library whose
#: ``Last-Modified-Version`` stopped moving.
SNAPSHOT_TTL_DAYS = 30

_YEAR = re.compile(r"\d{4}")

#: Seconds a swap or unlink keeps waiting out a Windows "file is in use", and the pause between tries.
RETRY_SECONDS = 5.0
RETRY_PAUSE = 0.05

_SCHEMA = (
    "CREATE TABLE items (key TEXT PRIMARY KEY, type TEXT, title TEXT, doi TEXT, year TEXT,"
    " date_added TEXT, deleted INTEGER, collections_json TEXT, tags_json TEXT,"
    " creators_json TEXT, venue TEXT)",
    "CREATE TABLE collections (key TEXT PRIMARY KEY, name TEXT, parent TEXT)",
    "CREATE TABLE meta (k TEXT PRIMARY KEY, v TEXT)",
    "CREATE TABLE external (doi TEXT PRIMARY KEY, cited_by INTEGER, refs_json TEXT,"
    " series_json TEXT, citing_json TEXT, trend TEXT, fetched_at REAL)",
)


def _now() -> float:
    """Wall clock in epoch seconds; patched in tests to age the external rows."""
    return time.time()


def _retry(op):
    """Run ``op``, waiting out a brief "file is in use" refusal.

    Windows will not replace or unlink a file another process has open (SQLite opens without
    delete-sharing), so a second ``analyze`` running at the same time fails the first one
    outright unless the operation waits.
    """
    deadline = time.monotonic() + RETRY_SECONDS
    while True:
        try:
            return op()
        except PermissionError:
            if time.monotonic() >= deadline:
                raise
            time.sleep(RETRY_PAUSE)


def _flat(raw: dict) -> tuple:
    """One raw Zotero item dict as the flat row the analysis reads."""
    data = raw.get("data") or {}
    date = str(data.get("date") or "")
    match = _YEAR.search(date)
    return (
        data.get("key") or raw.get("key") or "",
        data.get("itemType") or "",
        data.get("title") or "",
        data.get("DOI") or "",
        match.group(0) if match else date.strip(),  # a junk date stays readable, so axes can tell it apart
        data.get("dateAdded") or "",
        1 if data.get("deleted") else 0,
        json.dumps(data.get("collections") or [], ensure_ascii=False),
        json.dumps([{"tag": t.get("tag", ""), "type": t.get("type") or 0}
                    for t in (data.get("tags") or [])], ensure_ascii=False),
        json.dumps(data.get("creators") or [], ensure_ascii=False),
        data.get("publicationTitle") or data.get("bookTitle") or "",
    )


class Store:
    """A snapshot database at ``path``."""

    def __init__(self, path: Path):
        self.path = Path(path)

    # --- connections ---

    def _conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path)
        try:
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA journal_mode=WAL")
        except sqlite3.DatabaseError:
            # A corrupt file fails on the pragma; leaving the handle open would stop the rebuild
            # from unlinking it under Windows.
            conn.close()
            raise
        return conn

    # --- build ---

    def _build(self, backend) -> None:
        # A per-build temp name: two concurrent commands would otherwise fight over one path.
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, name = tempfile.mkstemp(prefix=f"{self.path.name}.", suffix=".tmp", dir=self.path.parent)
        os.close(fd)
        tmp = Path(name)
        conn = sqlite3.connect(tmp)
        try:
            for statement in _SCHEMA:
                conn.execute(statement)
            conn.executemany(
                "INSERT OR REPLACE INTO items VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                [_flat(raw) for raw in backend.iter_items_raw(include_trashed=True)])
            conn.executemany(
                "INSERT OR REPLACE INTO collections VALUES (?,?,?)",
                [(c.get("key") or (c.get("data") or {}).get("key") or "",
                  (c.get("data") or {}).get("name") or "",
                  (c.get("data") or {}).get("parentCollection") or "")
                 for c in backend.iter_collections_raw()])
            conn.executemany("INSERT OR REPLACE INTO meta VALUES (?,?)", [
                ("version", backend.library_version()),
                ("built", str(int(_now()))),
            ])
            # Echoes outlive the item rows: a library edit must not resend what was already paid.
            kept = self._old_external()
            if kept:
                conn.executemany("INSERT OR REPLACE INTO external VALUES (?,?,?,?,?,?,?)", kept)
            conn.commit()
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        finally:
            conn.close()
        _retry(lambda: os.replace(tmp, self.path))
        for leftover in (Path(f"{tmp}-wal"), Path(f"{tmp}-shm")):
            leftover.unlink(missing_ok=True)

    def _old_external(self) -> list[tuple]:
        """The external rows of the snapshot being replaced, for the new build to inherit."""
        if not self.path.exists():
            return []
        try:
            conn = self._conn()
            try:
                return [tuple(row) for row in conn.execute("SELECT * FROM external")]
            finally:
                conn.close()
        except sqlite3.DatabaseError:
            return []

    def _drop_files(self) -> None:
        for leftover in (self.path, Path(f"{self.path}-wal"), Path(f"{self.path}-shm")):
            _retry(lambda leftover=leftover: leftover.unlink(missing_ok=True))

    def ensure(self, backend, *, rebuild: bool = False) -> str:
        """Bring the snapshot to the library's current version and return that version."""
        version = backend.library_version()
        if not rebuild:
            try:
                if self._stored_version() == version and not self._past_ttl():
                    return version
            except sqlite3.DatabaseError:
                # A corrupt file is deleted first, so ``_build`` starts from nothing.
                self._drop_files()
        self._build(backend)
        return version

    def _stored_version(self) -> str | None:
        if not self.path.exists():
            return None
        conn = self._conn()
        try:
            row = conn.execute("SELECT v FROM meta WHERE k='version'").fetchone()
            return row["v"] if row else None
        finally:
            conn.close()

    def _past_ttl(self) -> bool:
        """Whether the snapshot was built longer than ``SNAPSHOT_TTL_DAYS`` ago."""
        if not self.path.exists():
            return True
        conn = self._conn()
        try:
            row = conn.execute("SELECT v FROM meta WHERE k='built'").fetchone()
        finally:
            conn.close()
        try:
            built = int(row["v"]) if row else 0
        except (TypeError, ValueError):
            return True
        return _now() - built > SNAPSHOT_TTL_DAYS * 86400

    # --- reads ---

    def items(self, *, include_trashed: bool = False) -> list[dict]:
        conn = self._conn()
        try:
            where = "" if include_trashed else " WHERE deleted=0"
            rows = conn.execute(
                "SELECT key, type, title, doi, year, date_added, collections_json, tags_json,"
                f" creators_json FROM items{where} ORDER BY key").fetchall()
        finally:
            conn.close()
        return [{
            "key": r["key"], "type": r["type"], "title": r["title"], "doi": r["doi"],
            "year": r["year"], "date_added": r["date_added"],
            "collections": json.loads(r["collections_json"] or "[]"),
            "tags": json.loads(r["tags_json"] or "[]"),
            "creators": json.loads(r["creators_json"] or "[]"),
        } for r in rows]

    def collections(self) -> list[dict]:
        conn = self._conn()
        try:
            rows = conn.execute("SELECT key, name, parent FROM collections ORDER BY key").fetchall()
        finally:
            conn.close()
        return [{"key": r["key"], "name": r["name"], "parent": r["parent"]} for r in rows]

    def meta(self) -> dict:
        conn = self._conn()
        try:
            return {r["k"]: r["v"] for r in conn.execute("SELECT k, v FROM meta")}
        finally:
            conn.close()

    def stats(self) -> dict:
        conn = self._conn()
        try:
            out = {table: conn.execute(f"SELECT COUNT(*) AS n FROM {table}").fetchone()["n"]
                   for table in ("items", "collections", "external")}
            meta = {r["k"]: r["v"] for r in conn.execute("SELECT k, v FROM meta")}
        finally:
            conn.close()
        return {**out, "built": meta.get("built", "-"), "version": meta.get("version", "-")}

    # --- external payloads ---

    def get_external(self, doi: str, *, ttl_days: int = EXTERNAL_TTL_DAYS) -> dict | None:
        """A cached payload, or ``None`` once it is older than ``ttl_days``."""
        if not doi:
            return None
        conn = self._conn()
        try:
            row = conn.execute("SELECT * FROM external WHERE doi=?", (doi,)).fetchone()
        finally:
            conn.close()
        if row is None or _now() - (row["fetched_at"] or 0) > ttl_days * 86400:
            return None
        return {
            "cited_by": row["cited_by"],
            "refs": json.loads(row["refs_json"] or "[]"),
            "series": json.loads(row["series_json"] or "{}"),
            "citing": json.loads(row["citing_json"] or "[]"),
            "trend": row["trend"],
        }

    def put_external(self, doi: str, payload: dict) -> None:
        conn = self._conn()
        try:
            conn.execute("INSERT OR REPLACE INTO external VALUES (?,?,?,?,?,?,?)", (
                doi, payload.get("cited_by"),
                json.dumps(payload.get("refs") or [], ensure_ascii=False),
                json.dumps(payload.get("series") or {}, ensure_ascii=False),
                json.dumps(payload.get("citing") or [], ensure_ascii=False),
                payload.get("trend") or "", _now()))
            conn.commit()
        finally:
            conn.close()

    def drop(self) -> None:
        self._drop_files()
