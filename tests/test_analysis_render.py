"""Rendering: the evidence table, the JSON row and the coverage/budget tail.

The tail is what keeps the output honest ("this is 40% of what was scanned"), and the dash is
what keeps an unmeasured axis from reading as a zero.
"""
import json
import unittest

from litcli.analysis import render


class Tail(unittest.TestCase):
    def test_tail_reports_coverage_and_budget(self):
        line = render.tail(10, 4, {"openalex": 3}, 2, enriched=1)
        self.assertIn("coverage=40%", line)
        self.assertIn("openalex=3", line)
        self.assertIn("enriched=1 needed=4", line)   # only DOI rows can be looked up

    def test_zero_scan_is_zero_percent_not_a_crash(self):
        self.assertIn("coverage=0%", render.tail(0, 0, {}, 0))

    def test_sources_are_sorted(self):
        line = render.tail(1, 1, {"openalex": 1, "semantic_scholar": 2}, 3)
        self.assertLess(line.index("openalex"), line.index("semantic_scholar"))

    def test_enriched_is_omitted_when_not_given(self):
        self.assertNotIn("enriched", render.tail(1, 1, {}, 0))


class Rows(unittest.TestCase):
    def test_row_omits_dash_for_missing_axes_in_json(self):
        row = render.item_row({"key": "K", "doi": "", "title": "T"},
                              {"a": None, "b": 0.5, "c": None, "d": 0.2}, "weak", "a=0")
        self.assertEqual(row["doi"], "")
        self.assertEqual(row["seed_ref"], "K")
        self.assertIsNone(row["axes"]["a"])

    def test_row_prefers_the_doi_as_seed_ref(self):
        row = render.item_row({"key": "K", "doi": "10.1/x"}, {"a": 0.5}, "edge", "r")
        self.assertEqual(row["seed_ref"], "10.1/x")

    def test_row_is_json_serialisable(self):
        row = render.item_row({"key": "K"}, {"a": None}, "weak", "r")
        json.dumps(row)


class Table(unittest.TestCase):
    def test_table_shows_dash_for_none(self):
        text = render.table([{"score": 0.0, "verdict": "weak", "key": "K", "cited": None,
                              "age": None, "type": "article", "co": None, "title": "T",
                              "flags": "nodoi"}])
        self.assertIn(" - ", text)
        self.assertIn("nodoi", text)

    def test_table_truncates_the_title(self):
        text = render.table([{"score": 1.0, "verdict": "core", "key": "K", "title": "x" * 100}])
        self.assertIn("x" * 70, text)
        self.assertNotIn("x" * 71, text)


if __name__ == "__main__":
    unittest.main()
