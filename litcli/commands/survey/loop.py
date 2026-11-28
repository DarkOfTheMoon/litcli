"""The walk itself: the frontier, one hop's gather/expand/admit pass, and `run_loop`."""
from __future__ import annotations

import contextlib
import signal
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from ... import cache, effort, expansion, project, scoring, survey_events
from ...admission import decide, rank
from ...errors import LitcliError
from ...provenance import stamp
from .copy import _download_kept, _write_meta
from .deps import Deps, _again_later, _askable
from .project import STOP_NAME, _frontier, _landed, _row_item

#: Candidates the opening search may supply when the user named no seeds.
OPENING_SEEDS = 3
#: Rows per source a second opening pass reads when the first came back off the question.
OPENING_RETRY = 10


def _raiser(signum: int) -> Callable:
    """A handler that unwinds the stack, for a signal whose default action would just exit."""
    def raised(_signum, _frame) -> None:
        raise SystemExit(128 + signum)
    return raised


def _second_strike(previous) -> Callable:
    """The handler left behind after a first strike: still the caller's, then always unwinds.

    The caller's own handler keeps getting its signal, but the unwind has to be ours so one
    type carries both signals: SIGTERM's default kills the process without the `finally` that
    removes the lock, and SIGINT's raises KeyboardInterrupt, which none of the checkpoint
    saves around the walk catch.
    """
    def handler(signum, frame) -> None:
        if callable(previous) and previous is not signal.default_int_handler:
            with contextlib.suppress(BaseException):
                previous(signum, frame)
        _raiser(signum)(signum, frame)

    return handler


@dataclass
class _Walk:
    """The state one run carries between hops, so the hop blocks can be plain functions."""

    survey_project: project.Project
    deps: Deps
    emit: Callable[..., None]
    trace: list[dict]
    seen: set[str]
    frontier: list[dict]
    landed: dict[str, str]
    collected: set[str]
    cited: Counter[str]
    counters: dict[str, int]
    sites: list[str]
    envelope: dict
    best_evidence: float
    session_was_alive: bool = True
    streak: int = 0
    admitted_total: int = 0
    landed_total: int = 0
    retried: set[str] = field(default_factory=set)


def _gather_frontier(w: _Walk, hop: int) -> str:
    """Land the admitted rows that carry no copy yet; returns the stop a strike raised.

    A row can be admitted and never handed to the download path: a seed is, since it is never
    seen as a fresh candidate, and so is a row whose run was killed between its admission and
    its copy. Land those before expanding, once each: the row's own `download` records it, so
    a resume reads it back and skips the second try. A row demoted by the cap is on the
    frontier to be *expanded*, not collected: only an admitted work is worth a copy, and
    spending the publisher allowance on rows that will never enter the collection would
    starve the copies that matter.
    """
    stop = ""
    for row in w.frontier:
        identity_now = str(row.get("identity"))
        if (not row.get("admit") or identity_now in w.landed
                or w.counters["publisher"] <= 0):
            continue
        w.counters["publisher"] -= 1
        item = _row_item(row)
        try:
            try:
                status = _download_kept(item, w.deps, w.survey_project, w.session_was_alive)
            except SystemExit:
                # The second strike: the copy in flight cannot be finished, and a stuck wait
                # must not cost the walk its checkpoint — the row records it, so the resume
                # reads it back and skips the second try.
                status = "error:interrupted"
                stop = "interrupted"
            w.landed[identity_now] = status
            w.landed_total += status in ("ok", "cookie")
            # The checkpoint line before the sidecar: a strike between the two still leaves
            # the row saying it was not landed.
            project.append_seen(w.survey_project, {**row, "download": status})
            _write_meta(w.survey_project, item, status)
            w.emit("download", hop=hop, identity=identity_now, key=item.key, status=status)
        except SystemExit:
            # The strike landed after the wait, in the record itself (a slow disk, a blocked
            # stream). The bookkeeping may be short one line, but the walk still ends as
            # interrupted instead of unwinding mid-hop without a stop.
            stop = "interrupted"
        if stop:
            break
    return stop


