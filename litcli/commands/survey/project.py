"""Project addressing, the lock/stop names and the legacy floor for ``litcli survey``."""
from __future__ import annotations

import sys
from pathlib import Path

from ... import (
    paths,
    project,  # the store module, `litcli.project`, not this one
)
from ...errors import BadInput
from ...models import AcademicItem

#: The lock and stop files inside a project directory (``$`` sorts after the data files).
LOCK_NAME = "$.lock"
STOP_NAME = "$.stop"


def _project_dir(name: str, root: str | None) -> Path:
    """An existing path as given; otherwise a project name under the root."""
    path = Path(name).expanduser()
    if path.is_dir():
        return path
    return (Path(root).expanduser() if root else paths.project_root()) / name



def settle_legacy_floor(survey_project: project.Project) -> None:
    """Warn once about a stored score floor and rewrite the file onto the evidence floor.

    Called after the lock, not before: a run that then refused would otherwise have warned and
    rewritten the file under the process that owns it. Written here rather than in `load`, which
    status and stop call too: only a walk owns the file. One save and the warning is gone, so it
    is said exactly once.
    """
    if not survey_project.legacy_floor:
        return
    print(f"[warn] this project stored its floor as `{survey_project.legacy_floor} = ...` in "
          f"score units; it now runs on an evidence floor of {survey_project.floor:g} "
          "and the file is rewritten to say so", file=sys.stderr)
    survey_project.legacy_floor = None
    project.save(survey_project)


def _load_or_report(args) -> tuple[project.Project | None, int]:
    """The project, or ``(None, 2)`` with the reason already on stderr."""
    try:
        return project.load(_project_dir(args.project, getattr(args, "root", None))), 0
    except BadInput as e:
        print(f"[error] {e}", file=sys.stderr)
        return None, 2


def _row_item(row: dict) -> AcademicItem:
    """The item a checkpoint row stands for (what an expansion or a download works on).

    A DOI is read back from the key when the row predates the ``doi`` field: projects made
    before it was recorded carry their DOI there, and only there.
    """
    key = str(row.get("key") or "")
    doi = str(row.get("doi") or (key if key.startswith("10.") else ""))
    return AcademicItem(source=str(row.get("source") or "openalex"), key=key, doi=doi,
                        title=str(row.get("title") or ""), year=row.get("year"),
                        extra={"seed": row.get("seed")})


def _landed(seen_rows: list[dict]) -> dict[str, str]:
    """``identity`` -> the download outcome already recorded for it, per admitted row."""
    return {str(row.get("identity")): str(row.get("download")) for row in seen_rows
            if row.get("admit") and row.get("download")}


def _consumed(trace: list[dict]) -> set[str]:
    """Identities a hop has taken off the frontier for good.

    An ``error`` event speaks for its own hop: an identity that hop lists in ``expanded`` but
    also errors on was not really expanded, and the next run has to try it again (a 429 burst
    used to be written down as an expansion, so those traces stop on `saturated` at hop 0 with
    no request at all). Tracing that is what makes an old project resumable without hand edits.
    ``abandoned`` is the deliberate opposite: a row retried once and written off for good.
    """
    errored = {(str(e.get("identity")), e.get("hop"))
               for e in trace if e.get("event") == "error"}
    done = {str(w) for e in trace if e.get("event") == "hop_end"
            for w in e.get("abandoned") or []}
    done.update(str(w) for e in trace if e.get("event") == "hop_end"
                for w in e.get("expanded") or [] if (str(w), e.get("hop")) not in errored)
    return done


def _frontier(seen_rows: list[dict], trace: list[dict]) -> tuple[list[dict], set[str]]:
    """Works never expanded that the walk may still look from, one row per identity, and
    everything already consumed.

    Two kinds of row earn a place: an admitted work (it enters the collection, and its
    bibliography is where the walk goes next) and a row the cap demoted although it cleared the
    floor (it is out of the collection, but it is on the question and still worth looking
    from — see the ``expand`` mark below). A row refused *below* the floor stays out of both.
    Letting only admitted rows feed the frontier is what used to drain it: ``admit`` is below
    ``frontier`` at every level, so a hop handed out fewer rows than it took and the walk
    "saturated" after a handful of works on a question with plenty more.

    An identity gets several admitted rows over its life — the download pass writes the row
    back to record the copy — so the first row is kept and the rest are the same work. Handing
    one work to a hop twice reads its whole bibliography twice.
    """
    expanded = _consumed(trace)
    rows: dict[str, dict] = {}
    for row in seen_rows:
        identity_now = str(row.get("identity"))
        if (row.get("admit") or row.get("expand")) and identity_now not in expanded:
            rows.setdefault(identity_now, row)
    return list(rows.values()), expanded
