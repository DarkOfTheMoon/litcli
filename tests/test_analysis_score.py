"""The analysis axes and verdict bands, as pure functions.

Axes are floats in 0..1, or ``None`` when the input cannot support an axis at all (no year, no
DOI, not enriched), so a table can say "not measured" instead of printing a false zero. The
verdict band is the spec's floor rule: measured evidence or an academic type lifts a row off
``weak``, and only an enriched row can be ``core``.
"""
import unittest

from litcli.analysis import score
from litcli.analysis.profile import AnalysisProfile

P = AnalysisProfile(weights={"a": 4.0, "b": 0.5, "c": 3.0, "d": 1.0},
                    type_weight={"review": 2.0}, year_min=1990, year_max=2010)


class Axes(unittest.TestCase):
    def test_classicness_is_citations_per_year_capped(self):
        self.assertAlmostEqual(score.axes({"year": "2020", "cited_by_count": 600}, P, [], {})["a"], 1.0)
        self.assertAlmostEqual(score.axes({"year": "2020", "cited_by_count": 60}, P, [], {})["a"], 0.5)

    def test_missing_year_scores_zero_a(self):
        self.assertEqual(score.axes({"year": "", "cited_by_count": 9}, P, [], {})["a"], 0.0)

    def test_bad_year_is_unmeasured_a(self):
        self.assertIsNone(score.axes({"year": "Junk", "cited_by_count": 9}, P, [], {})["a"])

    def test_unenriched_row_is_unmeasured_a(self):
        self.assertIsNone(score.axes({"year": "2000"}, P, [], {})["a"])

    def test_b_is_position_in_subtree_years(self):
        self.assertAlmostEqual(score.axes({"year": "2000"}, P, [], {})["b"], 0.5)
        self.assertEqual(score.axes({"year": "1990"}, P, [], {})["b"], 0.0)
        self.assertEqual(score.axes({"year": "2010"}, P, [], {})["b"], 1.0)

    def test_c_is_share_of_own_refs_shared_with_seeds(self):
        refs = {"10.1/x": {"r1", "r2", "r3", "r4"}}
        parts = score.axes({"doi": "10.1/x"}, P, [{"r1", "r2"}], refs)
        self.assertAlmostEqual(parts["c"], 0.5)

    def test_c_is_unmeasured_without_doi_or_refs(self):
        self.assertIsNone(score.axes({}, P, [{"r1"}], {})["c"])
        self.assertIsNone(score.axes({"doi": "10.1/y"}, P, [{"r1"}], {})["c"])

    def test_d_uses_type_weight_and_floors_academic(self):
        self.assertEqual(score.axes({"type": "review"}, P, [], {})["d"], 2.0)
        self.assertEqual(score.axes({"type": "thesis"}, P, [], {})["d"], 1.0)
        # Zotero has no ``review``/``monograph`` itemType, so the real scholarly types must floor too.
        for kind in ("journalArticle", "book", "bookSection", "conferencePaper", "dissertation"):
            self.assertEqual(score.axes({"type": kind}, P, [], {})["d"], 1.0, kind)
        self.assertEqual(score.axes({"type": "computerProgram"}, P, [], {})["d"], 0.2)


class Verdicts(unittest.TestCase):
    def test_floor_overrules_missing_percentile(self):
        v, why = score.judge({"a": 0.6, "c": 0.0, "d": 0.2}, "article", True)
        self.assertEqual(v, "core")
        self.assertIn("a=0.60", why)

    def test_co_citation_also_reaches_core(self):
        self.assertEqual(score.judge({"a": 0.0, "c": 0.4, "d": 0.2}, "article", True)[0], "core")

    def test_zero_evidence_non_academic_is_weak(self):
        self.assertEqual(score.judge({"a": 0.0, "c": 0.0, "d": 0.2}, "webpage", False)[0], "weak")

    def test_unmeasured_axes_are_weak_for_non_academic(self):
        self.assertEqual(score.judge({"a": None, "c": None, "d": 0.2}, "webpage", False)[0], "weak")

    def test_unenriched_can_never_be_core(self):
        self.assertEqual(score.judge({"a": 0.9, "c": 0.5, "d": 0.2}, "article", False)[0], "edge")

    def test_academic_type_never_weak(self):
        self.assertEqual(score.judge({"a": 0.0, "c": 0.0, "d": 1.0}, "thesis", False)[0], "edge")

    def test_reason_prints_a_dash_for_unmeasured_axes(self):
        self.assertIn("a=-", score.judge({"a": None, "c": 0.0, "d": 0.2}, "article", True)[1])


class Total(unittest.TestCase):
    def test_unmeasured_axes_count_as_zero_and_weights_apply(self):
        self.assertAlmostEqual(score.total({"a": 1.0, "b": 0.0, "c": None, "d": 1.0}, P), 5.0)


if __name__ == "__main__":
    unittest.main()
