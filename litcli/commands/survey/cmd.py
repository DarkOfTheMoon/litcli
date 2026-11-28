"""The ``survey new|run|status|stop`` parsers and command bodies.

Split by command family: ``new``'s seed naming, ``run``, and ``stop`` sit here; the walk is
`loop`, the status view is `report`.
"""
from __future__ import annotations

import argparse
import contextlib
import os
import sys
from pathlib import Path

from ... import effort, expansion, paths, project, scoring, survey_events
from ...aggregate import identity
from ...config import get_all_backends
from ...errors import BadInput
from ...models import AcademicItem
from ...provenance import stamp
from ...ranking import overlap, relevance
from ..keys import graph_sources
from .deps import deps_from_config
from .loop import run_loop
from .project import LOCK_NAME, STOP_NAME, _load_or_report, _project_dir, settle_legacy_floor

#: Candidates the opening search may supply when the user named no seeds.
OPENING_SEEDS = 3
#: Rows per source a second opening pass reads when the first came back off the question.
OPENING_RETRY = 10


def add_new_parser(p: argparse.ArgumentParser) -> None:
    """Register the arguments of ``survey new`` (also used by its tests)."""
    p.add_argument("question", nargs="+", help="the survey question (quote it or not)")
    p.add_argument("--seed", action="append", default=[], metavar="DOI|TITLE",
                   help="a work to start from, repeatable (a DOI, an id, or a title; "
                        "default: one opening search)")
    p.add_argument("--year", default="", help="year window A-B (A- and -B also accepted)")
    p.add_argument("--type", action="append", default=[],
                   help="prefer this OpenAlex article type, repeatable (weight 2.0)")
    p.add_argument("--container", default="", help="require this journal/conference substring")
    p.add_argument("--floor", type=float, default=None,
                   help="evidence floor a candidate needs, 0..1 (default "
                        f"{project.DEFAULT_FLOOR}): two shared references, one citation from inside "
                        "the collection, or two halves of the question")
    p.add_argument("--effort", default=effort.DEFAULT,
                   choices=effort.LEVELS,
                   help=f"how wide to walk (default {effort.DEFAULT})")
    p.add_argument("--root", default=None, help="project root (default: the user data dir)")


def _split_year(text: str) -> tuple[str, str]:
    """``"2019-2024"`` -> both ends; ``"2019-"`` / ``"-2024"`` -> one end."""
    left, sep, right = (text or "").partition("-")
    if not sep:
        return left.strip(), ""
    return left.strip(), right.strip()


def _seed_identity(seed: str) -> str:
    """The identity a user-supplied seed is recorded under (a DOI unless it says otherwise)."""
    if seed.startswith(("doi:", "isbn:", "title:")):
        return seed
    return "doi:" + seed if seed.startswith(("10.", "https://doi.org/")) else "title:" + seed


def _opening_seeds(cfg: dict, question: str,
                   limit: int = OPENING_SEEDS) -> list[AcademicItem]:
    """Ask every source once and keep the closest titles, deduplicated.

    Stopping at the first source with enough hits let that one source's own order decide the
    whole walk (a live run followed lattice-Boltzmann work on a reduced-order-model question
    because an earlier source answered first); the sources are merged and ranked by the same
    relevance ``search`` uses instead. ``limit`` is how deep each source is read: the second,
    wider opening pass uses it to look past a weak top.
    """
    found: list[AcademicItem] = []
    for name, backend in get_all_backends(cfg, corpora=True).items():
        try:
            found.extend(stamp(backend.search(question, limit=limit), backend))
        except Exception as e:  # one dead source must not sink the opening
            print(f"[skipped] {name}: {e}", file=sys.stderr)
    seen: set[str] = set()
    unique = []
    for item in found:
        if identity(item) in seen:
            continue
        seen.add(identity(item))
        unique.append(item)
    unique.sort(key=lambda item: relevance(item, question))
    return unique[:limit]


def _expandable(key: str) -> bool:
    """A key the walk's ``/works/<id>`` accepts: an OpenAlex work id or a DOI."""
    return (key.startswith("W") and key[1:].isdigit()) or key.startswith("10.")


#: A work id without its URL or source prefix (``https://openalex.org/W1`` -> ``W1``). The
#: spelling has to match on both sides of every id comparison, and scoring already owns it.
_bare_id = scoring.bare