def _expand_frontier(w: _Walk, batch: list[dict], hop: int) -> tuple[list[dict], list[str],
                                                                     list[str], int, dict, int, bool]:
    """Expand this hop's batch and judge what comes back.

    Returns ``(pending, expanded_now, abandoned_now, errored, charged_by, charged, struck)``:
    the judged candidates are kept or dropped together once the hop is over, so the caller
    decides how many may enter and which of them is the score's, not the order the sources
    happened to answer in.
    """
    stop = False
    errored = charged = 0
    expanded_now: list[str] = []
    abandoned_now: list[str] = []
    #: This hop's judged candidates. They are kept or dropped together once the hop is
    #: over: how many may enter is the envelope's call and which of them is the score's,
    #: not the order the sources happened to answer in.
    pending: list[dict] = []
    #: The collection as it stood when the hop opened. Frozen for the whole hop, so two
    #: candidates of the same hop are scored against the same thing.
    collected_at_hop_start = set(w.collected)
    #: Citers as they stood when the hop opened, frozen for the same reason.
    cited_at_hop_start = Counter(w.cited)
    #: What the whole hop charged, per site, for the refund below: a warm cache over a
    #: batch refunds every row that hit it, not only the last one.
    charged_by: dict[str, int] = {}
    for row in batch:
        item = _row_item(row)
        # The axis cells are edges read from EACH work, so a row starts with its full
        # allowance every time; only the per-site caps are carried across the run.
        for axis in expansion.AXES:
            w.counters[axis] = int(w.envelope[axis])
        attempts: dict[str, int] = {}
        pairs = []
        spent_before = cache.stats()["by"]
        try:
            # Pulled eagerly: a failing axis must keep the candidates already handed
            # back, and one unexpandable row must not take the rest of the hop with it.
            for pair in expansion.expand(item, w.deps.sources(), w.envelope, w.counters,
                                         attempts):
                pairs.append(pair)
        except SystemExit:
            # The second strike, mid-read: the row is left out of `expanded`, so the
            # resume expands it again. The pairs already handed back this hop are
            # still judged and recorded below.
            stop = True
            break
        except (LitcliError, KeyError, ValueError, TypeError) as e:
            # KeyError is a 200 with no body, ValueError a 200 that is not JSON at all;
            # both are how the backends report one unreadable answer.
            errored += 1
            identity_now = str(row.get("identity"))
            # A row that failed was not really expanded, so the failure must not cost
            # it: it goes back on the frontier for the next hop, and stays out of
            # `expanded` so an interruption does not lose it either. A row the graph
            # cannot resolve at all (a 404, an id the source does not know) gets one
            # retry and is then written off into `abandoned`, or it would run the topic
            # to `max_hops` alone. `errored` keeps either case off the streak below.
            if identity_now not in w.retried or _again_later(e):
                w.retried.add(identity_now)
                w.frontier.append(row)
            else:
                abandoned_now.append(identity_now)
            w.emit("error", hop=hop, identity=identity_now, reason=str(e))
        else:
            # Nobody looked (every site was spent before this row's turn) is not the
            # same as nothing found: the row stays unexpanded, or a resume skips it.
            if pairs or attempts or not _askable(item, w.deps.sources()):
                expanded_now.append(str(row.get("identity")))
        # One `references` call is several requests behind a batch, so the attempt
        # charge is only the floor: the site pays for what was really spent, on the
        # site the requests went to.
        row_charge = 0
        for site, made in attempts.items():
            charged_by[site] = charged_by.get(site, 0) + made
            row_charge += made
        spent_after = cache.stats()["by"]
        for site in w.sites:
            over = max(0, int((spent_after.get(site) or {}).get("misses", 0))
                       - int((spent_before.get(site) or {}).get("misses", 0))
                       - attempts.get(site, 0))
            if over:
                w.counters[site] = int(w.counters.get(site, 0)) - over
                charged_by[site] = charged_by.get(site, 0) + over
                row_charge += over
        charged += row_charge
        for candidate, axis in pairs:
            stamp([candidate], w.deps.by_name.get(candidate.source) or w.deps.sources()[0])
            carried = scoring.evidence(candidate, w.survey_project,
                                       collected_at_hop_start, cited_at_hop_start)
            total, parts = scoring.score(candidate, w.survey_project,
                                         collected_at_hop_start, w.trace)
            candidate.extra["score"] = total
            candidate.extra["evidence"] = carried
            verdict = decide(candidate, w.survey_project, w.seen)
            w.seen.add(verdict["identity"])
            pending.append({
                "identity": verdict["identity"], "admit": verdict["admit"],
                "reason": verdict["reason"], "hop": hop, "axis": axis,
                "source": candidate.source, "key": candidate.key,
                "title": candidate.title, "doi": candidate.doi, "year": candidate.year,
                "score": total, "evidence": carried, "parts": parts,
                "referenced_works": candidate.extra.get("referenced_works") or [],
                "item": candidate})
    return pending, expanded_now, abandoned_now, errored, charged_by, charged, stop


