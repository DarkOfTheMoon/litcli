"""Axis values, verdict bands and their reasons — pure functions over one snapshot row.

An axis is ``None`` when the row cannot support it: no citation count (not enriched), no DOI, a
year that does not parse. ``None`` is rendered as ``-`` and counts as 0 in the total, so an
unmeasured row never outranks a measured one.
"""
from __future__ import annotations

from types import SimpleNamespace

from .. import scoring
from .profile import ACADEMIC_TYPES, AnalysisProfile

#: Below this ``a`` a row needs another kind of evidence to leave ``weak``.
CORE_A = 0.5
#: Below this ``c`` a row needs another kind of evidence to leave ``weak``.
CORE_C = 0.3


def _a(row: dict) -> float | None:
    cited = row.get("cited_by_count")
    if cited is None:
        return None
    year = row.get("year")
    if not year:
        return 0.0
    if scoring._year(str(year)) is None:
        return None
    return scoring._classicness(SimpleNamespace(year=year, cited_by_count=cited))


def _b(row: dict, profile: AnalysisProfile) -> float:
    year = scoring._year(str(row.get("year") or ""))
    if year is None or not profile.year_max:
        return 0.5
    span = max(1, profile.year_max - profile.year_min)
    return min(1.0, max(0.0, (year - profile.year_min) / span))


def _c(row: dict, seed_refs: list[set[str]], refs: dict[str, set[str]]) -> float | None:
    own = refs.get(row.get("doi") or "")
    if not own:
        return None
    wanted: set[str] = set()
    for ref_set in seed_refs:
        wanted |= ref_set
    return len(own & wanted) / max(1, len(own))


def axes(row: dict, profile: AnalysisProfile, seed_refs: list[set[str]],
         refs: dict[str, set[str]]) -> dict[str, float | None]:
    """Every axis for one row; ``None`` marks an axis that was not measurable."""
    item_type = row.get("type") or ""
    weight = profile.type_weight.get(item_type, 0.2)
    if item_type in ACADEMIC_TYPES:
        weight = max(weight, 1.0)
    return {
        "a": _a(row),
        "b": _b(row, profile),
        "c": _c(row, seed_refs, refs),
        "d": weight,
    }


def _shown(parts: dict, key: str) -> str:
    value = parts.get(key)
    return "-" if value is None else f"{value:.2f}"


def judge(parts: dict, item_type: str, enriched: bool) -> tuple[str, str]:
    """The verdict band and its reason: floor first, percentile-style bands after.

    Academic types and measured evidence both lift a row off ``weak``; only an enriched row can
    reach ``core``, so a row nothing was fetched for never claims the top band.
    """
    a = parts.get("a") or 0.0
    c = parts.get("c") or 0.0
    reason = (f"a={_shown(parts, 'a')} c={_shown(parts, 'c')} d={_shown(parts, 'd')}"
              f" citations={parts.get('cited_by') or 0} age={parts.get('age') or '-'}")
    if item_type in ACADEMIC_TYPES:
        return ("core" if enriched and (a >= CORE_A or c >= CORE_C) else "edge"), reason
    if a == 0 and c == 0:
        return "weak", reason
    if enriched and (a >= CORE_A or c >= CORE_C):
        return "core", reason
    return "edge", reason


def total(parts: dict, profile: AnalysisProfile) -> float:
    """The weighted sum used only to order rows; unmeasured axes contribute nothing."""
    return sum(profile.weights.get(key, 0.0) * (parts.get(key) or 0.0) for key in ("a", "b", "c", "d"))
