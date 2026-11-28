"""Pin the backend docs and the AGENTS.md table to the registry.

Every backend has a class, an entry in the always-loaded index and a pair of docs. Each side is
edited on its own, so each test below names the side that drifted from the registry.
"""

import importlib
import importlib.util
import pathlib
import re
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

from litcli import config

ROOT = pathlib.Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs" / "backends"
AGENTS = ROOT / "AGENTS.md"
AGENTS_HEADER = "| Backend | Module | Base | Gate | Capability |"
#: The index renders its own header; scoping to it keeps a stray table from standing in.
INDEX_HEADER = "| Backend | Gate | Key | Capability |"
_spec = importlib.util.spec_from_file_location("docs_index", ROOT / "scripts" / "docs_index.py")
docs_index = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(docs_index)
GATES = docs_index.GATES
#: The three non-gated kinds no class constant carries (a hand-written challenge or a login wall);
#: cnki / douban follow their ``PlaywrightBackend`` base and everything else has no gate.
CLASS_GATES = {"scihub": "ddos-guard", "doab": "anubis", "zlibrary": "browser"}
#: Both languages of a doc carry the same two pinned lines; a lost line must fail in either.
LANGS = (("zh", ".md"), ("en", ".en.md"))
#: An index row links the backend name to its doc, then repeats the doc's Gate and Key and the
#: class's capabilities; every one of those cells is pinned below.
_INDEX_ROW_RE = re.compile(r"^\| \[`([a-z0-9_-]+)`\]\(([a-z0-9_.-]+)\) \|")
#: Index languages, paired with the doc suffix whose pinned lines the same row must repeat.
INDEXES = (("README.md", ".md"), ("README.en.md", ".en.md"))


def _pinned(path):
    """A doc's pinned Gate and Key; the prefixes are asserted so a bare ``Key:`` cannot pass."""
    lines = path.read_text(encoding="utf-8").splitlines()
    if len(lines) < 2 or not lines[0].startswith("Gate: ") or not lines[1].startswith("Key: "):
        raise AssertionError(f"{path}: the first two lines must be 'Gate: …' / 'Key: …'")
    return lines[0].removeprefix("Gate: ").strip(), lines[1].removeprefix("Key: ").strip()


#: Both Markdown fence markers; a sample table is usually shown in one of them.
_FENCE = ("```", "~~~")


def _fenced(lines):
    """Per line: True while inside a fence, the fence markers themselves included.

    A fence only closes on its own marker, so a ``~~~`` line inside a ``` block does not end it.
    """
    flags = []
    marker = None
    for line in lines:
        stripped = line.lstrip()
        if marker is None:
            marker = next((m for m in _FENCE if stripped.startswith(m)), None)
            flags.append(marker is not None)
        elif stripped.startswith(marker):
            flags.append(True)
            marker = None
        else:
            flags.append(True)
    return flags


def _header_line(lines, header, path):
    """The index of the first unfenced ``header``; a missing one is an assertion, not a ``ValueError``."""
    fenced = _fenced(lines)
    start = next((i for i, line in enumerate(lines) if line == header and not fenced[i]), None)
    if start is None:
        raise AssertionError(f"{path}: missing the {header!r} header")
    return start


def _agents_rows():
    """The five cells of every data row under the AGENTS.md backend header, in file order."""
    lines = AGENTS.read_text(encoding="utf-8").splitlines()
    start = _header_line(lines, AGENTS_HEADER, AGENTS)
    rows = []
    for line in lines[start + 2 :]:
        if not line.startswith("|"):
            break
        rows.append([cell.strip().strip("`") for cell in line.strip().strip("|").split("|")])
    return rows


def _index_rows(index):
    """``(name, target, gate, key, capability)`` per index row; ``None`` if malformed."""
    path = DOCS / index
    lines = path.read_text(encoding="utf-8").splitlines()
    start = _header_line(lines, INDEX_HEADER, path)
    rows = []
    for line in lines[start + 2 :]:
        if not line.startswith("|"):
            break
        match = _INDEX_ROW_RE.match(line)
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        # Malformed means a row that cannot be checked cell by cell: the name/link cell does not
        # parse, the Key is not a code span, or the Capability cell is empty.
        if not match or len(cells) != 4 or not (cells[2].startswith("`") and cells[2].endswith("`")) or not cells[3]:
            rows.append(None)
            continue
        rows.append((*match.groups(), cells[1], cells[2].strip("`"), cells[3]))
    return rows


