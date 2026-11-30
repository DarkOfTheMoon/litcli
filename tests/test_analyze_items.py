"""``analyze items``: rank a subtree by evidence, with pinned seeds and an enrichment budget.

Seeds are the user's own anchors: they print first regardless of score. Everything else is
ordered by weighted evidence, and an item nothing could be fetched for says so instead of
pretending to a zero.
"""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from litcli.analysis.store import Store
from litcli.commands.analyze import citations, items, tree

ITEMS = [{"key": f"K{i}", "data": {"key": f"K{i}", "itemType": "journalArticle", "title": f"T{i}",
                                   "date": "2000", "DOI": f"10.1/{i}", "collections": ["C1"], "tags": []}}
         for i in range(3)]
ITEMS.append({"key": "K3", "data": {"key": "K3", "itemType": "journalArticle", "title": "T3",
                                    "date": "1999", "collections": ["C1"], "tags": []}})
COLLS = [{"key": "C1", "data": {"key": "C1", "name": "LBM", "parentCollection": False}}]


def store(rows=None):
    d = tempfile.TemporaryDirectory()
    b = mock.Mock()
    b.library_version.return_value = "1"
    b.iter_items_raw.return_value = rows if rows is not None else ITEMS
    b.iter_collections_raw.return_value = COLLS
    s = Store(Path(d.name) / "a.sqlite")
    s.ensure(b)
    return s, d


def args(**kw):
    base = dict(collection="LBM", seed=[], effort="low", limit=10, format="table",
                out=None, include_trashed=False)
    base.update(kw)
    return mock.Mock(**base)


def printed(pr) -> str:
    return "\n".join(str(c.args[0]) if c.args else "" for c in pr.call_args_list)


