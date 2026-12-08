"""data add ingestion-flow stub tests: mock metadata + backend, assert --pdf heuristic candidate /
dedup gate / --force / --csl."""
import argparse
import json
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from litcli.commands.data import cmd_data_add


class _FakeBackend:
    def __init__(self, existing=None, item=None):
        self.name = "zotero"
        self.added = []
        self.patched = []
        self.renamed = []
        self.deleted = []
        self._existing = existing or []
        self.item = item or _item()

    def search(self, query, limit=10):
        return self._existing

    def add(self, item, collections=None):
        self.added.append(item)
        self.collections = collections
        return "NEWKEY"

    def create_collection(self, name, parent=""):
        self.created = (name, parent)
        return "NEWCOLL"

    def rename_collection(self, key, name):
        self.renamed.append((key, name))

    def delete_collection(self, key):
        self.deleted.append(key)

    def get(self, key):
        from litcli.errors import NotFound
        if key != "KEY":
            raise NotFound(f"no item {key}")
        return self.item

    def patch(self, key, fields, item=None):
        self.patched.append((key, fields))
        return self.item


def _item(title="T", creators=None, year="2020", doi=""):
    from litcli.models import AcademicItem
    if creators is None:
        creators = [{"family": "A", "given": "B"}]
    return AcademicItem(source="zotero", key="", title=title, creators=creators, year=year, doi=doi)


def _args(**over):
    d = dict(backend="zotero", pdf=None, csl=None, title="T", creator=[],
             type="document", year="2020", doi="", url="", abstract="", force=False, yes=False,
             collection=None, to=None)
    d.update(over)
    return argparse.Namespace(**d)


