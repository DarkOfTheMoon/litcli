import importlib.util
import pathlib
import re
import unittest

from litcli import config

ROOT = pathlib.Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("docs_index", ROOT / "scripts/docs_index.py")
di = importlib.util.module_from_spec(spec)
spec.loader.exec_module(di)


_LINK_RE = re.compile(r"\[`([^`]+)`\]\(([^)]+)\)")


class IndexTest(unittest.TestCase):
    def _links(self, rows):
        return [_LINK_RE.search(row).groups() for row in rows[2:]]

    def test_one_row_per_registry_entry_in_registry_order(self):
        names = [name for name, _ in self._links(di.rows())]
        self.assertEqual(names, list(config._registry()))

    def test_rows_link_each_backend_to_its_doc_in_its_own_language(self):
        for index, suffix in (("README.md", ".md"), ("README.en.md", ".en.md")):
            for name, target in self._links(di.rows(index)):
                with self.subTest(index=index, backend=name):
                    self.assertEqual(target, name + suffix)
                    self.assertTrue((ROOT / "docs" / "backends" / target).is_file())

    def test_a_gated_backend_row_reports_its_gate_kind(self):
        from litcli.backends.sciencedirect import ScienceDirectBackend
        gate, key = di.facts("sciencedirect")
        self.assertEqual(gate, ScienceDirectBackend.GATE_KIND)
        self.assertEqual(key, ScienceDirectBackend.KEY_FORMS)

    def test_an_ungated_backend_reports_none(self):
        self.assertEqual(di.facts("crossref")[0], "none")

    def test_every_existing_doc_reads_back_its_pinned_lines(self):
        docs = ROOT / "docs" / "backends"
        for path in sorted(docs.glob("*.md")):
            if path.name.endswith(".en.md") or path.stem == "README":
                continue
            with self.subTest(backend=path.stem):
                lines = path.read_text(encoding="utf-8").splitlines()
                self.assertEqual(di.facts(path.stem), (
                    lines[0].removeprefix("Gate: ").strip(),
                    lines[1].removeprefix("Key: ").strip(),
                ))
