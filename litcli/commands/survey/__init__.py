"""``litcli survey new|run|status|stop`` — the survey lifecycle.

``new`` is the only command that sets constraints; it writes the project and its seeds and
hands back nothing but the project's name, so a caller (an agent) gets an address, not a
report. Without ``--seed`` it runs one opening search and takes the first candidates as the
initial cluster; an opening search that finds nothing is an error rather than an empty survey,
because a survey with no seed has nowhere to walk from.

``run`` walks the graph one hop at a time. The frontier is rebuilt from ``trace.jsonl`` on
every start — admitted works whose hop never ended — so a run killed halfway is resumed by
the same command without expanding anything twice. Every step is written to the trace before
the next begins, so the checkpoint is never ahead of the work.
"""

from __future__ import annotations

import argparse  # noqa: F401
import contextlib  # noqa: F401
import json  # noqa: F401
import os  # noqa: F401
import signal  # noqa: F401
import sys  # noqa: F401
from collections import Counter  # noqa: F401
from collections.abc import Callable  # noqa: F401
from dataclasses import dataclass, field  # noqa: F401
from pathlib import Path  # noqa: F401
from typing import Any  # noqa: F401

from ... import (
    cache as cache,
    effort as effort,
    expansion as expansion,
    fulltext as fulltext,
    paths as paths,
    scoring as scoring,
    survey_events as survey_events,
    unpaywall as unpaywall,
)
from ...admission import decide as decide, rank as rank
from ...aggregate import identity as identity
from ...backends._entitled import EntitledBackend as EntitledBackend
from ...backends.base import GraphSource as GraphSource
from ...backends.http import RETRY_CODES as RETRY_CODES
from ...browser import (
    PlaywrightError as PlaywrightError,
    PlaywrightTimeoutError as PlaywrightTimeoutError,
    session_from_config as session_from_config,
)
from ...browser_broker import ProfileBusy as ProfileBusy
from ...config import get_all_backends as get_all_backends
from ...errors import BadInput as BadInput, BotWall as BotWall, LitcliError as LitcliError, Unavailable as Unavailable
from ...models import AcademicItem as AcademicItem
from ...pdf import download as download_bytes  # noqa: F401
from ...provenance import stamp as stamp
from ...ranking import overlap as overlap, relevance as relevance
from ...transport import HttpError as HttpError
from ..keys import graph_sources as graph_sources
from . import cmd as cmd, loop as loop, report as report, walk as walk
from .cmd import (
    OPENING_RETRY as OPENING_RETRY,
    OPENING_SEEDS as OPENING_SEEDS,
    _addressable as _addressable,
    _bare_id as _bare_id,
    _expandable as _expandable,
    _graph_id as _graph_id,
    _graph_id_of as _graph_id_of,
    _off_question as _off_question,
    _opening_seeds as _opening_seeds,
    _refuse_weak_seeds as _refuse_weak_seeds,
    _resolvable_seeds as _resolvable_seeds,
    _seed_identity as _seed_identity,
    _seed_row as _seed_row,
    _split_year as _split_year,
    _unprefixed as _unprefixed,
    _warn_weak_seeds as _warn_weak_seeds,
    add_new_parser as add_new_parser,
    add_run_parser as add_run_parser,
    add_stop_parser as add_stop_parser,
    cmd_survey_new as cmd_survey_new,
    cmd_survey_run as cmd_survey_run,
    cmd_survey_stop as cmd_survey_stop,
)
from .loop import _raiser as _raiser, _second_strike as _second_strike, _Walk as _Walk, run_loop as run_loop

#: The store module (``litcli.project``), the meaning ``survey.project`` always had — this line
#: overwrites the attribute the import system put on the package for the submodule of the same
#: name. So ``survey.project``, and even ``import litcli.commands.survey.project as sp`` (which
#: reads the attribute), give the store module; only a ``from ...survey.project import name``
#: (or ``importlib``) reaches the submodule itself.
from .project import (
    LOCK_NAME as LOCK_NAME,
    STOP_NAME as STOP_NAME,
    _load_or_report as _load_or_report,
    _project_dir as _project_dir,
    project as project,
    settle_legacy_floor as settle_legacy_floor,
)
from .report import (
    WHY_ROWS as WHY_ROWS,
    _print_why as _print_why,
    _seed_report as _seed_report,
    add_status_parser as add_status_parser,
    cmd_survey_status as cmd_survey_status,
)
from .walk import (
    Deps as Deps,
    _again_later as _again_later,
    _askable as _askable,
    _consumed as _consumed,
    _detach_sessions as _detach_sessions,
    _download as _download,
    _download_kept as _download_kept,
    _fetch_info as _fetch_info,
    _frontier as _frontier,
    _land as _land,
    _landed as _landed,
    _oa_links as _oa_links,
    _row_item as _row_item,
    _session_alive as _session_alive,
    _write_file as _write_file,
    _write_meta as _write_meta,
    deps_from_config as deps_from_config,
)
