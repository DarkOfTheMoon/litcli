import importlib.util
import pathlib
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("context_cost", ROOT / "scripts/context_cost.py")
cc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cc)


class MeasureTest(unittest.TestCase):
    def test_counts_tokens_not_bytes(self):
        with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False) as f:
            f.write("x = 1\n")
        self.assertLess(cc.measure(pathlib.Path(f.name)), 10)


class ViolationsTest(unittest.TestCase):
    def test_reports_each_file_over_its_limit(self):
        with tempfile.TemporaryDirectory() as d:
            p = pathlib.Path(d) / "big.py"
            p.write_text("a = 1\n" * 500)
            out = cc.violations(pathlib.Path(d), {"source": 50, "test": 50, "exceptions": {}})
        self.assertEqual(len(out), 1)
        self.assertIn("big.py", out[0])

    def test_docs_use_the_doc_limit_not_the_source_limit(self):
        with tempfile.TemporaryDirectory() as d:
            root = pathlib.Path(d)
            (root / "docs").mkdir()
            (root / "docs" / "big.md").write_text("word " * 200)
            out = cc.violations(
                root,
                {"source": 9000, "test": 9000, "doc": 50, "docs": ["docs/*.md"], "exceptions": {}},
            )
        self.assertEqual(len(out), 1)
        self.assertTrue(out[0].startswith("docs/big.md: "))
        self.assertIn("> 50", out[0])

    def test_exception_raises_that_files_limit(self):
        with tempfile.TemporaryDirectory() as d:
            p = pathlib.Path(d) / "tests" / "x.py"
            p.parent.mkdir()
            p.write_text("a = 1\n" * 500)
            out = cc.violations(
                pathlib.Path(d), {"source": 50, "test": 50, "exceptions": {"tests/x.py": 9000}}
            )
        self.assertEqual(out, [])
