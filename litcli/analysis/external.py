"""OpenAlex citation echoes (references, citing sample, per-year curve, trend) under a budget.

Each source has its own cap. A request is counted before it goes out, so an exhausted budget or
a dead network costs a ``None`` and never raises: the run keeps its local ordering and the tail
line states what was spent.
"""
from __future__ import annotations

import httpx

from .. import transport
from ..debug import notice

#: Timeout of one payload request, seconds.
PAYLOAD_TIMEOUT = 15.0

#: Items of the citing sample kept per work.
CITING_SAMPLE = 3

#: Window length of each side of the trend ratio, years.
TREND_WINDOW = 5

#: Recent/prior mean ratio at or above this is growth, at or below ``DECAY`` is decay.
GROWTH = 1.5
DECAY = 0.5

_WORK_URL = "https://api.openalex.org/works/doi:{}"
_SELECT = "cited_by_count,counts_by_year,referenced_works,cited_by_api_url"


def _bare(url: str) -> str:
    """The OpenAlex short id of a full work URL (``https://openalex.org/W1`` -> ``W1``)."""
    return (url or "").rstrip("/").rsplit("/", 1)[-1]


class Budget:
    """Per-source request counters; ``consume`` refuses once a source is at its cap."""

    def __init__(self, caps: dict[str, int]):
        self.caps = dict(caps)
        self._used: dict[str, int] = {}

    def consume(self, source: str) -> bool:
        used = self._used.get(source, 0)
        if used >= self.caps.get(source, 0):
            return False
        self._used[source] = used + 1
        return True

    def spent(self) -> dict[str, int]:
        return dict(self._used)

    @property
    def hit_cap(self) -> bool:
        return any(self._used.get(source, 0) >= cap for source, cap in self.caps.items())


def trend(series: dict[str, int], current_year: int) -> str:
    """``growth`` / ``flat`` / ``decay`` / ``unknown`` from the last five years against the five before."""
    recent = [series.get(str(y), 0) for y in range(current_year - TREND_WINDOW, current_year)]
    prior = [series.get(str(y), 0) for y in range(current_year - 2 * TREND_WINDOW, current_year - TREND_WINDOW)]
    recent_mean = sum(recent) / TREND_WINDOW
    prior_mean = sum(prior) / TREND_WINDOW
    if not recent_mean and not prior_mean:
        return "unknown"
    ratio = recent_mean / prior_mean if prior_mean else float("inf")
    if ratio >= GROWTH:
        return "growth"
    if ratio <= DECAY:
        return "decay"
    return "flat"


def _citing(client, url: str, budget: Budget) -> list[str]:
    if not budget.consume("openalex"):
        return []
    # ``params`` would replace the URL's own ``filter=cites:...`` query (httpx), so merge in.
    target = httpx.URL(url).copy_merge_params({"per-page": str(CITING_SAMPLE), "select": "title"})
    resp = client.get(str(target), timeout=PAYLOAD_TIMEOUT)
    if resp.status_code != 200:
        notice(f"[skipped] openalex citing {url}: HTTP {resp.status_code}")
        return []
    results = (resp.json() or {}).get("results") or []
    return [r.get("title") or "" for r in results[:CITING_SAMPLE] if r.get("title")]


def fetch_work(doi: str, budget: Budget) -> dict | None:
    """One work's echo, or ``None`` when the budget is spent or the source answers nothing."""
    if not budget.consume("openalex"):
        return None
    try:
        client = transport.client()
        resp = client.get(_WORK_URL.format(doi), params={"select": _SELECT},
                          timeout=PAYLOAD_TIMEOUT)
        if resp.status_code != 200:
            notice(f"[skipped] openalex {doi}: HTTP {resp.status_code}")
            return None
        work = resp.json() or {}
    except Exception as exc:
        notice(f"[skipped] openalex {doi}: {type(exc).__name__}: {exc}")
        return None
    series = {str(row.get("year")): row.get("cited_by_count") or 0
              for row in (work.get("counts_by_year") or [])}
    citing_url = work.get("cited_by_api_url")
    citing: list[str] = []
    if citing_url:
        try:
            citing = _citing(client, citing_url, budget)
        except Exception as exc:
            notice(f"[skipped] openalex citing {citing_url}: {type(exc).__name__}: {exc}")
            citing = []
    return {
        "cited_by": work.get("cited_by_count") or 0,
        "refs": [_bare(ref) for ref in (work.get("referenced_works") or [])],
        "series": series,
        "citing": citing,
        "trend": trend(series, _current_year()),
    }


def _current_year() -> int:
    from .. import scoring

    return scoring.CURRENT_YEAR