def _admit(w: _Walk, pending: list[dict], hop: int, stop: str = "") -> tuple[str, bool, int]:
    """Spend the judged hop: best first, only as many as the envelope allows.

    ``stop`` is the stop the expansion already raised (a second strike leaves the pairs it
    handed back judged but their copies unsent). Returns ``(stop, struck, fresh)``. A demoted
    row still gets its record and its reason, but no copy — and, when the cap is what demoted
    it, a place back on the frontier (see the ``refill`` note below).
    """
    struck, fresh = False, 0
    rank(pending, int(w.envelope["admit"]))
    #: Rows the cap demoted although they cleared the floor. They leave the collection
    #: but keep a place in the walk: ``expand`` says so, here for the rest of the run
    #: and in the row for a resume to rebuild. Only a ``rank`` demotion qualifies —
    #: every other refusal already says the row is not worth looking from (below the
    #: floor, outside the window, already seen). They are queued after this loop, so
    #: the works admitted by the same hop are expanded first.
    refill: list[dict] = []
    for row in pending:
        if not row["admit"] and row["reason"].startswith("rank "):
            row["expand"] = True
            refill.append({"identity": row["identity"], "key": row["key"],
                           "doi": row["doi"], "source": row["source"],
                           "title": row["title"], "year": row["year"],
                           "admit": False, "expand": True})
    for row in pending:
        item = row.pop("item")
        status = ""
        try:
            if row["admit"]:
                fresh += 1
                w.admitted_total += 1
                # Admitted here, expanded by a later hop of THIS run; a kill before
                # that hop leaves it unexpanded in `seen`, which resume picks up.
                w.frontier.append({"identity": row["identity"], "key": row["key"],
                                   "doi": row["doi"], "source": row["source"],
                                   "title": row["title"], "year": row["year"]})
                w.collected.update(str(work) for work in row["referenced_works"])
                w.cited.update(scoring.bare(work) for work in row["referenced_works"])
                w.best_evidence = max(w.best_evidence, float(row["evidence"]))
                if stop:
                    status = ""  # admitted, copy not tried: the resume lands it
                elif w.counters["publisher"] > 0:
                    w.counters["publisher"] -= 1
                    try:
                        status = _download_kept(item, w.deps, w.survey_project,
                                                w.session_was_alive)
                    except SystemExit:
                        status = "error:interrupted"
                        struck, stop = True, "interrupted"
                else:
                    status = "unavailable"
                w.landed_total += status in ("ok", "cookie")
                w.landed[row["identity"]] = status
                _write_meta(w.survey_project, item, status)
            project.append_seen(w.survey_project, {**row, "download": status})
            w.emit("candidate", hop=hop, key=row["key"], doi=row["doi"],
                   title=row["title"], year=row["year"], source=row["source"],
                   score=row["score"], admit=row["admit"], reason=row["reason"])
            if row["admit"]:
                w.emit("admit", hop=hop, identity=row["identity"], key=row["key"],
                       score=row["score"])
                w.emit("download", hop=hop, identity=row["identity"],
                       key=row["key"], status=status)
        except SystemExit:
            # Same as on the seed path: a strike can land in the record, after the
            # wait. The walk ends as interrupted rather than unwinding mid-hop.
            struck, stop = True, "interrupted"
    w.frontier.extend(refill)
    return stop, struck, fresh