def _graph_id(item, backend) -> str:
    """The id a seed is walked by: its openalex work id, looked up when only a DOI is known.

    The seed-citer bonus compares a seed against ``referenced_works``, which are bare ``W…``
    ids, so a seed left as a DOI could never match. Where the id is already known it is used;
    where only a DOI is at hand one lookup fetches it, and a source that cannot answer leaves
    the spelling we have (a DOI still walks, as ``/works/doi:…``).
    """
    key = str(getattr(item, "key", item) or "").strip()
    known = str((getattr(item, "extra", None) or {}).get("openalex_id") or "")
    if known:
        return _bare_id(known)
    return _graph_id_of(_unprefixed(key), backend)


def _unprefixed(key: str) -> str:
    """A typed seed without its ``source:`` prefix or ``https://doi.org/`` wrapper."""
    key = key.strip()
    for prefix in ("openalex:", "doi:", "https://doi.org/", "title:"):
        if key.startswith(prefix):
            key = key[len(prefix):]
    return key


def _graph_id_of(key: str, backend) -> str:
    """``_graph_id`` for a bare spelling: a W id as is, a DOI through one lookup."""
    if key.startswith("W") and key[1:].isdigit():
        return key
    getter = getattr(backend, "get", None)
    if key.startswith("10.") and getter is not None:
        try:
            found = getter(key)
            return _bare_id(str(found.extra.get("openalex_id") or found.key or key))
        except Exception as e:  # a lookup is an improvement, never a requirement
            print(f"[skipped] {key}: {e}", file=sys.stderr)
    return key


def _seed_row(typed: str, backend) -> dict:
    """How a typed seed is recorded: the id it is walked by, plus what its download needs.

    A seed is admitted without ever being scored, and an admitted work is downloaded, so the
    row has to carry a DOI — which a ``W…`` typed seed only has after one lookup. The identity
    stays what the user typed.
    """
    key = _unprefixed(typed)
    #: A title is a spelling only a search can place: as typed it has no work id and no DOI,
    #: so the walk could never expand it and the audit would read it as off the question
    #: whatever it says. A space is what tells one from an id (an arXiv id has none).
    title_seed = " " in key
    row = {"identity": _seed_identity(typed), "admit": True, "reason": "seed", "seed": "flag",
           "key": key, "doi": key if key.startswith("10.") else "",
           "title": key if title_seed else "",
           "score": 0.0, "parts": {}, "download": ""}
    if title_seed:
        found = None
        if backend is not None:
            try:
                hits = backend.search(key, limit=1, filters={"title": key.replace('"', "")})
            except Exception as e:  # a lookup is an improvement, never a requirement
                print(f"[skipped] {key}: {e}", file=sys.stderr)
                hits = []
            found = hits[0] if hits else None
        if found is None:
            print(f"[skipped] {key}: no work found under this title; it stays as typed",
                  file=sys.stderr)
        else:
            row.update(key=_bare_id(str(found.extra.get("openalex_id") or found.key or key)),
                       doi=found.doi, title=found.title)
        return row
    getter = getattr(backend, "get", None)
    if getter is not None and (key.startswith("W") or key.startswith("10.")):
        found, error = None, None
        for _attempt in range(2):  # a burst 429 here would cost the seed its work id
            try:
                found = getter(key)
                break
            except Exception as e:
                error = e
        if found is None:  # the walk can still go ahead on the bare id
            print(f"[skipped] {key}: {error}", file=sys.stderr)
        else:
            row.update(key=_bare_id(str(found.extra.get("openalex_id") or found.key or key)),
                       doi=found.doi, title=found.title)
    return row


def _addressable(item: AcademicItem, sources) -> bool:
    """Whether some graph source can be asked about ``item`` in the spelling it has."""
    return any(expansion.target_for(source, item) for source in sources)


def _resolvable_seeds(found: list[AcademicItem], cfg: dict) -> list[AcademicItem]:
    """The seeds the walk can actually place, dropping the ones no source can address.

    An opening search fans out over every source, and the walk asks each source in its own
    spelling — an OpenAlex W id, a DOI, an S2 paperId, a PMID. A seed spelled for any of them
    walks as it stands. One spelled for none of them (an arXiv id) is converted through a title
    lookup, which also brings the work id the seed-citer bonus needs; where that fails, only
    the sources that can still address the row keep it. A seed that stays unplaceable costs a
    note here, not a dead project later.
    """
    backend = get_all_backends(cfg).get("openalex")
    if backend is None:
        return found
    sources = graph_sources(cfg)
    kept: list[AcademicItem] = []
    for item in found:
        if _expandable(str(item.key)):  # already a work id or a DOI: nothing to convert
            kept.append(item)
            continue
        hits = []
        if item.title:
            try:
                hits = backend.search(item.title, limit=1,
                                      filters={"title": str(item.title).replace('"', "")})
            except Exception as e:  # one unplaceable seed must not sink the opening
                print(f"[skipped] {item.key}: {e}", file=sys.stderr)
        if hits:
            kept.append(stamp([hits[0]], backend)[0])
        elif _addressable(item, sources):
            kept.append(item)
        elif not item.title:  # a title lookup needs a title
            print(f"[skipped] {item.key}: no title to look it up by", file=sys.stderr)
        else:
            print(f"[skipped] {item.key}: not in openalex under its title, and no source can "
                  "address it", file=sys.stderr)
    return kept


