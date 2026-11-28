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

from ... import cache as cache
from ... import effort as effort
from ... import expansion as expansion
from ... import fulltext as fulltext
from ... import paths as paths
from ... import scoring as scoring
from ... import survey_events as survey_events
from ... import unpaywall as unpaywall
from ...admission import decide as decide
from ...admission import rank as rank
from ...aggregate import identity as identity
from ...backends._entitled import EntitledBackend as EntitledBackend
from ...backends.base import GraphSource as GraphSource
from ...backends.http import RETRY_CODES as RETRY_CODES
from ...browser import PlaywrightError as PlaywrightError
from ...browser import PlaywrightTimeoutError as PlaywrightTimeoutError
from ...browser import session_from_config as session_from_config
from ...browser_broker import ProfileBusy as ProfileBusy
from ...config import get_all_backends as get_all_backends
from ...errors import BadInput as BadInput
from ...errors import BotWall as BotWall
from ...errors import LitcliError as LitcliError
from ...errors import Unavailable as Unavailable
from ...models import AcademicItem as AcademicItem
from ...pdf import download as download_bytes  # noqa: F401
from ...provenance import stamp as stamp
from ...ranking import overlap as overlap
from ...ranking import relevance as relevance
from ...transport import HttpError as HttpError
from ..keys import graph_sources as graph_sources
from . import cmd as cmd
from . import copy as copy
from . import deps as deps
from . import loop as loop
from . import report as report
from .cmd import OPENING_RETRY as OPENING_RETRY
from .cmd import OPENING_SEEDS as OPENING_SEEDS
from .cmd import _addressable as _addressable
from .cmd import _bare_id as _bare_id
from .cmd import _expandable as _expandable
from .cmd import _graph_id as _graph_id
from .cmd import _graph_id_of as _graph_id_of
from .cmd import _off_question as _off_question
from .cmd import _opening_seeds as _opening_seeds
from .cmd import _refuse_weak_seeds as _refuse_weak_seeds
from .cmd import _resolvable_seeds as _resolvable_seeds
from .cmd import _seed_identity as _seed_identity
from .cmd import _seed_row as _seed_row
from .cmd import _split_year as _split_year
from .cmd import _unprefixed as _unprefixed
from .cmd import _warn_weak_seeds as _warn_weak_seeds
from .cmd import add_new_parser as add_new_parser
from .cmd import add_run_parser as add_run_parser
from .cmd import add_stop_parser as add_stop_parser
from .cmd import cmd_survey_new as cmd_survey_new
from .cmd import cmd_survey_run as cmd_survey_run
from .cmd import cmd_survey_stop as cmd_survey_stop
from .copy import _download as _download
from .copy import _download_kept as _download_kept
from .copy import _fetch_info as _fetch_info
from .copy import _land as _land
from .copy import _oa_links as _oa_links
from .copy import _write_file as _write_file
from .copy import _write_meta as _write_meta
from .deps import Deps as Deps
from .deps import _again_later as _again_later
from .deps import _askable as _askable
from .deps import _detach_sessions as _detach_sessions
from .deps import _session_alive as _session_alive
from .deps import deps_from_config as deps_from_config
from .loop import _raiser as _raiser
from .loop import _second_strike as _second_strike
from .loop import _Walk as _Walk
from .loop import run_loop as run_loop

#: The store module (``litcli.project``), the meaning ``survey.project`` always had.
#: The submodule of the same name is reached as
#: ``from litcli.commands.survey.project import ...``.
from .project import LOCK_NAME as LOCK_NAME
from .project import STOP_NAME as STOP_NAME
from .project import _consumed as _consumed
from .project import _frontier as _frontier
from .project import _landed as _landed
from .project import _load_or_report as _load_or_report
from .project import _project_dir as _project_dir
from .project import _row_item as _row_item
from .project import project as project
from .project import settle_legacy_floor as settle_legacy_floor
from .report import WHY_ROWS as WHY_ROWS
from .report import _print_why as _print_why
from .report import _seed_report as _seed_report
from .report import add_status_parser as add_status_parser
from .report import cmd_survey_status as cmd_survey_status
