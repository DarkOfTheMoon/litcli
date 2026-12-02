"""CLI surface smoke tests: every parser path answers ``--help`` and every leaf is dispatched.

The argparse surface is the part most easily broken by a refactor (renamed subcommand, dropped
option, a command added but never wired into ``cli``) and it is not exercised by the backend
stubs. These tests walk the parser itself and touch neither the network nor the local library.
"""
import argparse
import contextlib
import io
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from litcli import cli, completions as completions_mod
from litcli.commands import graph
from litcli.commands.parser import build_parser

#: The surface the docs, the skill and the completion scripts all promise.
EXPECTED = {
    "search", "refs", "citing", "related", "export", "completions", "backends", "data", "fetch",
    "browser", "survey", "analyze",
}
EXPECTED_PARENTS = {
    "data": {"get", "add", "set", "del", "attach", "tree", "members", "collection"},
    "backends": {"list", "status", "authorize", "install-browser"},
    "browser": {"login", "status", "stop"},
    "survey": {"new", "run", "status", "stop"},
    "analyze": {"tree", "items", "dupes", "tags", "citations", "cache"},
}


def _subparsers(parser):
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            return action.choices
    return {}


def _leaves(parser, path=()):
    """Yield every command path, including intermediates (``data`` as well as ``data get``)."""
    yield path
    for name, child in _subparsers(parser).items():
        yield from _leaves(child, (*path, name))


class CliSurfaceTest(unittest.TestCase):
    def setUp(self):
        self.parser = build_parser()

    def test_expected_commands_exist(self):
        self.assertEqual(set(_subparsers(self.parser)), EXPECTED)
        for parent, children in EXPECTED_PARENTS.items():
            self.assertEqual(set(_subparsers(_subparsers(self.parser)[parent])), children, parent)

    def test_every_command_answers_help(self):
        for path in _leaves(self.parser):
            with self.subTest(path=" ".join(path) or "<root>"):
                out = io.StringIO()
                with contextlib.redirect_stdout(out), self.assertRaises(SystemExit) as ctx:
                    self.parser.parse_args([*path, "--help"])
                self.assertEqual(ctx.exception.code, 0)
                self.assertIn("usage:", out.getvalue())

    def test_a_parent_command_needs_its_subcommand(self):
        """Bare ``data``/``browser``/``survey`` get a usage block, not ``[error] None``.

        ``data`` and ``survey`` already required one; ``browser`` did not, so it reached the
        dispatch table with ``browser_cmd`` None and the ``KeyError`` handler printed the
        stringified key. ``backends`` stays optional: bare ``backends`` is its list form.
        """
        for parent in ("data", "browser", "survey"):
            with self.subTest(parent), contextlib.redirect_stderr(io.StringIO()) as err, \
                    self.assertRaises(SystemExit) as ctx:
                self.parser.parse_args([parent])
            self.assertEqual(ctx.exception.code, 2)
            self.assertIn("usage:", err.getvalue())
            self.assertNotIn("[error] None", err.getvalue())

    def test_every_command_is_dispatched(self):
        """A parser entry with no handler fails nothing until someone runs it — pin the wiring.

        ``_DISPATCH`` is the only thing ``main`` reads, so it is pinned directly and in both
        directions: the table and the parser must name the same commands, and every entry must
        resolve to a handler. A table built from the handler dicts would pass with its own key
        dropped, and a stale key with no parser command would pass the one-way check.
        """
        self.assertEqual(set(cli._DISPATCH), set(_subparsers(self.parser)))
        for cmd, (table, attr) in cli._DISPATCH.items():
            with self.subTest(cmd):
                if table is None:  # a direct command: ``main`` calls it from the top-level map
                    self.assertTrue(callable(cli._TOP_LEVEL_COMMANDS[cmd]))
                    continue
                # The values ``attr`` takes are the command's own leaves, except for the graph
                # edges, whose key is the command itself.
                leaves = {cmd} if attr == "cmd" else set(_subparsers(_subparsers(self.parser)[cmd]))
                self.assertTrue(leaves, cmd)
                for leaf in leaves:
                    self.assertTrue(callable(table[leaf]), f"{cmd} {leaf}")
        self.assertEqual(set(cli._DATA_COMMANDS), EXPECTED_PARENTS["data"])
        self.assertEqual(set(cli._BROWSER_COMMANDS), EXPECTED_PARENTS["browser"])
        self.assertEqual(set(cli._SURVEY_COMMANDS), EXPECTED_PARENTS["survey"])

    def test_every_nested_command_has_a_handler(self):
        """``backends`` children each reach a function (or the documented ``list`` fallback)."""
        from litcli.commands import diagnostics

        children = set(_subparsers(_subparsers(self.parser)["backends"]))
        self.assertEqual(children - set(diagnostics._SUBCOMMANDS), {"list"})
        self.assertEqual(set(diagnostics._SUBCOMMANDS) - children, set())

    def test_every_graph_edge_maps_to_a_parser_command(self):
        self.assertLessEqual(set(graph.EDGE_METHODS), set(_subparsers(self.parser)))

    def test_completion_spec_covers_the_surface(self):
        spec = completions_mod.build_spec(self.parser)
        self.assertEqual(set(spec["top"]), EXPECTED)

    def test_version_flag(self):
        with self.assertRaises(SystemExit) as ctx, contextlib.redirect_stdout(io.StringIO()) as out:
            self.parser.parse_args(["--version"])
        self.assertEqual(ctx.exception.code, 0)
        self.assertIn("litcli ", out.getvalue())


if __name__ == "__main__":
    unittest.main()


class BrokerModuleTest(unittest.TestCase):
    """``litcli -m litcli.browser_broker ...``: how a frozen build starts its broker.

    A frozen executable has no ``python -m``: ``sys.executable`` is litcli itself, so the broker
    is spawned with the module flag in front (``browser_broker._broker_argv``). The top-level
    parser has to recognise it, or every browser command of an installed build dies on exit 2.
    """

    def test_the_module_flag_reaches_the_broker(self):
        from unittest import mock

        from litcli import browser_broker
        with mock.patch.object(browser_broker, "main", return_value=0) as ran:
            self.assertEqual(cli.main(["-m", "litcli.browser_broker", "--profile", "/p",
                                       "--headless"]), 0)
        ran.assert_called_once_with(["--profile", "/p", "--headless"])