def cmd_survey_new(cfg, args) -> int:
    """Create the project, record its seeds, print its directory name."""
    question = " ".join(args.question).strip()
    if not question:
        raise BadInput("a survey needs a question")
    if args.floor is not None and not 0.0 <= args.floor <= 1.0:
        raise BadInput(f"--floor {args.floor:g} is outside the 0..1 evidence scale "
                       "(it is not the old score total)")
    year_from, year_to = _split_year(args.year)
    fields = {
        "year_from": year_from,
        "year_to": year_to,
        "container": args.container or "",
        "type_weight": {kind: 2.0 for kind in args.type},
        "floor": args.floor if args.floor is not None else project.DEFAULT_FLOOR,
        "effort": args.effort,
    }
    typed = [s.strip() for s in args.seed if s.strip()]
    backend = get_all_backends(cfg).get("openalex")
    found: list[AcademicItem] = []
    flags: list[tuple[str, str]] = []  # (what the user typed, the id the graph walks)
    if typed:
        flags = [_seed_row(seed, backend) for seed in typed]
        seeds = [row["key"] for row in flags]
    else:
        found = _resolvable_seeds(_opening_seeds(cfg, question), cfg)
        if _off_question(found, question, fields["floor"]):
            # The top of an opening list can be off the question while rows a little further
            # down answer it; read deeper before settling on a neighbouring field.
            deeper = _resolvable_seeds(_opening_seeds(cfg, question, OPENING_RETRY), cfg)
            above = [item for item in deeper
                     if overlap(item, question) >= fields["floor"]]
            if above:
                found = above[:OPENING_SEEDS]
        if not found:
            print("[error] the opening search found nothing; pass --seed to start from a work "
                  "you already know", file=sys.stderr)
            return 2
        if _off_question(found, question, fields["floor"]):
            _refuse_weak_seeds(found)
            return 2
        # The work id, not the DOI: the graph hands references back as work ids, so a seed has
        # to be spelled the same way for the seed-citer bonus to ever match.
        seeds = [_graph_id(item, backend) for item in found]

    _warn_weak_seeds(found, [row["title"] for row in flags], question, fields["floor"])
    created = project.create(Path(args.root).expanduser() if args.root else paths.project_root(),
                             question, seeds=seeds, **fields)
    for item in found:
        record = {"identity": identity(item), "admit": True, "reason": "seed", "seed": "search",
                  "source": item.source, "key": _graph_id(item, backend), "title": item.title,
                  "doi": item.doi, "year": item.year,
                  "score": 0.0, "parts": {}}
        project.append_seen(created, record)
    for row in flags:
        project.append_seen(created, row)
    print(created.root.name)
    return 0


def _off_question(found: list[AcademicItem], question: str, floor: float) -> bool:
    """Whether no item carries the question up to the floor (nothing at all counts as weak)."""
    return max((overlap(item, question) for item in found), default=0.0) < floor


def _warn_weak_seeds(found: list[AcademicItem], typed_titles: list[str],
                     question: str, floor: float) -> None:
    """Say so when typed seeds carry nothing of the question.

    Seeds are the one class that skips both the year filter and the evidence floor, and the
    whole walk grows out of their references — three seeds off the question send every later
    hop into a neighbouring field, and nothing on the way says anything. Not an error when the
    caller chose them: a question may legitimately start from a broad classic.
    """
    judged = [overlap(item, question) for item in found]
    judged += [overlap(AcademicItem(source="", key="", title=title), question)
               for title in typed_titles if title]
    if not judged or max(judged) >= floor:
        return
    titles = [str(item.title or item.key) for item in found] + [t for t in typed_titles if t]
    print("[warn] no seed carries two parts of the question — the walk will probably stay in "
          "a neighbouring field; pass --seed or sharpen the question", file=sys.stderr)
    for title in titles[:OPENING_SEEDS]:
        print(f"[warn]   seed: {title}", file=sys.stderr)
    if len(titles) > OPENING_SEEDS:  # the list stops at three; say what it left out
        print(f"[warn]   … and {len(titles) - OPENING_SEEDS} more", file=sys.stderr)


