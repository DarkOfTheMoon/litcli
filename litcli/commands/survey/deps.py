"""What one run is wired with: the sources, the sessions and the caps."""
from __future__ import annotations

import os
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from ... import expansion, fulltext, project, unpaywall
from ...backends._entitled import EntitledBackend
from ...backends.base import GraphSource
from ...backends.http import RETRY_CODES
from ...browser import PlaywrightError, session_from_config
from ...browser_broker import ProfileBusy
from ...config import get_all_backends
from ...errors import BadInput, BotWall, LitcliError, Unavailable
from ...transport import HttpError
from ..keys import graph_sources

#: Candidates the opening search may supply when the user named no seeds.
OPENING_SEEDS = 3
#: Rows per source a second opening pass reads when the first came back off the question.
OPENING_RETRY = 10


@dataclass
class Deps:
    """What the loop touches outside its checkpoint, injected so a test needs no network.

    ``resolve`` is the fulltext chain already bound to the config; ``publishers`` are the
    session-carrying backends it may need bytes from; ``session_alive`` answers whether the
    shared browser session still lives (the loop checks it at a hop's start and again at each
    download, so a session that dies mid-hop is caught and that download takes the cookie path).
    ``stream`` is where JSONL events go (``None`` keeps the loop silent for tests).
    """

    backend: Any
    resolve: Callable[[str], dict]
    #: Graph sources in preference order. ``expand`` walks the axes over all of them; ``backend``
    #: stays the OpenAlex one (or None) for the id lookups only it can answer.
    graph: list[GraphSource] = field(default_factory=list)
    #: ``name -> backend`` for stamping a candidate with the source that actually yielded it.
    by_name: dict[str, Any] = field(default_factory=dict)
    publishers: dict = field(default_factory=dict)
    session_alive: Callable[[], bool] = lambda: True
    browser_fetch: Callable[[str], bytes] | None = None
    close: Callable[[], None] = lambda: None
    stream: Any = None

    def sources(self) -> list[GraphSource]:
        """The graph sources to walk (the single ``backend`` when a test built one directly)."""
        if self.graph:
            return list(self.graph)
        return [self.backend] if self.backend is not None else []


def deps_from_config(cfg: dict, survey_project: project.Project) -> Deps:
    """The real dependencies: configured backends, the fulltext chain, the live session."""
    backends = get_all_backends(cfg)
    graph = graph_sources(cfg, backends)
    # An unconfigured openalex is still added by `keys` as a keyless fallback; the OA lookup
    # and the fulltext chain hang off this, so it must be that instance rather than nothing.
    backend = backends.get("openalex") or next((s for s in graph if s.name == "openalex"), None)
    if not graph:
        raise BadInput("a survey walks the citation graph and no source supplies one; enable "
                       "[backends.openalex], [backends.semanticscholar], [backends.opencitations],"
                       " [backends.crossref] or [backends.europepmc]")
    publishers = {name: b for name, b in backends.items() if isinstance(b, EntitledBackend)}
    session = next((b.session for b in publishers.values() if b.session is not None), None)
    if session is None:
        # The browser is what gets past a gated OA link, and that has nothing to do with a
        # subscription: with `[browser] enabled` the survey carries one even when no publisher
        # is configured. `session_from_config` answers None when the section is off.
        session = session_from_config(cfg)
    email = ((cfg.get("unpaywall") or {}).get("email") or os.environ.get("UNPAYWALL_EMAIL")
             or unpaywall.DEFAULT_EMAIL)

    def resolve(doi: str) -> dict:
        return fulltext.resolve_fulltext(doi, email, backends=backends, openalex_backend=backend,
                                         europepmc_backend=backends.get("europepmc"),
                                         zenodo_backend=backends.get("zenodo"),
                                         publishers=publishers,
                                         scihub_backend=backends.get("scihub"))

    return Deps(backend=backend, resolve=resolve, publishers=publishers,
                graph=graph, by_name={b.name: b for b in graph},
                session_alive=_session_alive(session) if session is not None else (lambda: True),
                browser_fetch=session.download if session is not None else None,
                # `terminate(force=False)`, not `close`: a run that started a browser has to
                # stop it, or every run of many leaves one behind — but gently, so a fetch
                # still holding a lease in another process keeps its browser.
                close=(lambda: session.terminate(force=False)) if session is not None
                else (lambda: None))


def _session_alive(session) -> Callable[[], bool]:
    """``session.alive``, starting the browser once if it is not up yet.

    Nothing has started it for a survey (``fetch`` does that itself), and a session that was
    never started cannot answer, so the first check is also the launch.
    """
    noted: list[bool] = []

    def alive() -> bool:
        if session.alive():
            return True
        try:
            session.start()
        except ProfileBusy as e:
            # The profile is held by a visible browser the user has to deal with: every copy
            # takes the cookie path, and the check runs at every hop, so say it once.
            if not noted:
                noted.append(True)
                print(f"[warn] [browser] {e}", file=sys.stderr)
            return False
        except (LitcliError, OSError, RuntimeError, PlaywrightError):
            # Playwright's own Error is none of the above (it comes from the driver, not the
            # machine), and it is exactly what a second engine start raises: a browser that
            # cannot come up costs that copy the cookie path, not the walk.
            return False
        return True
    return alive


def _detach_sessions(publishers: dict) -> None:
    """Drop the dead session from every publisher so this download takes the cookie path."""
    for backend in publishers.values():
        backend.session = None


def _askable(item, sources) -> bool:
    """Whether some source declares an axis and has a spelling for ``item`` at all.

    A row no source can address (a Crossref reference that kept its text as the key) can never
    be expanded; putting it back on the frontier every hop would only churn.
    """
    for source in sources:
        if not getattr(source, "capabilities", frozenset()) & set(expansion.AXES):
            continue
        if expansion.target_for(source, item):
            return True
    return False


def _again_later(exc: BaseException) -> bool:
    """Whether the failure says "not now" rather than "not this one".

    A 429 burst or an unreachable host is the source's mood and the row deserves every retry
    the envelope allows; a 404 (or an answer that is not JSON at all) is the row itself, and one
    retry is the whole of what another hop can learn about it. The status is read first:
    ``HttpError`` is itself an :class:`Unavailable`, so a plain ``isinstance`` would call its
    404 "not now" and retry a dead work every hop to `max_hops`.
    """
    if isinstance(exc, HttpError):
        return exc.status in RETRY_CODES
    # A bot wall is a challenge page: the most retryable failure there is, not the row's.
    return isinstance(exc, (Unavailable, BotWall))

