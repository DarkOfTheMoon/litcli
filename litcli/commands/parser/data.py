"""``data``: local store CRUD (write · requires a decision), against the backend ``--backend`` names."""
from __future__ import annotations

import argparse

from .common import add_common_backend


def add_data(sub: argparse._SubParsersAction) -> None:
    d = sub.add_parser("data", help="local store operations (CRUD; read-only backends are reported)")
    dsub = d.add_subparsers(dest="data_cmd", required=True)

    dp = dsub.add_parser("get", help="single item, all fields")
    dp.add_argument("key")
    add_common_backend(dp)
    dp.add_argument("--format", choices=["table", "json", "csl"], default="table")

    dp = dsub.add_parser("add", help="ingest metadata / metadata + fulltext")
    dp.add_argument("--csl", default=None, help="import from a csljson file (takes precedence over fields)")
    dp.add_argument("--pdf", default=None, help="extract metadata from a local PDF (heuristic, for review)")
    dp.add_argument("--title", default="")
    dp.add_argument("--creator", action="append", default=[], help="'family name, given name', repeatable")
    dp.add_argument("--type", default="document")
    dp.add_argument("--year", default="")
    dp.add_argument("--doi", default="")
    dp.add_argument("--url", default="")
    dp.add_argument("--abstract", default="")
    dp.add_argument("--collection", action="append", default=[],
                    help="collection key to file the new item under, repeatable")
    dp.add_argument("--to", default=None, metavar="KEY",
                    help="merge into this existing item instead of adding: fill its blank fields, "
                         "append authors it lacks, union --collection; the dedup and completeness "
                         "gate is skipped; source/key is accepted")
    dp.add_argument("--force", action="store_true", help="skip dedup / completeness gate and write directly")
    dp.add_argument("--yes", action="store_true",
                    help="skip the interactive confirmation prompt (for --pdf; --force already implies this)")
    add_common_backend(dp)

    dp = dsub.add_parser("set", help="modify item fields")
    dp.add_argument("key")
    dp.add_argument("--title", default=None)
    dp.add_argument("--abstract", default=None)
    dp.add_argument("--year", default=None)
    dp.add_argument("--doi", default=None)
    dp.add_argument("--url", default=None)
    dp.add_argument("--creator", action="append", default=None, metavar="'FAMILY, GIVEN'",
                    help="replace the author list with these, repeatable")
    dp.add_argument("--collection", action="append", default=None,
                    help="collection key to file the item under, repeatable (replaces its current "
                         "set; pass one empty value, --collection \"\", to file it nowhere)")
    add_common_backend(dp)

    dp = dsub.add_parser("del", help="delete an item")
    dp.add_argument("key")
    add_common_backend(dp)

    dp = dsub.add_parser("attach", help="attach a fulltext file to an existing item")
    dp.add_argument("key")
    dp.add_argument("src", help="local path or URL")
    add_common_backend(dp)

    dp = dsub.add_parser("collection", help="create / rename / delete collections (write)")
    csub = dp.add_subparsers(dest="coll_action", required=True)
    cp = csub.add_parser("create", help="create a collection")
    cp.add_argument("name", help="collection name")
    cp.add_argument("--parent", default="", help="parent collection key (see it via `data tree`)")
    add_common_backend(cp)
    cp = csub.add_parser("rename", help="rename a collection")
    cp.add_argument("key", help="collection key (see it via `data tree`)")
    cp.add_argument("name", help="new collection name")
    add_common_backend(cp)
    cp = csub.add_parser("del", help="delete a collection (moves it to the trash; its items stay)")
    cp.add_argument("key", help="collection key (see it via `data tree`)")
    add_common_backend(cp)

    dp = dsub.add_parser("tree", help="list the collection tree (hierarchical display; read-only)")
    add_common_backend(dp)

    dp = dsub.add_parser("members", help="list items in a collection (filtered by collection; read-only)")
    dp.add_argument("coll_key", help="collection key (see it via `data tree`)")
    dp.add_argument("--no-recursive", action="store_true", default=False,
                    help="only that collection itself, without recursing into subcollections")
    add_common_backend(dp)
    dp.add_argument("--format", choices=["table", "json"], default="table")
    dp.add_argument("--limit", type=int, default=200, help="max items to list (0=unlimited)")
