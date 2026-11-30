"""The snapshot store: version-keyed rebuild, atomic swap, external-cache TTL.

The snapshot is the reason a 5k-item library can be read five times in one sitting
the tests
pin the two properties that make it safe — a changed library always rebuilds, and a build that
dies never leaves a half database behind.
"""
import os
import sqlite3
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from litcli.analysis.store import Store


def fake_backend(version="1", items=None):
    b = mock.Mock()
    b.library_version.return_value = version
    b.iter_items_raw.return_value = items if items is not None else [
        {"key": "K1", "data": {"key": "K1", "itemType": "journalArticle", "title": "T",
                               "date": "2001", "DOI": "10.1/x", "collections": ["C1"], "tags": []}}]
    b.iter_collections_raw.return_value = [{"key": "C1", "data": {"key": "C1", "name": "N", "parentCollection": False}}]
    return b


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = Path(self.dir.name) / "analysis.sqlite"

    def tearDown(self):
        self.dir.cleanup()

    def test_builds_and_reads(self):
        s = Store(self.path)
        self.assertEqual(s.ensure(fake_backend()), "1")
        self.assertEqual([r["key"] for r in s.items()], ["K1"])
        self.assertEqual(s.collections()[0]["name"], "N")

    def test_rows_are_flattened_for_the_analysis(self):
        s = Store(self.path)
        s.ensure(fake_backend())
        row = s.items()[0]
        self.assertEqual(row["doi"], "10.1/x")
        self.assertEqual(row["type"], "journalArticle")

    def test_same_version_does_not_rebuild(self):
        s = Store(self.path)
        b = fake_backend()
        s.ensure(b)
        b.iter_items_raw.reset_mock()
        s.ensure(b)
        b.iter_items_raw.assert_not_called()

    def test_a_snapshot_past_its_ttl_is_reread_at_the_same_version(self):
        # ``built`` is the safety net for a library whose version stopped moving; docs promise a
        # re-read after 30 days, so the reuse branch has to look at it.
        s = Store(self.path)
        b = fake_backend()
        with mock.patch("litcli.analysis.store._now", return_value=1_700_000_000):
            s.ensure(b)
        b.iter_items_raw.reset_mock()
        with mock.patch("litcli.analysis.store._now", return_value=1_700_000_000 + 40 * 86400):
            self.assertEqual(s.ensure(b), "1")
        b.iter_items_raw.assert_called_once()

    def test_two_processes_building_at_once_do_not_collide(self):
        # Two ``analyze`` runs are cheap to start; a single fixed ``.tmp`` makes them fight over
        # the same file, and the loser surfaces as ``table items already exists``.
        s = Store(self.path)
        errors: list[BaseException] = []

        def work():
            try:
                s.ensure(fake_backend())
            except BaseException as exc:
                errors.append(exc)

        threads = [threading.Thread(target=work) for _ in range(6)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(errors, [])
        self.assertEqual(len(s.items()), 1)

    def test_version_change_rebuilds(self):
        s = Store(self.path)
        s.ensure(fake_backend("1"))
        s.ensure(fake_backend("2", items=[]))
        self.assertEqual(s.items(), [])

    def test_corrupt_file_rebuilds_once(self):
        self.path.write_bytes(b"not a database")
        s = Store(self.path)
        self.assertEqual(s.ensure(fake_backend()), "1")

    def test_a_corrupt_file_does_not_wedge_the_rebuild(self):
        # Windows will not unlink a file whose connection is still open, so a failed ``_conn``
        # has to close what it opened; Linux hides the leak by allowing the unlink.
        self.path.write_bytes(b"not a database")
        made = []
        real_connect = sqlite3.connect

        def spy(*args, **kwargs):
            conn = real_connect(*args, **kwargs)
            made.append(conn)
            return conn

        with mock.patch("litcli.analysis.store.sqlite3.connect", side_effect=spy), \
                self.assertRaises(sqlite3.DatabaseError):
            Store(self.path)._conn()
        with self.assertRaises(sqlite3.ProgrammingError):
            made[0].execute("SELECT 1")

    def test_a_briefly_open_snapshot_is_replaced_anyway(self):
        # Windows refuses ``os.replace`` while a reader holds the old file; the swap waits instead.
        s = Store(self.path)
        s.ensure(fake_backend("1"))
        real_replace, calls = os.replace, []

        def flaky(src, dst):
            calls.append(dst)
            if len(calls) == 1:
                raise PermissionError(13, "Access is denied")
            return real_replace(src, dst)

        with mock.patch("litcli.analysis.store.os.replace", side_effect=flaky):
            self.assertEqual(s.ensure(fake_backend("2", items=[])), "2")
        self.assertEqual(len(calls), 2)
        self.assertEqual(s.items(), [])

    def test_a_drop_survives_a_briefly_open_file(self):
        s = Store(self.path)
        s.ensure(fake_backend())
        real_unlink, refusals = os.unlink, []

        def flaky(path, *args, **kwargs):
            if str(path) == str(self.path) and not refusals:
                refusals.append(path)
                raise PermissionError(32, "in use")
            return real_unlink(path, *args, **kwargs)

        with mock.patch("litcli.analysis.store.os.unlink", side_effect=flaky):
            s.drop()
        self.assertFalse(self.path.exists())

    def test_rebuild_leaves_no_temp_file(self):
        s = Store(self.path)
        s.ensure(fake_backend())
        leftovers = [p.name for p in Path(self.dir.name).iterdir() if p.name.endswith(".tmp")]
        self.assertEqual(leftovers, [])

    def test_trashed_rows_are_stored_and_filtered(self):
        gone = {"key": "G", "data": {"key": "G", "deleted": 1, "date": "1999"}}
        s = Store(self.path)
        s.ensure(fake_backend(items=[{"key": "K1", "data": {"key": "K1"}}, gone]))
        self.assertEqual([r["key"] for r in s.items()], ["K1"])
        self.assertEqual([r["key"] for r in s.items(include_trashed=True)], ["G", "K1"])

    def test_bad_dates_are_kept_so_axes_can_tell_them_apart(self):
        # Keeping the raw text lets score return None (unmeasured) instead of a fake 0.
        s = Store(self.path)
        s.ensure(fake_backend(items=[{"key": "K", "data": {"key": "K", "date": "n.d."}}]))
        self.assertEqual(s.items()[0]["year"], "n.d.")

    def test_a_rebuild_keeps_the_external_cache(self):
        # Zotero's version moves constantly; wiping the 30-day echoes on every bump would resend
        # requests the user already paid for.
        s = Store(self.path)
        s.ensure(fake_backend("1"))
        s.put_external("10.1/x", {"cited_by": 3, "refs": [], "series": {}, "citing": [], "trend": "flat"})
        s.ensure(fake_backend("2"))
        self.assertEqual(s.get_external("10.1/x")["cited_by"], 3)

    def test_external_ttl(self):
        s = Store(self.path)
        s.ensure(fake_backend())
        s.put_external("10.1/x", {"cited_by": 3, "refs": ["W1"], "series": {"2020": 2},
                                  "citing": [], "trend": "flat"})
        self.assertEqual(s.get_external("10.1/x")["cited_by"], 3)
        with mock.patch("litcli.analysis.store._now", return_value=10 ** 10):
            self.assertIsNone(s.get_external("10.1/x"))

    def test_drop_removes_the_database(self):
        s = Store(self.path)
        s.ensure(fake_backend())
        s.drop()
        self.assertFalse(self.path.exists())
        self.assertTrue(os.path.isdir(self.dir.name))


if __name__ == "__main__":
    unittest.main()
