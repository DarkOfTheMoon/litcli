"""The weights and year window one analysis run is scored against.

``score`` used to be tied to a survey ``Project`` (question terms, filters). An analysis has no
question, so this profile carries only what the axes need: axis weights, type weights, and the
subtree's year span that ``b`` is positioned inside.
"""
from __future__ import annotations

from dataclasses import dataclass, field

#: Item types whose mere presence is evidence. The snapshot stores Zotero's raw ``itemType``,
#: which has neither ``review`` nor ``monograph``, so the real scholarly types are named too.
ACADEMIC_TYPES = frozenset({
    "review", "monograph", "thesis",                       # the spec's concepts
    "journalArticle", "article", "book", "bookSection",    # Zotero raw
    "chapter", "conferencePaper", "dissertation", "report", "preprint",
})

#: Axis weights; only their ratios matter (the total is a ranking key, not a score out of 1).
DEFAULT_WEIGHTS = {"a": 4.0, "b": 0.5, "c": 3.0, "d": 1.0}


@dataclass(frozen=True)
class AnalysisProfile:
    weights: dict[str, float] = field(default_factory=lambda: dict(DEFAULT_WEIGHTS))
    type_weight: dict[str, float] = field(default_factory=dict)
    year_min: int = 0
    year_max: int = 0


def _year_of(row: dict) -> int | None:
    try:
        year = int(str(row.get("year") or "")[:4])
    except ValueError:
        return None
    return year if 1000 < year <= 3000 else None


def for_rows(rows: list[dict]) -> AnalysisProfile:
    """A default-weighted profile spanning the given rows' publication years."""
    years = [y for y in (_year_of(r) for r in rows) if y is not None]
    return AnalysisProfile(
        weights=dict(DEFAULT_WEIGHTS),
        type_weight={t: 2.0 for t in ACADEMIC_TYPES},
        year_min=min(years) if years else 0,
        year_max=max(years) if years else 0,
    )
