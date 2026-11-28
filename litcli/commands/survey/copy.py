"""The copy path: which attachment a row is tried with and where it lands."""
from __future__ import annotations

import json
import os
from pathlib import Path

from ... import paths, project
from ...aggregate import identity
from ...browser import PlaywrightTimeoutError
from ...errors import LitcliError
from ...models import AcademicItem
from ...pdf import download as download_bytes
from .deps import Deps, _detach_sessions

#: Candidates the opening search may supply when the user named no seeds.
OPENING_SEEDS = 3
#: Rows per source a second opening pass reads when the first came back off the question.
OPENING_RETRY = 10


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