def _refuse_weak_seeds(found: list[AcademicItem]) -> None:
    """Refuse an opening whose every candidate is off the question, naming them.

    The rows are what a caller can pass back as ``--seed``, so they are printed with their
    identifiers: without them the refusal only says "no".
    """
    print("[error] no candidate found carries the question — the walk would stay in a "
          "neighbouring field; pass --seed or sharpen the question", file=sys.stderr)
    for item in found:
        doi = f" (doi:{item.doi})" if item.doi else ""
        print(f"[error]   {item.title or item.key}{doi}", file=sys.stderr)


def add_run_parser(p: argparse.ArgumentParser) -> None:
    """Register the arguments of ``survey run`` (also used by its tests)."""
    p.add_argument("project", help="project directory, or a name under the project root")
    p.add_argument("--effort", default=None, choices=effort.LEVELS,
                   help="reset the effort level before walking")
    p.add_argument("--format", default="jsonl", choices=("jsonl", "md"),
                   help="stdout events as JSONL (default) or one markdown table per hop")
    p.add_argument("--root", default=None, help="project root (default: the user data dir)")

def cmd_survey_run(cfg, args) -> int:
    """Take the lock, walk until a stop reason, and render; 1 when no copy landed at all."""
    directory = _project_dir(args.project, getattr(args, "root", None))
    try:
        survey_project = project.load(directory)
    except BadInput as e:
        print(f"[error] {e}", file=sys.stderr)
        return 2
    if args.effort:
        survey_project.effort = args.effort
        project.save(survey_project)
    lock = survey_project.root / LOCK_NAME
    try:
        handle = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
    except FileExistsError:
        print(f"[error] {survey_project.root} is already being walked "
              f"(remove {LOCK_NAME} if it is not)", file=sys.stderr)
        return 2
    settle_legacy_floor(survey_project)
    deps = None
    try:
        with os.fdopen(handle, "w") as f:
            f.write(str(os.getpid()))
        try:
            deps = deps_from_config(cfg, survey_project)
        except BadInput as e:
            print(f"[error] {e}", file=sys.stderr)
            return 2
        deps.stream = sys.stdout if args.format == "jsonl" else None
        try:
            result = run_loop(survey_project, deps)
        except SystemExit:
            # A raised strike skips everything below the walk; the status is settled on the way
            # out, or the project keeps reading as one still being walked — and an md caller
            # still gets the hops that did happen.
            survey_project.status = "stopped"
            project.save(survey_project)
            if args.format == "md":
                sys.stdout.write(survey_events.render_md(project.read_trace(survey_project)))
            print("stop=interrupted", file=sys.stderr)
            raise
        if args.format == "md":
            sys.stdout.write(survey_events.render_md(project.read_trace(survey_project)))
        survey_project.status = "done" if result["stop"] == "saturated" else "stopped"
        project.save(survey_project)
        print(f"stop={result['stop']} admitted={result['admitted']} "
              f"unexpanded={result['frontier']} best_evidence={result['best_evidence']}",
              file=sys.stderr)
    finally:
        with contextlib.suppress(OSError):
            lock.unlink()
        if deps is not None:
            deps.close()  # the engine is per run; a detached browser stays up behind it
    # `landed`, not "corpus/ is non-empty": every admitted candidate writes a metadata sidecar
    # there before its download is tried, so the directory says nothing about copies.
    return 0 if result["landed"] else 1
def add_stop_parser(p: argparse.ArgumentParser) -> None:
    """Register the arguments of ``survey stop`` (also used by its tests)."""
    p.add_argument("project", help="project directory, or a name under the project root")
    p.add_argument("--root", default=None, help="project root (default: the user data dir)")

def cmd_survey_stop(cfg, args) -> int:
    """Write the stop sentinel; the loop reads it at its next hop boundary."""
    survey_project, code = _load_or_report(args)
    if survey_project is None:
        return code
    sentinel = survey_project.root / STOP_NAME
    if sentinel.exists():
        print(f"already stopped: {survey_project.root} (the sentinel is waiting to be read)",
              file=sys.stderr)
        return 0
    sentinel.write_text(str(os.getpid()) + "\n", encoding="utf-8")
    print(f"stop requested: {survey_project.root} — the walk ends at its next hop boundary")
    return 0
