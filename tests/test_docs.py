"""Keep the Chinese and English READMEs saying the same things.

Two entry docs are two places to forget: a backend added to one, a command renamed in the other.
These tests pin the inventories and the language switch; prose is free to differ.
"""

import glob
import importlib.util
import os
import pathlib
import re
import subprocess
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from litcli import config
from tests.doc_helpers import _fenced

ROOT = os.path.join(os.path.dirname(__file__), "..")
ZH = os.path.join(ROOT, "README.md")
EN = os.path.join(ROOT, "README.en.md")

_COMMAND_RE = re.compile(r"`litcli\s+([a-z][a-z-]*)")
_BACKEND_RE = re.compile(r"--backend\s+([a-z\\\\|]+)")
# The backend table's first column is the surviving inventory now that the "what is fetched" column
# lives in docs/backends/: backends are written there as bare code spans, joined by a middle dot.
# Only the table under this header counts — a name merely mentioned in prose must not stand in for
# a missing row. The second cell tells the inventory apart from a look-alike table.
_TABLE_HEADER_RE = re.compile(r"^\|\s*(?:Backend|后端)\s*\|\s*(?:Capability|能力)\s*\|")
_BARE_CODE_RE = re.compile(r"`([a-z0-9_-]+)`")
#: The documented alias for the registry's ``zotero_local``.
_BACKEND_ALIASES = {"zotero": "zotero_local"}


def _read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def _commands(text):
    return set(_COMMAND_RE.findall(text))


def _separator(lines, header):
    """Whether the line after ``header`` is a table separator, i.e. a real table follows.

    Both outer pipes are required, matching the header regex above (house style).
    """
    nxt = lines[header + 1] if header + 1 < len(lines) else ""
    return bool(re.fullmatch(r"\|[-:| ]*-[-:| ]*\|", nxt.strip()))


def _table_backend_names(text):
    """Names in the first column of the backend table, in file order (duplicates kept)."""
    lines = text.splitlines()
    fenced = _fenced(lines)
    # A header shown inside a fence is an example, not the live table; the live one is followed by
    # its ``---`` separator (checked, so a prose line quoting the header cannot win either).
    start = next(
        (i for i, line in enumerate(lines) if not fenced[i] and _TABLE_HEADER_RE.match(line) and _separator(lines, i)),
        None,
    )
    if start is None:
        return []
    names = []
    for line in lines[start + 2 :]:  # skip the header and its --- separator
        if not line.startswith("|"):
            break
        # One name per alias spelling, so the zotero row's alias + key counts once, while a whole
        # duplicated row still shows up twice.
        cells = {_BACKEND_ALIASES.get(n, n) for n in _BARE_CODE_RE.findall(line.split("|")[1])}
        names.extend(sorted(cells))
    return names


def _table_backends(text):
    return set(_table_backend_names(text))


def _backends(text, registry):
    names = {n for group in _BACKEND_RE.findall(text) for n in group.split("\\|")}
    names = {_BACKEND_ALIASES.get(n, n) for n in names}
    return {n for n in names if n in registry} | _table_backends(text)


def _headings(text, marks):
    """How many lines open with exactly ``marks`` followed by a space."""
    return sum(1 for line in text.splitlines() if line.startswith(marks + " "))


_LINK_RE = re.compile(r"\]\(([^)]+)\)")

#: Chinese-only files by design: the always-loaded entry doc and the changelog.
_SINGLE_LANGUAGE = {"AGENTS.md", "CHANGELOG.md"}


def _doc_links(path):
    """Relative ``*.md`` link targets in ``path``, skipping external URLs and fragments."""
    text = path.read_text(encoding="utf-8")
    for target in _LINK_RE.findall(text):
        target = target.split("#", 1)[0]
        if not target or target.startswith(("http://", "https://", "mailto:")):
            continue
        if target.endswith(".md"):
            yield target


def _twin(path):
    if path.name.endswith(".en.md"):
        return path.with_name(path.name[: -len(".en.md")] + ".md")
    return path.with_name(path.name[: -len(".md")] + ".en.md")


