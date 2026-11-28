"""``browser``: the shared session entitled reads go through, and its lifecycle."""
from __future__ import annotations

import argparse


def add_browser(sub: argparse._SubParsersAction) -> None:
    b = sub.add_parser("browser", help="the shared browser session entitled reads go through "
                                       "(sign in once, no cookie copying)")
    # Required like ``survey``/``data``: bare ``browser`` otherwise reaches the dispatch table
    # with ``browser_cmd`` None and prints ``[error] None`` instead of a usage line.
    bsub = b.add_subparsers(dest="browser_cmd", required=True)
    bl = bsub.add_parser("login", help="open a site in the shared profile to sign in; the browser stays up")
    bl.add_argument("site", nargs="?", help="site name (see `browser status`)")
    bsub.add_parser("status", help="per-site state of the live session: signed in / signed out / gated")
    bsub.add_parser("stop", help="stop the browser session this tool started")
