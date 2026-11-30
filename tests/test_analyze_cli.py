"""The ``analyze`` argument surface.

The flags are the contract the docs and the skill promise: ``--format``/``--out`` on every
subcommand, the effort cap only where enrichment happens, and three mutually exclusive cache
actions. The last case pins that a JSON row's DOI is a legal ``survey new`` seed.
"""
import unittest
from unittest import mock

from litcli import cli
from litcli.cli import build_parser


class Cli(unittest.TestCase):
    def test_analyze_subcommands_registered(self):
        p = build_parser()
        ns = p.parse_args(["analyze", "items", "LBM", "--seed", "K1", "--format", "json"])
        self.assertEqual(ns.analysis_cmd, "items")
        self.assertEqual(ns.collection, "LBM")
        self.assertEqual(ns.seed, ["K1"])

    def test_tree_takes_no_collection(self):
        self.assertEqual(build_parser().parse_args(["analyze", "tree"]).analysis_cmd, "tree")

    def test_common_flags_reach_every_subcommand(self):
        for name in ("tree", "dupes", "tags", "cache"):
            with self.subTest(name=name):
                ns = build_parser().parse_args(["analyze", name, "--format", "json", "--out", "/x"])
                self.assertEqual(ns.format, "json")
                self.assertEqual(ns.out, "/x")

    def test_cache_flags_are_mutually_exclusive(self):
        p = build_parser()
        self.assertTrue(p.parse_args(["analyze", "cache", "--stats"]).stats)
        with self.assertRaises(SystemExit):
            p.parse_args(["analyze", "cache", "--drop", "--rebuild"])

    def test_effort_is_checked(self):
        p = build_parser()
        self.assertEqual(p.parse_args(["analyze", "items", "LBM", "--effort", "max"]).effort, "max")
        with self.assertRaises(SystemExit):
            p.parse_args(["analyze", "items", "LBM", "--effort", "huge"])

    def test_json_row_doi_is_a_survey_seed(self):
        ns = build_parser().parse_args(["survey", "new", "porous media", "--seed", "10.1/x"])
        self.assertEqual(ns.seed, ["10.1/x"])


class Dispatch(unittest.TestCase):
    def test_every_leaf_has_a_handler(self):
        for name in ("tree", "items", "dupes", "tags", "citations", "cache"):
            with self.subTest(name=name):
                self.assertIn(name, cli._ANALYZE_COMMANDS)


class BrokenPipe(unittest.TestCase):
    """A big report piped into ``head`` buffers past the exit: the last flush is where it fails.

    Without flushing inside the guarded block the EPIPE only surfaces in the interpreter's
    shutdown, after the handler, and Python prints an "Exception ignored" traceback.
    """

    class _Out:
        def write(self, text):
            return len(text)

        def flush(self):
            raise BrokenPipeError

        def fileno(self):
            return 1

    def test_a_late_broken_pipe_still_exits_zero(self):
        parser = mock.Mock()
        parser.parse_args.return_value = mock.Mock(cmd="x", debug=False, verbose=False, no_cache=False)
        with mock.patch.object(cli, "build_parser", return_value=parser), \
             mock.patch.object(cli, "load_config", return_value={}), \
             mock.patch.dict(cli._DISPATCH, {"x": (None, None)}), \
             mock.patch.dict(cli._TOP_LEVEL_COMMANDS, {"x": lambda cfg, args: 0}), \
             mock.patch("sys.stdout", self._Out()), \
             mock.patch("sys.stderr"), \
             mock.patch("os.dup2") as dup2:
            self.assertEqual(cli.main(["x"]), 0)
        dup2.assert_called_once()


if __name__ == "__main__":
    unittest.main()