class DocSetTest(unittest.TestCase):
    def test_every_registered_backend_has_a_doc_and_an_english_twin(self):
        for name in config._registry():
            with self.subTest(backend=name):
                self.assertTrue((DOCS / f"{name}.md").is_file())
                self.assertTrue((DOCS / f"{name}.en.md").is_file())

    def test_no_doc_without_a_registered_backend(self):
        docs = {p.stem for p in DOCS.glob("*.md") if not p.name.endswith(".en.md")}
        twins = {p.name[: -len(".en.md")] for p in DOCS.glob("*.en.md")}
        self.assertEqual(docs - {"README"}, set(config._registry()))
        self.assertEqual(twins - {"README"}, set(config._registry()))

    def test_gate_is_from_the_closed_set(self):
        for name in config._registry():
            for lang, suffix in LANGS:
                with self.subTest(backend=name, lang=lang):
                    self.assertIn(_pinned(DOCS / f"{name}{suffix}")[0], GATES)

    def test_gated_backend_gate_and_key_match_the_class(self):
        from litcli.backends._gated import GatedBackend

        for name, cls in config._registry().items():
            if not issubclass(cls, GatedBackend):
                continue
            for lang, suffix in LANGS:
                with self.subTest(backend=name, lang=lang):
                    gate, key = _pinned(DOCS / f"{name}{suffix}")
                    self.assertEqual(gate, cls.GATE_KIND)
                    self.assertEqual(key, cls.KEY_FORMS)

    def test_a_non_gated_gate_matches_its_mechanism(self):
        # The invariant runs both ways: a ``browser`` gate needs a browser mechanism (the
        # Playwright base, or the hand-rolled broker zlibrary names in CLASS_GATES), and nothing
        # else non-gated carries a gate. Neither side is read back from the docs.
        from litcli.backends._gated import GatedBackend
        from litcli.backends.playwright import PlaywrightBackend

        for name, cls in config._registry().items():
            if issubclass(cls, GatedBackend):
                continue
            browser = issubclass(cls, PlaywrightBackend) or CLASS_GATES.get(name) == "browser"
            expected = "browser" if browser else CLASS_GATES.get(name, "none")
            for lang, suffix in LANGS:
                with self.subTest(backend=name, lang=lang):
                    gate = _pinned(DOCS / f"{name}{suffix}")[0]
                    self.assertEqual(gate, expected)
                    self.assertEqual(gate == "browser", browser)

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
        # A one-liner does not say what the backend reads; two sentences over three lines do.
        # (The shortest module docstring measures 239 chars / 5 sentences / 4 lines.)
        for name in config._registry():
            with self.subTest(backend=name):
                cls = config._registry()[name]
                doc = (importlib.import_module(cls.__module__).__doc__ or "").strip()
                self.assertGreaterEqual(len(doc), 120)
                self.assertGreaterEqual(len(doc.splitlines()), 3)
                self.assertGreaterEqual(len(re.findall(r"[.!?](?:\s|$)", doc + ".")), 2)

    def test_the_index_has_one_row_per_backend(self):
        for index, suffix in INDEXES:
            with self.subTest(index=index):
                expected = [(name, name + suffix) for name in config._registry()]
                self.assertEqual([row[:2] if row else None for row in _index_rows(index)], expected)

    def test_every_index_row_matches_its_doc_and_class(self):
        # The row's Gate and Key are copies of the doc's pinned lines for the same language, and
        # its Capability cell is the class's own capability set. A drift in any of the three cells
        # must name itself.
        for index, suffix in INDEXES:
            rows = {row[0]: row for row in _index_rows(index) if row}
            for name, cls in config._registry().items():
                with self.subTest(index=index, backend=name):
                    row = rows.get(name)
                    self.assertIsNotNone(row, name)
                    _, _, gate, key, capability = row
                    doc_gate, doc_key = _pinned(DOCS / f"{name}{suffix}")
                    self.assertEqual(gate, doc_gate)
                    self.assertEqual(key, doc_key)
                    self.assertEqual(
                        sorted(c.strip() for c in capability.split(",") if c.strip()),
                        sorted(cls.capabilities.fget(cls)),
                    )

    def test_the_index_has_no_placeholder_left(self):
        for index, _ in INDEXES:
            with self.subTest(index=index):
                self.assertNotIn("`—`", (DOCS / index).read_text(encoding="utf-8"))


class AgentsTableTest(unittest.TestCase):
    def test_the_agents_table_is_the_registry(self):
        # Order and duplicates too, not just membership: one row per backend in registry order.
        self.assertEqual([row[0] for row in _agents_rows()], list(config._registry()))

    def test_every_agents_row_matches_its_class_and_doc(self):
        rows = {row[0]: row for row in _agents_rows()}
        for name, cls in config._registry().items():
            with self.subTest(backend=name):
                row = rows.get(name)
                self.assertIsNotNone(row, name)
                self.assertEqual(len(row), 5, row)
                _, module, base, gate, capability = row
                self.assertEqual(module, cls.__module__.rsplit(".", 1)[-1])
                self.assertEqual(base, cls.__bases__[0].__name__)
                self.assertEqual(
                    sorted(c.strip() for c in capability.split(",") if c.strip()), sorted(cls.capabilities.fget(cls))
                )
                # Non-gated gates have no class attribute; the doc's own pinned line is the source.
                for lang, suffix in LANGS:
                    self.assertEqual(gate, _pinned(DOCS / f"{name}{suffix}")[0], f"{lang} doc: {name}{suffix}")


if __name__ == "__main__":
    unittest.main()
