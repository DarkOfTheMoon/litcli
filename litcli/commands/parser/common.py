"""The root flags, and the ``--backend`` flag the store-reading commands share."""
from __future__ import annotations

import argparse

from ... import __version__


def add_common(parser: argparse.ArgumentParser) -> None:
    """Register the global options that precede any subcommand."""
    parser.add_argument("--version", action="version", version=f"litcli {__version__}")
    parser.add_argument("-v", "--verbose", action="store_true",
                        help="show sources that failed inside a fan-out search (also LITCLI_VERBOSE=1)")
    parser.add_argument("--no-cache", action="store_true",
                        help="bypass the response cache (also LITCLI_NO_CACHE=1)")
    parser.add_argument("--debug", action="store_true",
                        help="trace requests, pacing and retries to stderr (also LITCLI_DEBUG=1)")


def add_common_backend(p: argparse.ArgumentParser, fallback: str = "zotero") -> None:
    p.add_argument("--backend", default=None,
                   help=f"backend name (default {fallback}; a 'source/key' prefix also selects it)")
