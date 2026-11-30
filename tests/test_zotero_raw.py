"""Raw paged reads on the local backend: the analysis layer's only entry points.

Unlike ``collection_items`` the raw readers keep Zotero's own item dicts (the analysis snapshot
needs ``date``/``DOI``/``tags`` untouched) and they must paginate, since the whole library no
longer fits one page.
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from litcli.backends.zotero_local import ZoteroLocalBackend
from tests import http_stub


def backend():
    b = ZoteroLocalBackend(api_key="k")
    http_stub.speed_up(b)
    return b


class RawReads(unittest.TestCase):
    def test_items_paginate_and_filter_trashed(self):
        page1 = [{"key": f"K{i}", "data": {"key": f"K{i}", "deleted": i % 2 == 0}}
                 for i in range(100)]
        page2 = [{"key": "LAST", "data": {"key": "LAST"}}]
        b = backend()
        rec = http_stub.stub(b, (200, page1), (200, page2))
        rows = b.iter_items_raw()
        self.assertEqual(len(rows), 51)          # 50 kept of 100, plus the page-2 item
        self.assertTrue(any("start=100" in u for u in rec.urls))
        # ``/items/top`` leaves child notes and annotations out; the spec's item scope.
        self.assertTrue(all(u.rstrip("/").endswith("/items/top") or "/items/top?" in u
                            for u in rec.urls if "/items" in u), rec.urls)
        self.assertTrue(all(not r["data"].get("deleted") for r in rows))

    def test_include_trashed_keeps_deleted(self):
        # The list endpoint hides the trash unless asked; without the parameter the client-side
        # filter never sees a deleted row and ``--include-trashed`` is a no-op.
        b = backend()
        rec = http_stub.stub(b, (200, [{"key": "D", "data": {"key": "D", "deleted": 1}}]))
        self.assertEqual(len(b.iter_items_raw(include_trashed=True)), 1)
        self.assertTrue(any("includeTrashed=1" in u for u in rec.urls), rec.urls)

    def test_plain_reads_do_not_ask_for_the_trash(self):
        b = backend()
        rec = http_stub.stub(b, (200, []))
        b.iter_items_raw()
        self.assertFalse(any("includeTrashed" in u for u in rec.urls), rec.urls)

    def test_library_version_reads_header(self):
        b = backend()
        http_stub.stub(b, (200, [], {"Last-Modified-Version": "77"}))
        self.assertEqual(b.library_version(), "77")


if __name__ == "__main__":
    unittest.main()