class ItemsCmd(unittest.TestCase):
    def test_seed_pinned_first_and_nodoi_marked(self):
        s, _d = store()
        with mock.patch("litcli.analysis.external.fetch_work", return_value=None), \
             mock.patch("builtins.print") as pr:
            self.assertEqual(items.run(s, mock.Mock(), args(seed=["K0"])), 0)
        text = printed(pr)
        self.assertLess(text.index("K0"), text.index("K1"))
        self.assertIn("seed", text)
        self.assertIn("nodoi", text)              # K3 has no DOI

    def test_seed_by_doi_is_pinned(self):
        s, _d = store()
        with mock.patch("litcli.analysis.external.fetch_work", return_value=None), \
             mock.patch("builtins.print") as pr:
            items.run(s, mock.Mock(), args(seed=["10.1/2"]))
        self.assertIn("seed", printed(pr))
        self.assertLess(printed(pr).index("K2"), printed(pr).index("K0"))

    def test_only_the_first_five_seeds_feed_the_cocitation_axis(self):
        # §7: a long seed list must not keep inflating ``c`` — only the first five participate.
        rows = [{"key": f"S{i}", "data": {"key": f"S{i}", "itemType": "journalArticle", "title": f"S{i}",
                                         "date": "2000", "DOI": f"10.1/s{i}", "collections": ["C1"],
                                         "tags": []}} for i in range(6)]
        rows += [{"key": "P5", "data": {"key": "P5", "itemType": "journalArticle", "title": "P5",
                                        "date": "2000", "DOI": "10.1/p5", "collections": ["C1"], "tags": []}},
                 {"key": "P6", "data": {"key": "P6", "itemType": "journalArticle", "title": "P6",
                                        "date": "2000", "DOI": "10.1/p6", "collections": ["C1"], "tags": []}}]
        s, _d = store(rows=rows)

        def fake(doi, budget):
            refs = {"10.1/p5": ["W0"], "10.1/p6": ["W5"]}.get(doi)
            if refs is None and doi.startswith("10.1/s"):
                refs = ["W" + doi.rsplit("s", 1)[-1]]
            return {"refs": refs or [], "cited_by": 1, "series": {}, "trend": "flat", "citing": []}

        with mock.patch("litcli.analysis.external.fetch_work", side_effect=fake), \
             mock.patch("builtins.print") as pr:
            items.run(s, mock.Mock(), args(seed=[f"S{i}" for i in range(6)], format="json"))
        rows_out = {json.loads(ln)["key"]: json.loads(ln)
                    for ln in printed(pr).splitlines() if ln.startswith("{")}
        self.assertGreater(rows_out["P5"]["axes"]["c"], 0)   # overlaps seed 1 (in the first five)
        self.assertEqual(rows_out["P6"]["axes"]["c"], 0)     # overlaps seed 6 only

    def test_unknown_collection_exits_two(self):
        s, _d = store()
        with mock.patch("builtins.print") as pr:
            self.assertEqual(items.run(s, mock.Mock(), args(collection="NOPE")), 2)
        self.assertIn("NOPE", printed(pr))

    def test_ambiguous_collection_exits_two_with_candidates(self):
        s, _d = store()
        s.collections = lambda: [{"key": "A", "name": "LBM", "parent": ""},
                                 {"key": "B", "name": "LBM", "parent": ""}]
        s.items = lambda **kw: []
        with mock.patch("builtins.print") as pr:
            self.assertEqual(items.run(s, mock.Mock(), args()), 2)
        self.assertIn("A", printed(pr))

    def test_empty_subtree_exits_one(self):
        s, _d = store(rows=[])
        with mock.patch("builtins.print") as pr:
            self.assertEqual(items.run(s, mock.Mock(), args()), 1)
        self.assertIn("matched 0", printed(pr))

    def test_effort_cap_stops_the_enrichment_and_reports_budget(self):
        s, _d = store()
        calls = []

        def fake(doi, budget):
            calls.append(doi)
            return {"cited_by": 1, "series": {}, "citing": [], "trend": "flat", "refs": []}

        with mock.patch("litcli.analysis.external.fetch_work", side_effect=fake), \
             mock.patch("builtins.print") as pr:
            self.assertEqual(items.run(s, mock.Mock(), args(effort="low")), 0)
        self.assertEqual(len(calls), 3)              # low cap is 300, only 3 have a DOI
        self.assertIn("enriched=3 needed=3", printed(pr))  # all three DOI rows were enriched

    def test_json_rows_carry_the_survey_contract(self):
        s, _d = store()
        with mock.patch("litcli.analysis.external.fetch_work", return_value=None), \
             mock.patch("builtins.print") as pr:
            items.run(s, mock.Mock(), args(format="json", seed=["K0"]))
        lines = [ln for c in pr.call_args_list for ln in str(c.args[0]).splitlines()]
        rows = [json.loads(ln) for ln in lines if ln.startswith("{")]
        self.assertEqual(rows[0]["seed_ref"], "10.1/0")
        self.assertIn("verdict", rows[0])

    def test_json_reason_carries_the_citation_count_and_age(self):
        # ``judge`` reads them from the parts; without them every reason says citations=0.
        s, _d = store()

        def fake(doi, budget):
            return {"cited_by": 88, "series": {}, "citing": [], "trend": "flat", "refs": []}

        with mock.patch("litcli.analysis.external.fetch_work", side_effect=fake), \
             mock.patch("builtins.print") as pr:
            items.run(s, mock.Mock(), args(format="json"))
        lines = [ln for c in pr.call_args_list for ln in str(c.args[0]).splitlines()]
        row = next(json.loads(ln) for ln in lines if ln.startswith("{") and "K0" in ln)
        self.assertIn("citations=88", row["reason"])
        self.assertIn(f"age={2026 - 2000}", row["reason"])

    def test_bad_year_row_is_not_core_and_sorts_last(self):
        rows = [*ITEMS, {"key": "KJ", "data": {"key": "KJ", "itemType": "journalArticle",
                                               "title": "Junk", "date": "Junk", "DOI": "10.1/j",
                                               "collections": ["C1"]}}]
        s, _d = store(rows=rows)

        def fake(doi, budget):
            return {"cited_by": 50, "series": {}, "citing": [], "trend": "flat", "refs": []}

        with mock.patch("litcli.analysis.external.fetch_work", side_effect=fake), \
             mock.patch("builtins.print") as pr:
            items.run(s, mock.Mock(), args(effort="max", format="json"))
        lines = [ln for c in pr.call_args_list for ln in str(c.args[0]).splitlines()]
        rows_out = [json.loads(ln) for ln in lines if ln.startswith("{")]
        junk = next(r for r in rows_out if r["key"] == "KJ")
        self.assertIsNone(junk["axes"]["a"])          # unparseable year -> unmeasured
        self.assertEqual(junk["axes"]["b"], 0.5)      # missing year -> midpoint
        self.assertNotEqual(junk["verdict"], "core")
        measured = [i for i, r in enumerate(rows_out) if r["axes"]["a"] is not None]
        self.assertGreater(rows_out.index(junk), max(measured))  # after every row with a measured classicness

    def test_citations_on_empty_subtree_exits_one(self):
        s, _d = store(rows=[])
        with mock.patch("builtins.print") as pr:
            self.assertEqual(citations.run(s, mock.Mock(), args()), 1)
        self.assertIn("matched 0", printed(pr))


class ReadOnly(unittest.TestCase):
    @staticmethod
    def _spec_backend(rows=ITEMS):
        spec = ["iter_items_raw", "iter_collections_raw", "library_version", "ensure_running"]
        b = mock.Mock(spec=spec)
        b.library_version.return_value = "1"
        b.iter_items_raw.return_value = rows
        b.iter_collections_raw.return_value = COLLS
        return b

    def test_tree_calls_no_write_method(self):
        d = tempfile.TemporaryDirectory()
        b = self._spec_backend()
        s = Store(Path(d.name) / "a.sqlite")
        s.ensure(b)
        with mock.patch("builtins.print"):
            tree.run(s, args())
        for name in ("add", "patch", "delete", "attach"):
            self.assertFalse(hasattr(b, name), name)

    def test_the_analysis_path_calls_no_write_method(self):
        d = tempfile.TemporaryDirectory()
        spec = ["iter_items_raw", "iter_collections_raw", "library_version", "ensure_running"]
        b = mock.Mock(spec=spec)
        b.library_version.return_value = "1"
        b.iter_items_raw.return_value = ITEMS
        b.iter_collections_raw.return_value = COLLS
        s = Store(Path(d.name) / "a.sqlite")
        s.ensure(b)
        with mock.patch("litcli.analysis.external.fetch_work", return_value=None), \
             mock.patch("builtins.print"):
            items.run(s, b, args())
        for name in ("add", "patch", "delete", "attach"):
            self.assertFalse(hasattr(b, name), name)


if __name__ == "__main__":
    unittest.main()