class DataAddStubTest(unittest.TestCase):
    def test_pdf_heuristic_shows_candidate_then_writes(self):
        fb = _FakeBackend()
        with mock.patch("litcli.metadata.extract_metadata", return_value=_item(title="Deep learning", doi="10.1/x")), \
             mock.patch("litcli.commands.data.get_backend", return_value=fb):
            rc = cmd_data_add({}, _args(pdf="/tmp/a.pdf", yes=True))
        self.assertEqual(rc, 0)
        self.assertEqual(len(fb.added), 1)
        self.assertEqual(fb.added[0].title, "Deep learning")

    def test_pdf_heuristic_cancel_does_not_write(self):
        # Without --yes/--force the confirm prompt must be answered; a negative answer cancels the write.
        fb = _FakeBackend()
        with mock.patch("litcli.metadata.extract_metadata", return_value=_item(title="Deep learning", doi="10.1/x")), \
             mock.patch("litcli.commands.data.get_backend", return_value=fb), \
             mock.patch("builtins.input", return_value="n"), \
             mock.patch("litcli.commands.data.sys.stdin.isatty", return_value=True):
            rc = cmd_data_add({}, _args(pdf="/tmp/a.pdf"))
        self.assertEqual(rc, 2)
        self.assertEqual(len(fb.added), 0)

    def test_no_terminal_refuses_the_review_instead_of_cancelling(self):
        # Piped stdin used to hit EOF and read as "user cancelled"; say what to do instead.
        from litcli.errors import BadInput

        fb = _FakeBackend()
        with mock.patch("litcli.metadata.extract_metadata", return_value=_item(title="T", doi="10.1/x")), \
             mock.patch("litcli.commands.data.get_backend", return_value=fb), \
             mock.patch("litcli.commands.data.sys.stdin.isatty", return_value=False), \
             self.assertRaises(BadInput) as caught:
            cmd_data_add({}, _args(pdf="/tmp/a.pdf"))
        self.assertIn("--yes", str(caught.exception))
        self.assertEqual(fb.added, [])

    def test_duplicate_doi_rejected_without_force(self):
        fb = _FakeBackend(existing=[_item(doi="10.1/x", title="Old")])
        with mock.patch("litcli.metadata.extract_metadata", return_value=_item(title="New", doi="10.1/x")), \
             mock.patch("litcli.commands.data.get_backend", return_value=fb):
            rc = cmd_data_add({}, _args(pdf="/tmp/a.pdf"))
        self.assertEqual(rc, 2)
        self.assertEqual(len(fb.added), 0)

    def test_force_overrides_duplicate(self):
        fb = _FakeBackend(existing=[_item(doi="10.1/x", title="Old")])
        with mock.patch("litcli.metadata.extract_metadata", return_value=_item(title="New", doi="10.1/x")), \
             mock.patch("litcli.commands.data.get_backend", return_value=fb):
            rc = cmd_data_add({}, _args(pdf="/tmp/a.pdf", force=True))
        self.assertEqual(rc, 0)
        self.assertEqual(len(fb.added), 1)

    def test_add_to_fills_blanks_appends_creators_and_merges_collections(self):
        # The dedup gate refuses a duplicate; --to turns the refusal into "merge into that item".
        existing = _item(title="Old", year="", creators=[])
        existing.extra["collections"] = ["C1"]
        fb = _FakeBackend(existing=[existing], item=existing)
        cand = _item(title="Old", doi="10.1/x", year="2020",
                     creators=[{"family": "A", "given": "B"}, {"family": "C", "given": "D"}])
        cand.abstract = "an abstract"
        with mock.patch("litcli.metadata.extract_metadata", return_value=cand), \
             mock.patch("litcli.commands.data.get_backend", return_value=fb):
            rc = cmd_data_add({}, _args(pdf="/tmp/a.pdf", to="KEY", collection=["C2", "C1"], yes=True))
        self.assertEqual(rc, 0)
        self.assertEqual(fb.added, [])
        key, fields = fb.patched[0]
        self.assertEqual(key, "KEY")
        self.assertEqual(fields["year"], "2020")
        self.assertEqual(fields["abstract"], "an abstract")
        self.assertEqual(fields["creators"], [{"family": "A", "given": "B"},
                                              {"family": "C", "given": "D"}])
        self.assertEqual(fields["collections"], ["C1", "C2"])

    def test_add_to_fills_bibliographic_blanks(self):
        # The merge set matches aggregate._merge_two: a bare record completed from a full one.
        existing = _item(title="Old")
        fb = _FakeBackend(existing=[existing], item=existing)
        cand = _item(title="Old")
        cand.container_title = "J. Fluid Mech."
        cand.volume = "12"
        cand.page = "3-9"
        cand.publisher = "CUP"
        cand.edition = "2"
        with mock.patch("litcli.metadata.extract_metadata", return_value=cand), \
             mock.patch("litcli.commands.data.get_backend", return_value=fb):
            cmd_data_add({}, _args(pdf="/tmp/a.pdf", to="KEY", yes=True))
        fields = fb.patched[0][1]
        self.assertEqual({k: fields[k] for k in
                          ("container_title", "volume", "page", "publisher", "edition")},
                         {"container_title": "J. Fluid Mech.", "volume": "12", "page": "3-9",
                          "publisher": "CUP", "edition": "2"})

    def test_add_to_accepts_a_source_prefixed_key(self):
        # Table output prints "zotero/KEY"; handing it back must work like read commands do.
        existing = _item(title="Old")
        fb = _FakeBackend(existing=[existing], item=existing)
        cand = _item(title="Old")
        cand.abstract = "new"
        with mock.patch("litcli.metadata.extract_metadata", return_value=cand), \
             mock.patch("litcli.commands.data.get_backend", return_value=fb):
            rc = cmd_data_add({}, _args(pdf="/tmp/a.pdf", to="zotero/KEY", yes=True))
        self.assertEqual(rc, 0)
        self.assertEqual(fb.patched[0][0], "KEY")

    def test_add_to_keeps_a_literal_creator(self):
        # CSL institutional authors carry no family; they must survive the merge and the write.
        existing = _item(title="Old", creators=[])
        fb = _FakeBackend(existing=[existing], item=existing)
        cand = _item(title="Old", creators=[{"literal": "World Health Organization"}])
        with mock.patch("litcli.metadata.extract_metadata", return_value=cand), \
             mock.patch("litcli.commands.data.get_backend", return_value=fb):
            cmd_data_add({}, _args(pdf="/tmp/a.pdf", to="KEY", yes=True))
        self.assertEqual(fb.patched[0][1]["creators"],
                         [{"literal": "World Health Organization"}])

    def test_add_to_does_not_repeat_a_literal_creator_on_a_re_run(self):
        # Zotero reads a single-field ``name`` back as ``family``; the same institution must not
        # be appended again when the candidate still carries it as ``literal``.
        existing = _item(title="Old", creators=[{"family": "World Health Organization", "given": ""}])
        fb = _FakeBackend(existing=[existing], item=existing)
        cand = _item(title="Old", creators=[{"literal": "World Health Organization"}])
        with mock.patch("litcli.metadata.extract_metadata", return_value=cand), \
             mock.patch("litcli.commands.data.get_backend", return_value=fb):
            rc = cmd_data_add({}, _args(pdf="/tmp/a.pdf", to="KEY", yes=True))
        self.assertEqual(rc, 0)
        self.assertEqual(fb.patched, [])

    def test_add_to_with_nothing_to_write_is_a_success(self):
        existing = _item(title="Old", creators=[], year="2020")
        fb = _FakeBackend(existing=[existing], item=existing)
        cand = _item(title="Old", creators=[], year="2020")
        with mock.patch("litcli.metadata.extract_metadata", return_value=cand), \
             mock.patch("litcli.commands.data.get_backend", return_value=fb):
            rc = cmd_data_add({}, _args(pdf="/tmp/a.pdf", to="KEY", yes=True))
        self.assertEqual(rc, 0)
        self.assertEqual(fb.patched, [])

    def test_add_passes_deduped_collection_keys(self):
        fb = _FakeBackend()
        with mock.patch("litcli.commands.data.get_backend", return_value=fb):
            rc = cmd_data_add({}, _args(collection=["C1", "C2", "C1"]))
        self.assertEqual(rc, 0)
        self.assertEqual(fb.collections, ["C1", "C2"])

    def test_add_to_keeps_existing_values(self):
        existing = _item(title="Old", year="1999")
        fb = _FakeBackend(existing=[existing], item=existing)
        cand = _item(title="Old", year="2020")
        cand.abstract = "only new bit"
        with mock.patch("litcli.metadata.extract_metadata", return_value=cand), \
             mock.patch("litcli.commands.data.get_backend", return_value=fb):
            cmd_data_add({}, _args(pdf="/tmp/a.pdf", to="KEY", yes=True))
        self.assertEqual(fb.patched[0][1], {"abstract": "only new bit"})

    def test_add_to_unknown_key_fails(self):
        fb = _FakeBackend()
        with mock.patch("litcli.metadata.extract_metadata", return_value=_item(title="T")), \
             mock.patch("litcli.commands.data.get_backend", return_value=fb), \
             self.assertRaises(Exception) as caught:
            cmd_data_add({}, _args(pdf="/tmp/a.pdf", to="NOPE", yes=True))
        self.assertIn("NOPE", str(caught.exception))
        self.assertEqual(fb.added, [])

    def test_add_to_rejects_a_batch(self):
        import tempfile
        fb = _FakeBackend()
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as fh:
            json.dump([{"title": "A", "type": "article"}, {"title": "B", "type": "article"}], fh)
        try:
            with mock.patch("litcli.commands.data.get_backend", return_value=fb), \
                 self.assertRaises(Exception) as caught:
                cmd_data_add({}, _args(csl=fh.name, to="KEY", yes=True))
        finally:
            os.unlink(fh.name)
        self.assertIn("--to", str(caught.exception))
        self.assertEqual(fb.patched, [])

    def test_set_writes_creators_and_clears_collections(self):
        from litcli.commands.data import cmd_data_set
        fb = _FakeBackend()
        args = argparse.Namespace(backend="zotero", key="KEY", title=None, abstract=None,
                                  year=None, doi=None, url=None, collection=[""],
                                  creator=["A, B"])
        with mock.patch("litcli.commands.data.resolve_backend", return_value=(fb, "KEY")):
            rc = cmd_data_set({}, args)
        self.assertEqual(rc, 0)
        self.assertEqual(fb.patched[0][1],
                         {"creators": [{"family": "A", "given": "B"}], "collections": []})

    def test_collection_create_rename_delete_strip_the_source_prefix(self):
        from litcli.commands.data import cmd_data_collection
        fb = _FakeBackend()
        base = dict(backend=None, name=None, parent="", key=None)
        cases = [(dict(base, coll_action="create", name="N", parent="zotero/PC"), None),
                 (dict(base, coll_action="rename", key="zotero/C1", name="N2"), None),
                 (dict(base, coll_action="del", key="zotero/C1"), None)]
        with mock.patch("litcli.commands.data.get_backend", return_value=fb):
            for args, _ in cases:
                self.assertEqual(cmd_data_collection({}, argparse.Namespace(**args)), 0)
        self.assertEqual(fb.created, ("N", "PC"))
        self.assertEqual(fb.renamed, [("C1", "N2")])
        self.assertEqual(fb.deleted, ["C1"])

    def test_set_empty_creator_clears_the_list(self):
        from litcli.commands.data import cmd_data_set
        fb = _FakeBackend()
        args = argparse.Namespace(backend="zotero", key="KEY", title=None, abstract=None,
                                  year=None, doi=None, url=None, collection=None,
                                  creator=[""])
        with mock.patch("litcli.commands.data.resolve_backend", return_value=(fb, "KEY")):
            cmd_data_set({}, args)
        self.assertEqual(fb.patched[0][1], {"creators": []})

    def test_csl_input_uses_from_csl(self):
        fb = _FakeBackend()
        csl = '{"title":"CSL Title","author":[{"family":"Doe","given":"J"}],"issued":{"date-parts":[[2020]]}}'
        with mock.patch("litcli.commands.data.get_backend", return_value=fb), \
             mock.patch("builtins.open", mock.mock_open(read_data=csl)):
            rc = cmd_data_add({}, _args(csl="/tmp/x.json", doi="10.9/z", title="Ignored"))
        self.assertEqual(rc, 0)
        self.assertEqual(len(fb.added), 1)
        self.assertEqual(fb.added[0].title, "CSL Title")

    @staticmethod
    def _csl(*records):
        return json.dumps(list(records))

    def test_csl_array_from_an_export_adds_every_record(self):
        # ``export --format csljson`` emits a JSON array; ``data add --csl`` must take all of it.
        fb = _FakeBackend()
        payload = self._csl(
            {"title": "First", "author": [{"family": "A"}], "issued": {"date-parts": [[2020]]}},
            {"title": "Second", "author": [{"family": "B"}], "issued": {"date-parts": [[2021]]}})
        with mock.patch("litcli.commands.data.get_backend", return_value=fb), \
             mock.patch("builtins.open", mock.mock_open(read_data=payload)):
            rc = cmd_data_add({}, _args(csl="/tmp/batch.json"))
        self.assertEqual(rc, 0)
        self.assertEqual([i.title for i in fb.added], ["First", "Second"])

    def test_csl_array_gates_each_record_separately(self):
        fb = _FakeBackend(existing=[_item(doi="10.1/dup", title="Old")])
        payload = self._csl(
            {"title": "Dupe", "DOI": "10.1/dup", "author": [{"family": "A"}],
             "issued": {"date-parts": [[2020]]}},
            {"title": "Fresh", "author": [{"family": "B"}], "issued": {"date-parts": [[2021]]}})
        with mock.patch("litcli.commands.data.get_backend", return_value=fb), \
             mock.patch("builtins.open", mock.mock_open(read_data=payload)):
            rc = cmd_data_add({}, _args(csl="/tmp/batch.json"))
        self.assertEqual(rc, 2)  # the batch was partly gated
        self.assertEqual([i.title for i in fb.added], ["Fresh"])

    def test_an_empty_csl_array_is_reported(self):
        fb = _FakeBackend()
        with mock.patch("litcli.commands.data.get_backend", return_value=fb), \
             mock.patch("builtins.open", mock.mock_open(read_data="[]")):
            rc = cmd_data_add({}, _args(csl="/tmp/empty.json"))
        self.assertEqual(rc, 2)
        self.assertEqual(fb.added, [])

    def test_csl_missing_authors_hits_half_gate(self):
        fb = _FakeBackend()
        with mock.patch("litcli.commands.data.get_backend", return_value=fb), \
             mock.patch("builtins.open", mock.mock_open(read_data='{"title":"NoAuthor"}')):
            rc = cmd_data_add({}, _args(csl="/tmp/x.json"))
        self.assertEqual(rc, 2)  # semi-import gate rejection (no authors, no year)
        self.assertEqual(len(fb.added), 0)


if __name__ == "__main__":
    unittest.main()
