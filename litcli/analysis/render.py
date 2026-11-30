"""The analysis output shapes: an evidence table, a JSON row, and the tail line.

Brush strokes stay here so the commands only supply rows: the table's dash for an unmeasured
cell, the title truncation, and the tail that always states what the numbers cover.
"""
from __future__ import annotations

#: Column order of an evidence row; ``flags`` carries markers such as ``nodoi``.
COLUMNS = ("score", "verdict", "flags", "key", "cited", "age", "type", "co", "title")

#: Titles are cut here so one long name cannot wrap the table.
TITLE_WIDTH = 70

#: Width of the score column.
SCORE_WIDTH = 6


def _cell(value, width: int = 0) -> str:
    text = "-" if value is None else str(value)
    if width and len(text) > width:
        text = text[:width]
    return text


def table(rows: list[dict]) -> str:
    """The rows as fixed-column text; ``None`` cells print ``-``."""
    out = []
    for row in rows:
        title = _cell(row.get("title"))[:TITLE_WIDTH]
        out.append(
            f"  {_cell(row.get('score')):>{SCORE_WIDTH}}  {_cell(row.get('verdict')):<4}"
            f"  {_cell(row.get('flags'), 6):<6}  {_cell(row.get('key')):<8}"
            f"  {_cell(row.get('cited')):>7}  {_cell(row.get('age')):>3}"
            f"  {_cell(row.get('type'), 12):<12}  {_cell(row.get('co')):>4}  {title}")
    return "\n".join(out)


def item_row(row: dict, parts: dict, verdict: str, reason: str) -> dict:
    """One ``--format json`` row; ``seed_ref`` is the DOI when there is one, else the key."""
    return {
        "key": row.get("key") or "",
        "doi": row.get("doi") or "",
        "title": row.get("title") or "",
        "score": row.get("score"),
        "axes": dict(parts),
        "verdict": verdict,
        "reason": reason,
        "seed_ref": row.get("doi") or row.get("key") or "",
    }


def tail(scanned: int, with_doi: int, requests: dict[str, int], hits: int,
         *, enriched: int | None = None) -> str:
    """The closing line: what was scanned, how much of it carried a DOI, and what was spent."""
    coverage = round(100 * with_doi / scanned) if scanned else 0
    spent = " ".join(f"{source}={n}" for source, n in sorted(requests.items())) or "-"
    line = (f"scanned={scanned} with-doi={with_doi} coverage={coverage}%"
            f" requests={{{spent}}} cache-hits={hits}")
    if enriched is not None:
        line += f" enriched={enriched} needed={with_doi}"
    return line
