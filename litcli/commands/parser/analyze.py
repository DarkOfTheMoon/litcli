"""The ``analyze`` argument surface: read-only reports over the library snapshot."""
from __future__ import annotations

import argparse

from ...effort import LEVELS


def _common(p: argparse.ArgumentParser) -> None:
    """Flags every analyzer takes; they sit on each subparser, not on ``analyze`` (argparse
    stops matching a parent's options once a subcommand has been parsed)."""
    p.add_argument("--format", choices=["table", "json"], default="table")
    p.add_argument("--out", default=None, help="write the report to this file instead of stdout")
    p.add_argument("--include-trashed", action="store_true", help="count trashed items too")
    p.add_argument("--no-cache", action="store_true", help="ignore the HTTP cache (the snapshot is rebuilt by version)")


def add_analyze(sub: argparse._SubParsersAction) -> None:
    a = sub.add_parser("analyze", help="read-only reports over the library (structure, ranking, dupes, echo)")
    asub = a.add_subparsers(dest="analysis_cmd", required=True)

    p = asub.add_parser("tree", help="collection tree with load, age and cross-root attribution")
    _common(p)

    p = asub.add_parser("items", help="rank one subtree by evidence")
    p.add_argument("collection", help="collection key, unique name or unique path")
    p.add_argument("--seed", action="append", default=[], metavar="KEY|DOI",
                   help="pin this work first, repeatable; also its references feed co-citation")
    p.add_argument("--effort", default="medium", choices=LEVELS,
                   help="how many rows may be enriched from outside (default medium)")
    p.add_argument("--limit", type=int, default=100, help="shown rows (0 = no cap; default 100)")
    _common(p)

    p = asub.add_parser("dupes", help="items filed twice, by DOI then title + first author")
    _common(p)

    p = asub.add_parser("tags", help="tag vocabulary by frequency, workflow tags kept apart")
    p.add_argument("--all-tags", action="store_true", help="include Zotero's automatic tags")
    _common(p)

    p = asub.add_parser("citations", help="external citation echo of a subtree (DOI rows only)")
    p.add_argument("collection", help="collection key, unique name or unique path")
    p.add_argument("--effort", default="medium", choices=LEVELS,
                   help="how many rows may be looked up (default medium)")
    p.add_argument("--limit", type=int, default=100, help="shown rows (0 = no cap; default 100)")
    _common(p)

    p = asub.add_parser("cache", help="snapshot stats (default), --drop or --rebuild")
    actions = p.add_mutually_exclusive_group()
    actions.add_argument("--stats", action="store_true", help="report the snapshot's rows (default)")
    actions.add_argument("--drop", action="store_true", help="delete the snapshot")
    actions.add_argument("--rebuild", action="store_true", help="drop and rebuild the snapshot now")
    _common(p)
