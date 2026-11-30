"""The argparse surface: intent-based subcommands, dispatched by ``litcli.cli.main``.

Each ``--backend`` defaults to the backend that actually serves the intent (zotero for the
local store, openalex for the graph edges, zlibrary for books).

One module per command family; ``build_parser`` only orders them. The order is not taste: it is
the order the families entered the CLI, and it is what every ``--help`` lists.
"""
from __future__ import annotations

import argparse

from . import analyze, browser, common, data, diagnostics, fetch, graph, search, survey


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="litcli", description="General academic CLI (pluggable multi-backend)")
    common.add_common(parser)
    sub = parser.add_subparsers(dest="cmd", required=True)
    search.add_search(sub)
    graph.add_graph(sub)
    diagnostics.add_diagnostics(sub)
    survey.add_survey(sub)
    browser.add_browser(sub)
    data.add_data(sub)
    analyze.add_analyze(sub)
    fetch.add_fetch(sub)
    return parser
