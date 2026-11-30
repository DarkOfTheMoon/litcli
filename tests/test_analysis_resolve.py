"""Resolving the ``<collection>`` argument: key first, then a unique name, then a unique path.

A wrong silent pick is worse than a refusal, so every non-unique match raises ``Ambiguous`` and
the command lists the candidates.
"""
import unittest

from litcli.analysis.resolve import Ambiguous, resolve

NODES = [{"key": "R", "name": "燃烧", "parent": ""},
         {"key": "A", "name": "LBM", "parent": "R"},
         {"key": "B", "name": "LBM", "parent": "R"}]


class Resolve(unittest.TestCase):
    def test_key_wins(self):
        self.assertEqual(resolve(NODES, "A"), "A")

    def test_unique_name(self):
        self.assertEqual(resolve(NODES, "燃烧"), "R")

    def test_unique_path(self):
        self.assertEqual(resolve([{"key": "A", "name": "LBM", "parent": ""}], "LBM"), "A")

    def test_path_disambiguates_a_name_shared_across_parents(self):
        nodes = [{"key": "R", "name": "燃烧", "parent": ""},
                 {"key": "S", "name": "精神", "parent": ""},
                 {"key": "A", "name": "LBM", "parent": "R"},
                 {"key": "B", "name": "LBM", "parent": "S"}]
        self.assertEqual(resolve(nodes, "燃烧 / LBM"), "A")

    def test_path_without_spaces_matches(self):
        # The spec's own example is ``燃烧/固体火箭/烧蚀``; the spaced form is only the display.
        nodes = [{"key": "R", "name": "燃烧", "parent": ""},
                 {"key": "A", "name": "LBM", "parent": "R"}]
        self.assertEqual(resolve(nodes, "燃烧/LBM"), "A")

    def test_path_matching_two_siblings_is_ambiguous(self):
        # Two identically named siblings under one parent share a path; picking the first would
        # silently report the wrong subtree.
        with self.assertRaises(Ambiguous) as cm:
            resolve(NODES, "燃烧 / LBM")
        self.assertEqual(sorted(cm.exception.candidates), ["A", "B"])

    def test_duplicate_name_lists_candidates(self):
        with self.assertRaises(Ambiguous) as cm:
            resolve(NODES, "LBM")
        self.assertEqual(sorted(cm.exception.candidates), ["A", "B"])

    def test_missing_exits_with_candidates(self):
        with self.assertRaises(Ambiguous) as cm:
            resolve(NODES, "NOPE")
        self.assertEqual(cm.exception.candidates, [])


if __name__ == "__main__":
    unittest.main()
