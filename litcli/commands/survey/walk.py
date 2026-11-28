"""How a DOI is landed, how a frontier is computed, and the deps one run is wired with.

The copy path, the session and cap wiring behind `Deps`, and the checkpoint rebuilders.
`loop` imports this, never the reverse.
"""
from __future__ import annotations

import json
import os
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ... import expansion, fulltext, paths, project, unpaywall
from ...aggregate import identity
from ...backends._entitled import EntitledBackend
from ...backends.base import GraphSource
from ...backends.http import RETRY_CODES
from ...browser import PlaywrightError, PlaywrightTimeoutError, session_from_config
from ...browser_broker import ProfileBusy
from ...config import get_all_backends
from ...errors import BadInput, BotWall, LitcliError, Unavailable
from ...models import AcademicItem
from ...pdf import download as download_bytes
from ...transport import HttpError
from ..keys import graph_sources


def _write_file(path: Path, data: bytes) -> None:
    """Write ``data`` through a sibling temp file: a kill never leaves half a file."""
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def _land(item: AcademicItem, deps: Deps, survey_project: project.Project) -> str:
    """Get the candidate's fulltext into ``corpus/``; returns ``ok`` or why there is no copy."""
    if not item.doi:
        return "no-doi"
    try:
        info = deps.resolve(item.doi)
    except (LitcliError, OSError, RuntimeError, PlaywrightTimeoutError):
        return "unavailable"
    if not info or not info.get("has_fulltext"):
        return "unavailable"
    raw = info.get("data")
    if raw is None:
        raw = _fetch_info(info, item.doi, deps)
    fmt = str(info.get("format") or "pdf")
    if not raw or (fmt == "pdf" and not bytes(raw).startswith(b"%PDF")):
        return "unavailable"
    _write_file(project.corpus_dir(survey_project) / paths.safe_filename(item.doi, fmt),
                bytes(raw))
    return "ok"


def _fetch_info(info: dict, doi: str, deps: Deps) -> bytes | None:
    """The bytes for a resolved answer, cheapest route first.

    Order: the publisher's own route (it can hand over an entitled copy), then each link it
    has — plain HTTP first (most OA hosts), the live session second (a gated link answers
    only a real browser). :func:`_oa_links` puts the work's own OA copies behind the answer
    the chain gave. Each attempt is tried on its own, so one failure falls through.
    """
    url = str(info.get("url") or "")
    publisher = deps.publishers.get(str(info.get("kind") or ""))
    if publisher is None:
        publisher = next((b for b in deps.publishers.values()
                          if getattr(b, "matches_url", None) and b.matches_url(url)), None)
    routes = []
    if publisher is not None:
        routes.append(lambda: publisher.get_attachment(doi))
    links = [url, *_oa_links(doi, deps)] if url else _oa_links(doi, deps)
    for link in filter(None, links):
        routes.append(lambda link=link: download_bytes(link))
        if deps.browser_fetch is not None:
            routes.append(lambda link=link: deps.browser_fetch(link))
    for route in routes:
        try:
            data = route()
        except (LitcliError, OSError, RuntimeError, PlaywrightTimeoutError):
            # A page that accepts the request and then never answers raises playwright's own
            # TimeoutError, which is not an OSError: caught here it costs the route, like the
            # rest, instead of unwinding the whole walk through `_land`.
            continue
        if data:
            return bytes(data)
    return None


def _oa_links(doi: str, deps: Deps) -> list[str]:
    """The work's own open-access links from the graph source, as a last resort.

    The chain can answer a DOI with a publisher url that only a browser gets past (Unpaywall
    hands out plenty of those on link.aps.org), and having answered, it never asks OpenAlex.
    The work's own OA locations — usually an arXiv copy — are still one lookup away.
    """
    getter = getattr(deps.backend, "get", None)
    if getter is None:
        return []
    try:
        return [str(link) for link in (getter(doi).attachments or [])]
    except (LitcliError, KeyError, ValueError, OSError, RuntimeError):
        return []


def _write_meta(survey_project: project.Project, item: AcademicItem, status: str) -> None:
    """Keep a metadata sidecar beside the copy — a missing copy must not lose the record."""
    record = {"identity": identity(item), "doi": item.doi, "key": item.key, "source": item.source,
              "title": item.title, "year": item.year, "access": getattr(item, "access", ""),
              "download": status}
    name = paths.safe_filename(item.doi or identity(item), "json")
    _write_file(project.corpus_dir(survey_project) / name,
                json.dumps(record, ensure_ascii=False).encode("utf-8"))


def _download(item: AcademicItem, deps: Deps, survey_project: project.Project,
              session_was_alive: bool) -> str:
    """Download one admitted candidate, retrying through the cookie path if the session died.

    The session is checked at the hop start and again here, but the window can also close
    while the bytes are in flight: that failure belongs to the browser, so the one download
    goes out again cookie-only instead of being written off as the site's.
    """
    if not (session_was_alive and deps.publishers):
        return _land(item, deps, survey_project)
    if deps.session_alive():
        status = _land(item, deps, survey_project)
        if status == "ok" or deps.session_alive():
            return status
    _detach_sessions(deps.publishers)
    status = _land(item, deps, survey_project)
    return "cookie" if status == "ok" else status


def _download_kept(item: AcademicItem, deps: Deps, survey_project: project.Project,
                   session_was_alive: bool) -> str:
    """``_download`` with the failure contained: a dead or slow link costs this copy, not the walk.

    A document store that accepts the request and then hangs (a handle that 302s to a repository
    which never answers) raises out of the fetch after the navigation timeout, and an uncaught
    raise ended the whole run — at hop 0, on a seed, before anything was walked. The status is
    recorded as ``error:<type>`` so a resume skips the copy and the trace says what happened.
    """
    try:
        return _download(item, deps, survey_project, session_was_alive)
    except Exception as e:  # one link must not sink a walk
        return "error:" + type(e).__name__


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

