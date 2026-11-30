"""``analyze tree`` and ``analyze tags``: the two structure reports.

The tree summarises each node from the snapshot (counts include the subtree) and ends on the
cross-root and orphan figures a cleanup decision needs
the tag list keeps workflow tags apart
from topical ones and never buries an automatic tag in the main table.
"""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from litcli.analysis.store import Store
from litcli.commands.analyze import tags, tree

ITEMS = [
    {"key": "K1", "data": {"key": "K1", "itemType": "journalArticle", "title": "A", "date": "2001",
                           "collections": ["C1"], "tags": [{"tag": "#nosource", "type": 0}, {"tag": "LBM", "type": 1}],
                           "dateAdded": "2020-01-01"}},
    {"key": "K2", "data": {"key": "K2", "itemType": "journalArticle", "title": "B", "date": "2002",
                           "collections": ["C1", "C2"], "tags": [], "dateAdded": "2021-01-01"}},
    {"key": "K3", "data": {"key": "K3", "itemType": "journalArticle", "title": "C", "date": "2003",
                           "collections": [], "tags": [], "dateAdded": "2022-01-01"}},
]
COLLS = [{"key": "C1", "data": {"key": "C1", "name": "燃烧", "parentCollection": False}},
         {"key": "C2", "data": {"key": "C2", "name": "精神", "parentCollection": False}}]


def store(rows=None, colls=None):
    d = tempfile.TemporaryDirectory()
    b = mock.Mock()
    b.library_version.return_value = "1"
    b.iter_items_raw.return_value = ITEMS if rows is None else rows
    b.iter_collections_raw.return_value = COLLS if colls is None else colls
    s = Store(Path(d.name) / "a.sqlite")
    s.ensure(b)
    return s, d


#: One item cross-filed under two children of the same root.
SIBLING_ITEMS = [{"key": "K1", "data": {"key": "K1", "itemType": "journalArticle", "title": "A",
                                        "date": "2001", "collections": ["C1", "C2"], "tags": [],
                                        "dateAdded": "2020-01-01"}}]
SIBLING_COLLS = [{"key": "R", "data": {"key": "R", "name": "R", "parentCollection": False}},
                 {"key": "C1", "data": {"key": "C1", "name": "A", "parentCollection": "R"}},
                 {"key": "C2", "data": {"key": "C2", "name": "B", "parentCollection": "R"}}]


def printed(pr) -> str:
    return "\n".join(str(c.args[0]) if c.args else "" for c in pr.call_args_list)


class TreeCmd(unittest.TestCase):
    def test_tree_reports_cross_root_multi_and_orphans(self):
        s, _d = store()
        with mock.patch("builtins.print") as pr:
            self.assertEqual(tree.run(s, mock.Mock()), 0)
        text = printed(pr)
        self.assertIn("multi-collection=1", text)
        self.assertIn("standalone=1", text)
        self.assertIn("collections=2", text)

    def test_tree_counts_include_the_subtree(self):
        s, _d = store()
        with mock.patch("builtins.print") as pr:
            tree.run(s, mock.Mock())
        self.assertIn("items=2", printed(pr))       # C1 holds K1 and K2

    def test_tree_ends_with_the_tail(self):
        s, _d = store()
        with mock.patch("builtins.print") as pr:
            tree.run(s, mock.Mock())
        self.assertIn("scanned=3", printed(pr))

    def test_a_cross_filed_item_counts_once_under_its_root(self):
        s, _d = store(rows=SIBLING_ITEMS, colls=SIBLING_COLLS)
        with mock.patch("builtins.print") as pr:
            tree.run(s, mock.Mock())
        text = printed(pr)
        self.assertIn("R  items=1", text)
        self.assertIn("items=1 multi-collection=0", text)  # one root, so not cross-root

    def test_empty_library_still_renders_the_collections(self):
        # §16.15: tree marks an empty library with ``[empty library]`` and still exits 0, but the
        # collections that do exist must not vanish with it.
        s, _d = store()
        s.items = lambda **kw: []
        with mock.patch("builtins.print") as pr:
            self.assertEqual(tree.run(s, mock.Mock()), 0)
        text = printed(pr)
        self.assertIn("[empty library]", text)
        self.assertIn("collections=2", text)
        self.assertIn("scanned=0", text)


class TagsCmd(unittest.TestCase):
    def test_tags_split_workflow_and_automatic(self):
        s, _d = store()
        with mock.patch("builtins.print") as pr:
            self.assertEqual(tags.run(s, mock.Mock(all_tags=False)), 0)
        text = printed(pr)
        self.assertIn("#nosource", text)
        self.assertIn("untagged=2", text)
        self.assertNotIn("LBM", text)          # automatic, excluded by default

    def test_all_tags_mixes_the_automatic_ones_in(self):
        s, _d = store()
        with mock.patch("builtins.print") as pr:
            tags.run(s, mock.Mock(all_tags=True))
        self.assertIn("LBM", printed(pr))

    def test_untagged_share_is_reported(self):
        s, _d = store()
        with mock.patch("builtins.print") as pr:
            tags.run(s, mock.Mock(all_tags=False))
        self.assertIn("untagged-share=67%", printed(pr))

    def test_zero_results_exit_one(self):
        # §16.15: every command but ``tree`` exits 1 on zero results.
        s, _d = store()
        s.items = lambda **kw: []
        with mock.patch("builtins.print") as pr:
            self.assertEqual(tags.run(s, mock.Mock(all_tags=False)), 1)
        self.assertIn("tags=0", printed(pr))


if __name__ == "__main__":
    unittest.main()
