"""The citation-graph edges: ``refs`` (backward), ``citing`` (forward), ``related`` (neighbours)."""
from __future__ import annotations

import argparse


def add_graph(sub: argparse._SubParsersAction) -> None:
    for name, help_ in (("refs", "references (bibliography): works cited by this item, look backward for foundations"),
                        ("citing", "works citing this item (forward tracking, by citation count desc)"),
                        ("related", "semantically related works (OpenAlex neighbours, S2 recommendations)")):
        pg = sub.add_parser(name, help=help_)
        pg.add_argument("key")
        pg.add_argument("--backend", default=None,
                        help="pin one source (default: openalex, then the other graph sources; "
                             "a 'source/key' prefix also selects it)")
        pg.add_argument("--limit", type=int, default=5)
        pg.add_argument("--format", choices=["table", "json", "csl"], default="table")
        pg.add_argument("--sort", choices=["cited"], default=None,
                        help="sort descending by citation count (refs/citing are already citation-desc; "
                             "this flag applies to related)")
        pg.add_argument("--no-cite", action="store_true", help="do not show in-text citations in table mode")
