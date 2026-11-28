"""``survey``: a research subject kept on disk, walked one hop at a time.

The flag surface lives with the command bodies (``litcli.commands.survey``); this module only
registers it in the tree.
"""
from __future__ import annotations

import argparse

from ..survey import add_new_parser, add_run_parser, add_status_parser, add_stop_parser


def add_survey(sub: argparse._SubParsersAction) -> None:
    srv = sub.add_parser("survey", help="a research subject kept on disk: build a corpus around "
                                        "a question, one hop at a time")
    srvsub = srv.add_subparsers(dest="survey_cmd", required=True)
    add_new_parser(srvsub.add_parser("new", help="create a project from a question and seeds"))
    add_run_parser(srvsub.add_parser("run", help="walk the graph from the last checkpoint"))
    add_status_parser(srvsub.add_parser("status", help="report a project as JSON"))
    add_stop_parser(srvsub.add_parser("stop", help="ask a walk to end at its next hop boundary"))
