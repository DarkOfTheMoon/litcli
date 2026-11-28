"""``fetch``: get the file behind an id (read-only, nothing is stored)."""
from __future__ import annotations

import argparse


def add_fetch(sub: argparse._SubParsersAction) -> None:
    f = sub.add_parser("fetch", help="save the fulltext for a DOI / arXiv id / ISBN (read-only)")
    f.add_argument("target", help="DOI, arXiv id (arxiv/1806.09180), or ISBN; a title with --book")
    #: A second positional so the 0.1 verbs (``fetch fulltext <doi>`` / ``fetch book <title>``)
    #: and unquoted book titles still parse; ``cmd_fetch`` joins them back together.
    f.add_argument("extra", nargs="*", metavar="target", help=argparse.SUPPRESS)
    f.add_argument("--book", action="store_true",
                   help="treat the target as a book title and use a book backend (an ISBN also "
                        "takes the book path without this flag)")
    f.add_argument("--backend", default=None,
                   help="book backend (default zlibrary; a bare DOI/arXiv id is not a book)")
    f.add_argument("--no-download", action="store_true", help="print the link instead of saving the file")
    f.add_argument("--out", default=None,
                   help="save path or directory (default: <key>.<ext> in the current directory)")
    f.add_argument("--lines", type=int, default=0, help="print that many leading text lines as a preview")
    f.add_argument("--email", default=None, help="contact e-mail for the Unpaywall/OpenAlex polite pools")
    f.add_argument("--scihub", action="store_true",
                   help="also try Sci-Hub after the legitimate OA sources (copyright-evading mirror)")
    f.add_argument("--limit", type=int, default=5, help="book candidates to list (with --book)")
    f.add_argument("--pick", type=int, default=1, help="1-based book candidate to resolve (default 1)")
