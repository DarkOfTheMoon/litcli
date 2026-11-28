"""``search``: one query across every configured backend and the keyless OA corpora."""
from __future__ import annotations

import argparse


def add_search(sub: argparse._SubParsersAction) -> None:
    p = sub.add_parser("search", help="search every configured backend plus the keyless OA corpora "
                                      "(read-only); --backend narrows to one")
    p.add_argument("query")
    only = p.add_mutually_exclusive_group()
    only.add_argument("--backend", default=None,
                      help="search this backend only (default: all enabled backends + keyless OA corpora)")
    only.add_argument("--all", action="store_true", help="explicit form of the default (all backends)")
    p.add_argument("--limit", type=int, default=10,
                   help="max results overall (default 10; 0 or less = no cap)")
    p.add_argument("--format", choices=["table", "json", "csl"], default="table")
    p.add_argument("--type", default=None, help="filter by item type (article/book/chapter/patent/...), reduce noise")
    p.add_argument("--title", default=None, help="narrow by title term (field-level filter, AND)")
    p.add_argument("--author", default=None, help="narrow by author name, e.g. Bonaventura")
    p.add_argument("--year", default=None, help="narrow by publication year, e.g. 2018")
    p.add_argument("--container", default=None, help="narrow by journal / book title")
    p.add_argument("--sort", choices=["cited"], default=None,
                   help="sort descending by citation count (default: by relevance to the query)")
    p.add_argument("--no-cite", action="store_true", help="do not show in-text citations in table mode")