class DocTreeParityTest(unittest.TestCase):
    def test_both_readmes_have_the_same_number_of_headings_at_each_level(self):
        a = pathlib.Path("README.md").read_text(encoding="utf-8")
        b = pathlib.Path("README.en.md").read_text(encoding="utf-8")
        for level in ("#", "##", "###"):
            with self.subTest(level=level):
                self.assertEqual(_headings(a, level), _headings(b, level))

    def test_every_doc_link_has_an_english_twin(self):
        docs = ["README.md", "README.en.md", *sorted(glob.glob("docs/**/*.md", recursive=True))]
        for md in docs:
            source = pathlib.Path(md)
            # Design history under docs/superpowers/ is Chinese-only in both directions.
            if source.parts[:2] == ("docs", "superpowers"):
                continue
            for target in _doc_links(source):
                with self.subTest(file=md, link=target):
                    resolved = (source.parent / target).resolve()
                    if resolved.name in _SINGLE_LANGUAGE:
                        continue
                    relative = resolved.relative_to(pathlib.Path(ROOT).resolve())
                    if relative.parts[:2] == ("docs", "superpowers"):
                        continue
                    self.assertTrue(resolved.exists(), target)
                    self.assertTrue(_twin(resolved).exists(), target)


class BackendTableParseTest(unittest.TestCase):
    """Only the table under the header is the inventory; a mention anywhere else must not count."""

    def test_a_name_outside_the_table_does_not_count(self):
        # `ieee` is mentioned in prose and in another table; only the backend table's row counts.
        text = (
            "`ieee` in prose\n\n| Command | Note |\n|---|---|\n| `ieee` | elsewhere |\n\n"
            "| Backend | Capability | Entitlement |\n|---|---|---|\n| `arxiv` | read | free |\n"
        )
        self.assertEqual(_table_backends(text), {"arxiv"})

    def test_the_chinese_header_and_the_alias_are_understood(self):
        text = "| 后端 | 能力 | 授权 |\n|---|---|---|\n| `zotero`（注册表键 `zotero_local`） | 读 | 本机库 |\n"
        self.assertEqual(_table_backends(text), {"zotero_local"})

    def test_a_look_alike_header_above_the_table_is_skipped(self):
        text = (
            "| Backend | Note |\n|---|---|\n| `ieee` | a compatibility table |\n\n"
            "| Backend | Capability | Entitlement |\n|---|---|---|\n| `arxiv` | read | free |\n"
        )
        self.assertEqual(_table_backends(text), {"arxiv"})

    def test_a_header_inside_a_fence_is_skipped(self):
        # A fenced sample shows the same header; the live table is the one outside the fence.
        text = (
            "```\n| Backend | Capability |\n|---|---|\n| `ieee` | a sample |\n```\n\n"
            "| Backend | Capability | Entitlement |\n|---|---|---|\n| `arxiv` | read | free |\n"
        )
        self.assertEqual(_table_backends(text), {"arxiv"})

    def test_a_tilde_fenced_header_is_skipped(self):
        text = (
            "~~~\n| Backend | Capability |\n|---|---|\n| `ieee` | a sample |\n~~~\n\n"
            "| Backend | Capability | Entitlement |\n|---|---|---|\n| `arxiv` | read | free |\n"
        )
        self.assertEqual(_table_backends(text), {"arxiv"})

    def test_a_tilde_line_inside_a_backtick_fence_does_not_close_it(self):
        text = (
            "```\n~~~\n| Backend | Capability |\n|---|---|\n| `ieee` | a sample |\n```\n\n"
            "| Backend | Capability |\n|---|---|\n| `arxiv` | read |\n"
        )
        self.assertEqual(_table_backends(text), {"arxiv"})

    def test_a_header_without_a_separator_is_not_a_table(self):
        # A prose line quoting the header has no ``---`` row under it; neither has a header
        # followed by a pipe-and-spaces row.
        text = (
            "| Backend | Capability | is the header.\nThe inventory follows.\n\n"
            "| Backend | Capability |\n|---|---|\n| `arxiv` | read |\n"
        )
        self.assertEqual(_table_backends(text), {"arxiv"})

    def test_a_spaces_only_row_is_not_a_separator(self):
        text = (
            "| Backend | Capability | is the header.\n| |\nThe inventory follows.\n\n"
            "| Backend | Capability |\n|---|---|\n| `arxiv` | read |\n"
        )
        self.assertEqual(_table_backends(text), {"arxiv"})

    def test_a_name_with_a_digit_or_a_hyphen_is_read(self):
        text = "| Backend | Capability |\n|---|---|\n| `x2` · `y-z` | read |\n"
        self.assertEqual(_table_backends(text), {"x2", "y-z"})

    def test_a_missing_table_parses_as_empty(self):
        # The stray `|` table must not stand in for the backend inventory.
        text = "only `ieee` prose\n\n| Command | Note |\n|---|---|\n| `ieee` | elsewhere |\n"
        self.assertEqual(_table_backends(text), set())

    def test_duplicate_rows_are_kept_by_the_name_list(self):
        text = (
            "| Backend | Capability | Entitlement |\n|---|---|---|\n"
            "| `arxiv` | read | free |\n| `arxiv` | read | free |\n"
        )
        self.assertEqual(_table_backend_names(text), ["arxiv", "arxiv"])


class ReadmeParityTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.zh = _read(ZH)
        cls.en = _read(EN)

    def test_both_link_each_other(self):
        self.assertIn("README.en.md", self.zh)
        self.assertIn("README.md", self.en)

    def test_same_commands(self):
        self.assertEqual(_commands(self.zh), _commands(self.en))

    def test_same_backends(self):
        registry = config._registry()
        self.assertEqual(_backends(self.zh, registry), _backends(self.en, registry))

    def test_documented_backends_exist(self):
        registry = config._registry()
        for text in (self.zh, self.en):
            for name in _backends(text, registry):
                self.assertIn(name, registry)

    def test_backend_table_lists_every_backend(self):
        # Per-backend detail moved into docs/backends/; the table's first column is all that is left
        # here, so that is where a dropped backend must show up.
        registry = config._registry()
        for text in (self.zh, self.en):
            # Sorted lists, not sets: a duplicated row must fail too.
            self.assertEqual(sorted(_table_backend_names(text)), sorted(registry))


class ContextBudgetTest(unittest.TestCase):
    """No file may grow past its budget unnoticed: the checker is the one gate over the whole tree."""

    def test_the_tree_is_within_the_context_budget(self):
        result = subprocess.run(
            [sys.executable, os.path.join(ROOT, "scripts", "context_cost.py"), "--check"],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)


class ContextCostScopeTest(unittest.TestCase):
    def test_the_scripts_count_as_source_too(self):
        # The helpers under ``scripts/`` are read before a change like any other file; one
        # left unmeasured grows the same way. Loaded by path: ``scripts`` is no package.
        spec = importlib.util.spec_from_file_location(
            "context_cost", os.path.join(ROOT, "scripts", "context_cost.py"))
        cost = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cost)
        measured = {p.relative_to(ROOT).as_posix() for p in cost._files(pathlib.Path(ROOT), {})}
        self.assertIn("scripts/context_cost.py", measured)
        self.assertIn("scripts/docs_index.py", measured)


class BrowserProfileDocTest(unittest.TestCase):
    """The profile default is what an upgrade silently changes: both docs must own it."""

    def test_both_readmes_name_the_new_profile_default(self):
        for name in ("README.md", "README.en.md"):
            text = _read(os.path.join(ROOT, name))
            self.assertIn("browser stop", text)

    def test_both_readmes_carry_the_escape_hatch(self):
        # The reader whose sign-ins sit in the old dedicated profile needs the way back to it
        # in the doc that told them the default changed.
        for name in ("README.md", "README.en.md"):
            text = _read(os.path.join(ROOT, name))
            self.assertIn('profile = "dedicated"', text)


if __name__ == "__main__":
    unittest.main()