def _record_stop(w: _Walk, stop: str) -> None:
    """Write the stop event: why the walk ended, and how much it left behind."""
    w.emit("stop", reason=stop, admitted=w.admitted_total, frontier=len(w.frontier),
           best_evidence=round(w.best_evidence, 3),
           floor=float(w.survey_project.floor if w.survey_project.floor is not None
                       else project.DEFAULT_FLOOR))


def run_loop(survey_project: project.Project, deps: Deps) -> dict:
    """Walk the graph hop by hop from the last checkpoint; returns ``{"stop", "admitted"}``.

    Stop reasons: ``saturated`` (the level's dry streak spent with nothing above the floor
    found, or nothing left to expand — the normal ending), ``budget`` (the discovery source's
    envelope is spent), ``max_hops``, ``stopped`` (a ``$.stop`` sentinel written by
    ``survey stop``) and ``interrupted`` (SIGINT, state left resumable).

    "Dry" is counted on evidence, not on the score total: the total carries recency,
    classicness and type, so a famous recent work about something else could keep resetting a
    score-based streak while the walk learned nothing about the question — and an on-topic
    work that simply was not famous could fail to reset it. A hop is productive when anything
    cleared the floor (and entered the collection); the stop event records how much was left
    unexpanded and what the best evidence was, so "saturated" can be read rather than guessed.
    """
    trace = project.read_trace(survey_project)
    seen_rows = project.read_seen(survey_project)
    seen = {str(row.get("identity")) for row in seen_rows}
    frontier, _expanded = _frontier(seen_rows, trace)
    landed = _landed(seen_rows)
    collected = {str(work) for row in seen_rows if row.get("admit")
                 for work in row.get("referenced_works") or []}
    #: How many works already in the collection cite each work id. A direct citation from inside
    #: the set is the strongest local signal there is, stronger than a shared reference.
    cited: Counter[str] = Counter()
    for row in seen_rows:
        if row.get("admit"):
            cited.update(scoring.bare(work) for work in row.get("referenced_works") or [])
    envelope = effort.resolve(survey_project.effort)
    #: Every graph source is its own site with its own allowance: a fallback answering for a
    #: throttled first source must not be paid for out of that first source's budget.
    sites = list(dict.fromkeys(expansion._site(source) for source in deps.sources()))
    counters = {key: int(envelope[key]) for key in ("refs", "citing", "related")}
    counters.update({key: int(envelope[f"{key}_cap"]) for key in ("arxiv", "publisher")})
    counters.update({site: int(envelope["graph_cap"]) for site in sites})
    hop = sum(1 for event in trace if event.get("event") == "hop_end")
    best_evidence = max((float(row.get("evidence") or 0.0) for row in seen_rows
                         if row.get("admit")), default=0.0)
    interrupted: list[int] = []

    def emit(event: str, **fields) -> None:
        record = {"event": event, **fields}
        trace.append(record)  # scoring's sparsity reads it, so it must grow with the run
        project.append_trace(survey_project, record)
        if deps.stream is not None:
            print(survey_events.line(event, **fields), file=deps.stream)

    w = _Walk(survey_project=survey_project, deps=deps, emit=emit, trace=trace, seen=seen,
              frontier=frontier, landed=landed, collected=collected, cited=cited,
              counters=counters, sites=sites, envelope=envelope, best_evidence=best_evidence)

    def on_signal(signum, _frame) -> None:
        # The first strike only ends the hop (the state stays resumable). The second has to
        # unwind a stuck call, so the handler left behind is ours (see `_second_strike`).
        interrupted.append(signum)
        with contextlib.suppress(ValueError):
            signal.signal(signum, _second_strike(previous.get(signum)))

    previous: dict[int, Any] = {}
    for signum in (signal.SIGINT, signal.SIGTERM):
        with contextlib.suppress(ValueError):  # not the main thread: no handler to install
            previous[signum] = signal.signal(signum, on_signal)
    stop = ""
    struck = False  # the second strike raised: the run ends and the process exits 143
    emit("start", hop=hop, question=survey_project.question, effort=survey_project.effort)
    try:
        while not stop:
            sentinel = survey_project.root / STOP_NAME
            if sentinel.exists():
                with contextlib.suppress(OSError):
                    sentinel.unlink()
                stop = "stopped"
            elif interrupted:
                stop = "interrupted"
            elif hop >= int(envelope["max_hops"]):
                stop = "max_hops"
            elif all(counters.get(site, 0) <= 0 for site in sites):
                stop = "budget"
            elif not frontier or w.streak >= int(envelope["streak"]):
                stop = "saturated"
            if stop:
                break
            hop += 1
            charged = 0
            w.session_was_alive = deps.session_alive()
            stop = _gather_frontier(w, hop)
            if stop:
                struck = stop == "interrupted"
                break
            cache.reset_stats()
            batch, frontier = frontier[: int(envelope["frontier"])], frontier[int(envelope["frontier"]):]
            w.frontier = frontier
            (pending, expanded_now, abandoned_now, errored, charged_by, charged,
             struck_expand) = _expand_frontier(w, batch, hop)
            if struck_expand:
                struck, stop = True, "interrupted"
            stop_admit, struck_admit, fresh = _admit(w, pending, hop, stop)
            struck = struck or struck_admit
            stop = stop or stop_admit
            hits_by = cache.stats()["by"]
            # A cached answer costs no request, so it refunds its charge — never more than the
            # site was actually charged, or the quota would drift above its cap on a hot cache.
            refund = hits = 0
            for site, spent in charged_by.items():
                back = min(int((hits_by.get(site) or {}).get("hits", 0)), spent)
                hits += int((hits_by.get(site) or {}).get("hits", 0))
                counters[site] = int(counters.get(site, 0)) + back
                refund += back
            # A hop whose expansions errored (a 429 burst, an unreadable answer) found nothing
            # because it could not look, not because there was nothing: it must not spend the
            # saturation streak, or two rate-limited hops end a run that never got started.
            # Nothing clearing the floor is what a dry hop means; the score total does not get
            # a vote (see the docstring).
            if fresh:
                w.streak = 0
            elif not errored:
                w.streak += 1
            emit("hop_end", hop=hop, new=fresh, expanded=expanded_now, abandoned=abandoned_now,
                 hits=hits, charged=charged, refund=refund, errored=errored,
                 best_evidence=round(w.best_evidence, 3),
                 remaining={**{site: counters.get(site, 0) for site in sites},
                            **{key: counters[key] for key in ("arxiv", "publisher")}})
            project.save(survey_project)
        _record_stop(w, stop)
        if struck:
            # Re-raised, not swallowed: a killed job is exit 143 to its scheduler, and the
            # `finally` below still puts the signal handlers back.
            raise SystemExit(128 + (interrupted[-1] if interrupted else signal.SIGTERM))
        return {"stop": stop, "admitted": w.admitted_total, "landed": w.landed_total,
                "frontier": len(w.frontier), "best_evidence": round(w.best_evidence, 3)}
    finally:
        for signum, handler in previous.items():
            with contextlib.suppress(ValueError):
                signal.signal(signum, handler)

