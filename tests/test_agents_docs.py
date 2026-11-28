"""Pin the backend docs and the AGENTS.md table to the registry.

Every backend has a class, an entry in the always-loaded index and a pair of docs. The three can
only drift apart when one is added or removed: each test below names the side that lost a row.
"""
import importlib
import pathlib
import re
import unittest

from litcli import config

ROOT = pathlib.Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs" / "backends"
AGENTS = ROOT / "AGENTS.md"
AGENTS_HEADER = "| Backend | Module | Base | Gate | Capability |"
GATES = {"cf", "waf", "anubis", "altcha", "ddos-guard", "browser", "none"}
#: Both languages of a doc carry the same two pinned lines; a lost line must fail in either.
LANGS = (("zh", ".md"), ("en", ".en.md"))
#: An index row links the backend name to its doc; the name and the link are what must match.
_INDEX_ROW_RE = re.compile(r"^\| \[`([a-z_]+)`\]\(", re.MULTILINE)


def _pinned(path):
    lines = path.read_text(encoding="utf-8").splitlines()
    return (lines[0].removeprefix("Gate: ").strip(),
            lines[1].removeprefix("Key: ").strip())


def _agents_rows():
    """The five cells of every data row under the AGENTS.md backend header, in file order."""
    lines = AGENTS.read_text(encoding="utf-8").splitlines()
    start = lines.index(AGENTS_HEADER)
    rows = []
    for line in lines[start + 2:]:
        if not line.startswith("|"):
            break
        rows.append([cell.strip().strip("`") for cell in line.strip().strip("|").split("|")])
    return rows


class DocSetTest(unittest.TestCase):
    def test_every_registered_backend_has_a_doc_and_an_english_twin(self):
        for name in config._registry():
            with self.subTest(backend=name):
                self.assertTrue((DOCS / f"{name}.md").is_file())
                self.assertTrue((DOCS / f"{name}.en.md").is_file())

    def test_no_doc_without_a_registered_backend(self):
        docs = {p.stem for p in DOCS.glob("*.md") if not p.name.endswith(".en.md")}
        self.assertEqual(docs - {"README"}, set(config._registry()))

    def test_gate_is_from_the_closed_set(self):
        for name in config._registry():
            for lang, suffix in LANGS:
                with self.subTest(backend=name, lang=lang):
                    self.assertIn(_pinned(DOCS / f"{name}{suffix}")[0], GATES)

    def test_gated_backend_gate_matches_the_class(self):
        from litcli.backends._gated import GatedBackend
        for name, cls in config._registry().items():
            if not issubclass(cls, GatedBackend):
                continue
            for lang, suffix in LANGS:
                with self.subTest(backend=name, lang=lang):
                    self.assertEqual(_pinned(DOCS / f"{name}{suffix}")[0], cls.GATE_KIND)

    def test_both_languages_pin_the_same_lines(self):
        for name in config._registry():
            with self.subTest(backend=name):
                self.assertEqual(_pinned(DOCS / f"{name}.md"), _pinned(DOCS / f"{name}.en.md"))

    def test_key_line_is_not_empty(self):
        for name in config._registry():
            for lang, suffix in LANGS:
                with self.subTest(backend=name, lang=lang):
                    self.assertTrue(_pinned(DOCS / f"{name}{suffix}")[1])

    def test_backend_modules_have_a_real_docstring(self):
        for name in config._registry():
            with self.subTest(backend=name):
                cls = config._registry()[name]
                doc = importlib.import_module(cls.__module__).__doc__ or ""
                self.assertGreaterEqual(len(doc.strip().splitlines()), 3)

    def test_the_index_has_one_row_per_backend(self):
        for index in ("README.md", "README.en.md"):
            with self.subTest(index=index):
                text = (DOCS / index).read_text(encoding="utf-8")
                self.assertEqual(_INDEX_ROW_RE.findall(text), list(config._registry()))

    def test_the_index_has_no_placeholder_left(self):
        for index in ("README.md", "README.en.md"):
            with self.subTest(index=index):
                self.assertNotIn("| — |", (DOCS / index).read_text(encoding="utf-8"))


class AgentsTableTest(unittest.TestCase):
    def test_the_agents_table_is_the_registry(self):
        # Both directions: a missing row and a row for a backend nobody registered must both fail.
        self.assertEqual(sorted(row[0] for row in _agents_rows()), sorted(config._registry()))

    def test_every_agents_row_matches_its_class_and_doc(self):
        rows = {row[0]: row for row in _agents_rows()}
        for name, cls in config._registry().items():
            with self.subTest(backend=name):
                _, module, base, gate, capability = rows[name]
                self.assertEqual(module, cls.__module__.rsplit(".", 1)[-1])
                self.assertEqual(base, cls.__bases__[0].__name__)
                self.assertEqual(sorted(filter(None, capability.split(","))),
                                 sorted(cls.capabilities.fget(cls)))
                # Non-gated gates (browser / ddos-guard / anubis) have no class attribute; the
                # doc's own pinned line is the only source for those.
                for lang, suffix in LANGS:
                    self.assertEqual(gate, _pinned(DOCS / f"{name}{suffix}")[0],
                                     f"{lang} doc: {name}{suffix}")


if __name__ == "__main__":
    unittest.main()
