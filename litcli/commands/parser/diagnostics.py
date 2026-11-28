"""The top-level commands with no family of their own: ``export``, ``completions``, ``backends``.

``export`` reads items out of a store exactly as the ``data`` family does, but it sits here
because it has sat between the edges and the diagnostics since 0.1 — the order is the help.
"""
from __future__ import annotations

import argparse

from ...completions import SHELL_CHOICES
from .common import add_common_backend


def add_diagnostics(sub: argparse._SubParsersAction) -> None:
    p = sub.add_parser("export", help="export citations (read-only, no PDF)")
    p.add_argument("key", nargs="+", help="one or more item keys")
    add_common_backend(p)
    p.add_argument("--format", choices=["csljson", "bibtex", "ris", "text"], default="csljson")
    p.add_argument("--no-cite", action="store_true",
                   help="with --format text, print the bibliography without the in-text citation")

    cp = sub.add_parser("completions", help="generate shell completion scripts (enable via eval; bash/zsh/fish)")
    cp.add_argument("shell", choices=SHELL_CHOICES, help="target shell")

    p = sub.add_parser("backends", help="backend diagnostics / authorization "
                                        "(get a write key via `backends authorize` before writing)")
    bsub = p.add_subparsers(dest="backends_cmd")
    bsub.add_parser("list", help="list configured backends with capabilities (read-only)")
    bsub.add_parser("status", help="show each backend's authorization / connectivity status (read-only)")
    bp = bsub.add_parser("authorize", help="actively authorize against local Zotero and write back to config.toml")
    bp.add_argument("backend", nargs="?", default="zotero",
                    help="backend name (default zotero; only zotero supports local authorization currently)")
    bi = bsub.add_parser("install-browser",
                         help="download the browser cnki/douban drive (needs the playwright package)")
    bi.add_argument("browser", nargs="?", default="chromium", choices=["chromium", "firefox", "webkit"],
                    help="browser to download (default chromium)")
    bi.add_argument("--check", action="store_true",
                    help="don't download; launch the browser headless and report its version")
    bi.add_argument("--dry-run", action="store_true",
                    help="show what would be downloaded (passes --dry-run to the driver)")
    bi.add_argument("--with-deps", action="store_true",
                    help="also apt-install the OS libraries the browser needs (Debian/Ubuntu)")
