"""``analyze dupes``, ``analyze citations`` and ``analyze cache``.

Dupes groups by normalized DOI first and normalized title plus first author second
citations
spends its budget only on rows with a DOI and always reports the DOI coverage
cache is the
snapshot's own maintenance surface (stats by default, drop, rebuild).
"""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from litcli.analysis.store import Store
from litcli.commands.analyze import cache, citations, dupes, tags, tree


def _row(key, title, doi=None, **extra):
    data = {"key": key, "itemType": "journalArticle", "title": title, "date": "2001",
            "collections": ["C1"], "tags": [], "creators": [{"family": "Li"}], **extra}
    if doi:
        data["DOI"] = doi
    return {"key": key, "data": data}


ITEMS = [_row("A", "Same", "10.1/x"), _row("B", "Same", "10.1/X"), _row("C", "NoDoi")]
COLLS = [{"key": "C1", "data": {"key": "C1", "name": "N", "parentCollection": False}}]


def store(rows=None):
    d = tempfile.TemporaryDirectory()
    b = mock.Mock()
    b.library_version.return_value = "1"
    b.iter_items_raw.return_value = rows if rows is not None else ITEMS
    b.iter_collections_raw.return_value = COLLS
    s = Store(Path(d.name) / "a.sqlite")
    s.ensure(b)
    return s, d


def printed(pr) -> str:
    return "\n".join(str(c.args[0]) if c.args else "" for c in pr.call_args_list)


class DupesCmd(unittest.TestCase):
    def test_same_doi_different_case_groups(self):
        s, _d = store()
        with mock.patch("builtins.print") as pr:
            self.assertEqual(dupes.run(s, mock.Mock(format="table", out=None)), 0)
        text = printed(pr)
        self.assertIn("A", text)
        self.assertIn("B", text)
        self.assertIn("groups=1", text)

    def test_same_title_and_author_group_without_a_doi(self):
        rows = [{"key": "T1", "data": {"key": "T1", "title": "Porous media", "creators": [{"family": "Wang"}]}},
                {"key": "T2", "data": {"key": "T2", "title": "porous  media", "creators": [{"family": "Wang"}]}}]
        s, _d = store(rows=rows)
        with mock.patch("builtins.print") as pr:
            self.assertEqual(dupes.run(s, mock.Mock(format="table", out=None)), 0)
        self.assertIn("groups=1", printed(pr))

    def test_same_title_different_author_does_not_group(self):
        # Zotero's raw creator dicts carry ``lastName``, and the author is what separates two
        # DOI-less works that merely share a title.
        rows = [{"key": "T1", "data": {"key": "T1", "title": "Porous media",
                                       "creators": [{"lastName": "Wang"}]}},
                {"key": "T2", "data": {"key": "T2", "title": "Porous media",
                                       "creators": [{"lastName": "Smith"}]}}]
        s, _d = store(rows=rows)
        with mock.patch("builtins.print") as pr:
            self.assertEqual(dupes.run(s, mock.Mock(format="table", out=None)), 1)
        self.assertIn("groups=0", printed(pr))

    def test_no_duplicates_exits_one(self):
        s, _d = store(rows=ITEMS[2:])
        with mock.patch("builtins.print") as pr:
            self.assertEqual(dupes.run(s, mock.Mock(format="table", out=None)), 1)
        self.assertIn("groups=0", printed(pr))


class CitationsCmd(unittest.TestCase):
    def run_it(self, s, **kw):
        args = mock.Mock(collection="N", effort="low", limit=10, format="table", out=None,
                         include_trashed=False, **kw)
        echo = {"cited_by": 7, "trend": "flat", "citing": ["x"], "series": {"2025": 1}, "refs": []}
        with mock.patch("litcli.analysis.external.fetch_work", return_value=echo) as fw, \
             mock.patch("builtins.print") as pr:
            code = citations.run(s, mock.Mock(), args)
        return code, fw, printed(pr)

    def test_reports_doi_coverage_and_skips_nodoi(self):
        s, _d = store()
        code, fw, text = self.run_it(s)
        self.assertEqual(code, 0)
        self.assertEqual(fw.call_count, 2)          # C has no DOI, not looked up
        self.assertIn("coverage=67%", text)
        self.assertIn("cited=7", text)

    def test_limit_truncates_display_but_not_enrichment(self):
        # ``--limit`` is display-only (docs); a narrow view must not leave the subtree cold.
        s, _d = store()
        args = mock.Mock(collection="N", effort="low", limit=1, format="table", out=None,
                         include_trashed=False)
        echo = {"cited_by": 7, "trend": "flat", "citing": [], "series": {}, "refs": []}
        with mock.patch("litcli.analysis.external.fetch_work", return_value=echo) as fw, \
             mock.patch("builtins.print") as pr:
            self.assertEqual(citations.run(s, mock.Mock(), args), 0)
        self.assertEqual(fw.call_count, 2)           # both DOI rows, though only one is shown
        self.assertEqual(printed(pr).count("cited=7"), 1)

    def test_unknown_collection_exits_two(self):
        s, _d = store()
        args = mock.Mock(collection="NOPE", effort="low", limit=10, format="table", out=None,
                         include_trashed=False)
        with mock.patch("builtins.print") as pr:
            self.assertEqual(citations.run(s, mock.Mock(), args), 2)
        self.assertIn("unknown", printed(pr).lower())

    def test_empty_subtree_exits_one(self):
        s, _d = store(rows=[])
        args = mock.Mock(collection="N", effort="low", limit=10, format="table", out=None,
                         include_trashed=False)
        with mock.patch("builtins.print") as pr:
            self.assertEqual(citations.run(s, mock.Mock(), args), 1)
        self.assertIn("matched 0", printed(pr))


