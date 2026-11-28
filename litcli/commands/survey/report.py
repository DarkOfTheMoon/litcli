"""``litcli survey status`` and the audit view behind its ``--why``."""
from __future__ import annotations

import argparse
import json

from ... import effort, expansion, project
from ...models import AcademicItem
from ...ranking import overlap
from ..keys import graph_sources
from .project import LOCK_NAME, _load_or_report


def add_status_parser(p: argparse.ArgumentParser) -> None:
    """Register the arguments of ``survey status`` (also used by its tests)."""
    p.add_argument("project", help="project directory, or a name under the project root")
    p.add_argument("--root", default=None, help="project root (default: the user data dir)")
    p.add_argument("--why", action="store_true",
                   help="print the seeds and the last hop's candidates with their evidence, "
                        "as text instead of JSON")



def cmd_survey_status(cfg, args) -> int:
    """Report one project as JSON: question, status, hops, admitted, last stop, remaining."""
    survey_project, code = _load_or_report(args)
    if survey_project is None:
        return code
    trace = project.read_trace(survey_project)
    seen = project.read_seen(survey_project)
    envelope = effort.resolve(survey_project.effort)
    remaining = {key: int(envelope[f"{key}_cap"]) for key in ("arxiv", "publisher")}
    remaining.update({expansion._site(source): int(envelope["graph_cap"])
                      for source in graph_sources(cfg)})
    for event in reversed(trace):
        if event.get("event") == "hop_end" and isinstance(event.get("remaining"), dict):
            remaining.update({k: int(v) for k, v in event["remaining"].items()})
            break
    # The stop event says why the walk ended *and* how much it left behind: a run that stopped
    # because the pool dried up reads differently from one that stopped with work still queued.
    last_stop_event = next((e for e in reversed(trace) if e.get("event") == "stop"), {})
    last_stop = str(last_stop_event.get("reason") or "")
    seeds = _seed_report(survey_project, seen)
    report = {"question": survey_project.question, "status": survey_project.status,
              "floor": survey_project.floor,
              # Where the floor came from when the file still says `threshold`: the number is
              # the migration's, not the author's.
              "floor_legacy": survey_project.legacy_floor, "seeds": seeds,
              "effort": survey_project.effort,
              "hops": sum(1 for e in trace if e.get("event") == "hop_end"),
              "admitted": sum(1 for row in seen if row.get("admit")),
              "last_stop": last_stop, "remaining": remaining,
              "last_stop_frontier": last_stop_event.get("frontier"),
              "last_stop_evidence": last_stop_event.get("best_evidence"),
              "corpus": len(list((survey_project.root / "corpus").glob("*")))
              if (survey_project.root / "corpus").is_dir() else 0,
              "running": (survey_project.root / LOCK_NAME).exists()}
    if getattr(args, "why", False):
        _print_why(survey_project, seen, seeds, last_stop_event, trace)
    else:
        print(json.dumps(report, ensure_ascii=False))
    return 0


#: Rows ``status --why`` shows of the last hop, best evidence first.
WHY_ROWS = 20


def _seed_report(survey_project: project.Project, seen: list[dict]) -> list[dict]:
    """Every seed with how much of the question it carries.

    Seeds skip the year filter and the floor and the whole walk grows from their references,
    so "are the seeds on the question" is the first thing a reader auditing a run needs.
    """
    # The project stores the id the walk uses and the row's `key` is that same value, so they
    # are compared as they stand: `scoring.bare` keeps only the last path segment, and two
    # DOIs that share their tail would read each other's title and coverage.
    by_key = {str(row.get("key") or ""): row for row in seen if row.get("reason") == "seed"}
    out = []
    for seed in survey_project.seeds:
        row = by_key.get(str(seed), {})
        title = str(row.get("title") or "")
        # The row's identity, not the walk id: that is what `seen.jsonl` carries, so a consumer
        # can join the two. With no title there is nothing to score and 0.00 would read as "off
        # the question" when the truth is that nothing is known.
        cover = (overlap(AcademicItem(source="", key=str(seed), title=title),
                         survey_project.question) if title else None)
        out.append({"identity": str(row.get("identity") or seed), "key": str(seed),
                    "title": title, "cover": None if cover is None else round(cover, 3),
                    "weak": cover is not None and cover < survey_project.floor})
    return out


def _print_why(survey_project: project.Project, seen: list[dict], seeds: list[dict],
               last_stop: dict, trace: list[dict]) -> None:
    """The audit view: why the seeds are what they are, how the walk ended, its last hop."""
    print(f"question: {survey_project.question}")
    migrated = (f"   (migrated from `{survey_project.legacy_floor}`, a score floor — not this "
                "scale)" if survey_project.legacy_floor else "")
    print(f"floor: {survey_project.floor:g}{migrated}   effort: {survey_project.effort}")
    if last_stop:
        left = last_stop.get("frontier")
        left = "?" if left is None else left
        print(f"stop: {last_stop.get('reason')}   unexpanded: {left}   "
              f"best evidence: {last_stop.get('best_evidence')}")
    print(f"seeds: {len(seeds)} (weak: {sum(1 for row in seeds if row['weak'])})")
    for seed in seeds:
        if seed["cover"] is None:  # no title to judge (a lookup that failed): unknown, not weak
            mark, cover = "?   ", "   ?"
        else:
            mark, cover = ("weak" if seed["weak"] else "ok  "), f"{seed['cover']:.2f}"
        print(f"  {mark} {cover}  {seed['identity']}  {seed['title']}")
    # The last hop is the trace's: a barren hop judges nothing, so the highest hop among the
    # rows is not the last one. A row can carry the newest hop number when an interrupted hop
    # never reached its `hop_end`, hence the comparison with both sides.
    hop = max([int(event.get("hop") or 0) for event in trace if event.get("event") == "hop_end"]
              + [int(row.get("hop") or 0) for row in seen] + [0])
    if hop == 0:  # only the seeds so far, and a seed is never scored
        print("hop 0: the seeds only, nothing has been judged yet")
        return
    rows = [row for row in seen if int(row.get("hop") or 0) == hop]
    if not rows:
        print(f"hop {hop}: no candidate was judged")
        return
    rows.sort(key=lambda row: -float(row.get("evidence") or 0.0))
    print(f"hop {hop}: {len(rows)} judged, {sum(1 for row in rows if row.get('admit'))} admitted")
    for row in rows[:WHY_ROWS]:
        # `expand` is the cap's near miss: on the question, out of the collection, still walked.
        mark = "admit " if row.get("admit") else ("expand" if row.get("expand") else "refuse")
        print(f"  {mark} {float(row.get('evidence') or 0.0):.2f}  {row.get('reason')}")
        print(f"         {row.get('title') or row.get('identity')}")
    if len(rows) > WHY_ROWS:
        print(f"  … {len(rows) - WHY_ROWS} more not shown (all of them are in seen.jsonl)")
