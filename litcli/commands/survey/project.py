"""Project addressing, the lock/stop names and the legacy floor for ``litcli survey``."""
from __future__ import annotations

import sys
from pathlib import Path

from ... import (
    paths,
    project,  # the store module, `litcli.project`, not this one
)
from ...errors import BadInput

#: The lock and stop files inside a project directory (``$`` sorts after the data files).
LOCK_NAME = "$.lock"
STOP_NAME = "$.stop"


def _project_dir(name: str, root: str | None) -> Path:
    """An existing path as given; otherwise a project name under the root."""
    path = Path(name).expanduser()
    if path.is_dir():
        return path
    return (Path(root).expanduser() if root else paths.project_root()) / name


def _load_or_report(args) -> tuple[project.Project | None, int]:
    """The project, or ``(None, 2)`` with the reason already on stderr."""
    try:
        return project.load(_project_dir(args.project, getattr(args, "root", None))), 0
    except BadInput as e:
        print(f"[error] {e}", file=sys.stderr)
        return None, 2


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