class CacheCmd(unittest.TestCase):
    def test_stats_is_the_default_and_reports_counts(self):
        s, _d = store()
        with mock.patch("builtins.print") as pr:
            self.assertEqual(cache.run(s, mock.Mock(), mock.Mock(stats=False, drop=False, rebuild=False)), 0)
        self.assertIn("items=3", printed(pr))

    def test_drop_needs_no_running_library(self):
        # The snapshot is purely local; dropping it must work with Zotero shut down.
        s, _d = store()
        args = mock.Mock(stats=False, drop=True, rebuild=False, out=None, format="table")
        with mock.patch("litcli.commands.analyze.cache._backend", side_effect=AssertionError("no backend")), \
             mock.patch("litcli.commands.analyze.cmd.store_path", return_value=s.path), \
             mock.patch("builtins.print"):
            self.assertEqual(cache.cmd_entry(mock.Mock(), args), 0)
        self.assertFalse(s.path.exists())

    def test_drop_removes_file(self):
        s, _d = store()
        with mock.patch("builtins.print"):
            cache.run(s, mock.Mock(), mock.Mock(stats=False, drop=True, rebuild=False))
        self.assertFalse(s.path.exists())

    def test_rebuild_rebuilds_and_reports_version(self):
        s, _d = store()
        b = mock.Mock()
        b.library_version.return_value = "9"
        b.iter_items_raw.return_value = ITEMS
        b.iter_collections_raw.return_value = COLLS
        with mock.patch("builtins.print") as pr:
            self.assertEqual(cache.run(s, b, mock.Mock(stats=False, drop=False, rebuild=True)), 0)
        self.assertIn("version=9", printed(pr))


if __name__ == "__main__":
    unittest.main()


class OutFlag(unittest.TestCase):
    """Every analyzer's ``--out`` writes the report and leaves stdout alone (the docs promise it)."""

    def test_out_writes_the_report_for_every_command(self):
        s, d = store()
        out = Path(d.name) / "report.txt"
        a = mock.Mock(format="table", out=str(out), include_trashed=False, limit=0,
                      collection="N", seed=[], effort="low", all_tags=False,
                      stats=True, drop=False, rebuild=False)
        for name, call in (("tree", lambda: tree.run(s, a)),
                           ("dupes", lambda: dupes.run(s, a)),
                           ("tags", lambda: tags.run(s, a)),
                           ("citations", lambda: citations.run(s, mock.Mock(), a)),
                           ("cache", lambda: cache.run(s, mock.Mock(), a))):
            with self.subTest(name=name):
                out.unlink(missing_ok=True)
                with mock.patch("builtins.print") as pr, \
                     mock.patch("litcli.analysis.external.fetch_work", return_value=None):
                    call()
                self.assertEqual(printed(pr), "")
                self.assertTrue(out.read_text(), name)


class JsonFlag(unittest.TestCase):
    """``--format json`` is on every subcommand, so every report has to be machine-readable."""

    def test_every_command_emits_json_objects(self):
        s, _d = store()
        a = mock.Mock(format="json", out=None, include_trashed=False, limit=0,
                      collection="N", seed=[], effort="low", all_tags=False,
                      stats=True, drop=False, rebuild=False)
        echo = {"cited_by": 7, "trend": "flat", "citing": [], "series": {}, "refs": []}
        for name, call in (("tree", lambda: tree.run(s, a)),
                           ("dupes", lambda: dupes.run(s, a)),
                           ("tags", lambda: tags.run(s, a)),
                           ("citations", lambda: citations.run(s, mock.Mock(), a)),
                           ("cache", lambda: cache.run(s, mock.Mock(), a))):
            with self.subTest(name=name), \
                 mock.patch("builtins.print") as pr, \
                 mock.patch("litcli.analysis.external.fetch_work", return_value=echo):
                call()
                lines = printed(pr).splitlines()
                objects = [json.loads(ln) for ln in lines if ln.startswith("{")]
                self.assertTrue(objects, name)
                self.assertTrue(all(isinstance(o, dict) for o in objects), name)
                if name != "cache":   # cache is not a scan, so it has no tail line
                    self.assertTrue(any(ln.startswith("scanned=") for ln in lines), name)
