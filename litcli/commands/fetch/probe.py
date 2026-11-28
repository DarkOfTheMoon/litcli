"""The probe step: turn a target into a chain answer, or report where it stopped.

Nothing here saves or prints a file. The answer is a ``_Probe`` the emit step renders; the two
failure reports (an unkeyable page, a chain that answered nothing) belong to this step because
they say what the probe could and could not reach.

Shared names are read through the package (``fetch.get_all_backends`` etc.) so a patch on
``litcli.commands.fetch`` reaches every step.
"""
from __future__ import annotations

import os
import re
from typing import NamedTuple

from litcli.commands import fetch

from ... import config as config_mod, provenance, unpaywall
from ...backends.base import Backend
from ...browser import looks_like_pdf
from ...errors import LitcliError
from ...publishers import _PUBLISHER_SPECS, _PublisherSpec
from ..keys import normalize_related_key

#: A target that already is a DOI (an arXiv id has been turned into one by normalization).
_DOI_LIKE_RE = re.compile(r"^10\.\d{4,9}/")


class _Probe(NamedTuple):
    """What the probe step established: a chain answer, or nothing plus where it stopped.

    ``info is None`` means a pasted page the chain could not key on (``unresolved`` says which
    steps never ran and why); an ``info`` without ``has_fulltext`` is a clean miss, which the
    probe reports from ``pub_errors``/``errors`` rather than through a page.
    """

    key: str
    info: dict | None
    email: str
    scihub_backend: object
    publishers: dict[str, Backend]
    pub_errors: dict[str, str]
    unresolved: list[tuple[_PublisherSpec, bool]]
    pages: dict[str, str]
    #: The configured browser session, used only where a plain client is walled off; started
    #: lazily, so a run that never needs it never launches a browser.
    browser: object = None


def _resolve_oa_email(cfg, args) -> str:
    return (args.email
            or (cfg.get("unpaywall") or {}).get("email")
            or os.environ.get("UNPAYWALL_EMAIL")
            or unpaywall.DEFAULT_EMAIL)


def _probe_fulltext(cfg, args, target: str) -> _Probe | None:
    """Resolve ``target`` to a chain answer, probing the publishers the target names.

    Returns ``None`` when the target is shaped like a publisher key but does not normalize
    (already reported); otherwise the answer, or the reason no step could answer.
    """
    key = normalize_related_key(target)
    # A pasted publisher URL, or a ``wiley:<DOI>`` / ``cambridge:<DOI>`` form, normalizes to the
    # DOI; a target shaped like one of those sites must normalize or it would drift down the
    # chain. The publisher whose own shape it is reports the error — so the site the URL lives
    # on is asked first: a generic ``/article/<DOI>`` shape (SpringerLink's) would otherwise
    # swallow another publisher's URL and leave a sub-page (``/pdf``) on the DOI.
    stripped = target.strip()
    owned = sorted(((bool(s.like.match(stripped)), s) for s in _PUBLISHER_SPECS),
                   key=lambda pair: not pair[0])
    for own, spec in owned:
        try:
            normalized = spec.normalize(key)
        except LitcliError as e:
            if own:
                fetch.note(f"[error] {e}")
                return None  # reported; the caller only skips to exit 2 on `None`
            continue
        if normalized:  # an empty answer means this publisher does not own the shape
            key = normalized[len("url:"):] if normalized.startswith("url:") else normalized[4:]
            break
    email = _resolve_oa_email(cfg, args)
    backends = fetch.get_all_backends(cfg)
    scihub_backend = backends.get("scihub")
    if args.scihub and scihub_backend is None:
        scihub_backend = fetch._optional_backend("scihub", cfg)
    # Only for the plain-download fallback: a keyless OA host can still be behind a bot wall,
    # and a browser nobody ends up needing is never launched (``start`` is lazy).
    browser = fetch.session_from_config(cfg)
    # The legal corpus sources are keyless: consult them even when not enabled in config — but
    # a section the user switched off stays off.
    corpus = {name: backends.get(name) or (
        None if config_mod.section_disabled(name, cfg) else fetch._optional_backend(name, cfg))
        for name in ("europepmc", "zenodo")}
    # A publisher step starts for its own identifiers (a pasted page, or its DOI prefix) even
    # unconfigured: an unentitled or unconfigured run still has to say *why* it stopped.
    pages: dict[str, str] = {}
    publishers: dict[str, Backend] = {}
    pub_errors: dict[str, str] = {}
    for spec in _PUBLISHER_SPECS:
        page = "" if _DOI_LIKE_RE.match(key) else spec.page_key(target)
        backend = backends.get(spec.name)
        if backend is None and (page or key.lower().startswith(spec.doi_re)):
            if config_mod.section_disabled(spec.name, cfg):
                # Say the user's own reason, and do not probe a source they switched off.
                pub_errors[spec.name] = "disabled in the config (enabled = false)"
            else:
                backend = fetch._optional_backend(spec.name, cfg)
                if backend is None:  # a broken section must not sink the rest of the chain
                    pub_errors[spec.name] = config_mod.failed_backends.get(
                        spec.name, "backend unavailable")
        pages[spec.name] = page
        if backend is not None:
            publishers[spec.name] = backend
    info = None
    unresolved: list[tuple[_PublisherSpec, bool]] = []
    for spec in _PUBLISHER_SPECS:
        if info is not None:
            break
        page = pages[spec.name]
        if not page:
            continue
        backend = publishers.get(spec.name)
        if backend is None:
            unresolved.append((spec, False))
            continue
        # The page is the identifier the user has; its DOI (when the page carries one) lets the
        # rest of the chain run if this step is blocked.
        got_page = False
        try:
            item = backend.get(page)
        except (LitcliError, RuntimeError) as e:
            pub_errors[spec.name] = str(e)
        else:
            got_page = True
            if item.doi:
                key = item.doi
                pages[spec.name] = ""
            if item.attachments:
                info = {"has_fulltext": True, "kind": spec.name, "url": item.attachments[0],
                        "title": item.title,
                        "access": getattr(item, "access", "") or provenance.ENTITLED}
        if info is None and pages[spec.name]:
            unresolved.append((spec, got_page))
    if info is None and looks_like_pdf(stripped):
        # A file link handed over in place of a key is the target itself: re-deriving it from a
        # page would only add a hop that can fail on its own (an unentitled ``pdfft``, a signed
        # asset address that expires in minutes).
        info = {"has_fulltext": True, "direct": True, "kind": "url", "url": stripped,
                "format": "pdf"}
    if info is None and unresolved:
        # A pasted page the chain could not key on: probing every backend with a URL would not
        # help, so the report says which step is why.
        return _Probe(key, None, email, scihub_backend, publishers, pub_errors, unresolved,
                      pages, browser)
    if info is None:
        info = fetch.fulltext_mod.resolve_fulltext(
            key, email, backends=backends, openalex_backend=backends.get("openalex"),
            europepmc_backend=corpus["europepmc"], zenodo_backend=corpus["zenodo"],
            publishers=publishers, scihub_backend=scihub_backend)
    return _Probe(key, info, email, scihub_backend, publishers, pub_errors, unresolved,
                  pages, browser)


def _report_unresolved(probe: _Probe) -> int:
    """Report each pasted page no step could turn into a DOI, and why."""
    for spec, got_page in probe.unresolved:
        page = probe.pages[spec.name]
        if probe.publishers.get(spec.name) is None:
            fetch.note(f"{spec.label} {page[len(spec.page_prefix):]}  "
                       f"{probe.pub_errors.get(spec.name) or 'backend unavailable'}")
        else:
            fetch.note(f"{spec.label} {page[len(spec.page_prefix):]}  "
                       f"{'the item page gave no DOI' if got_page else 'the item page did not load'}")
            if probe.pub_errors.get(spec.name):
                fetch.note(f"  [skipped] {probe.pub_errors[spec.name]}")
            else:
                fetch.note(spec.hint)
    return 1


def _report_no_fulltext(probe: _Probe) -> int:
    """Report a chain that answered nothing, with the per-step reasons and the way forward."""
    fetch.note(f"DOI {probe.key}  no such work in the local store or open OA sources")
    for spec in _PUBLISHER_SPECS:
        if probe.pub_errors.get(spec.name):
            fetch.note(f"  [skipped] {probe.pub_errors[spec.name]}")
    for reason in probe.info.get("errors") or []:
        fetch.note(f"  [skipped] {reason}")
    for spec in _PUBLISHER_SPECS:
        if probe.key.lower().startswith(spec.doi_re):
            fetch.note(spec.hint)
    if not probe.scihub_backend:
        fetch.note("  add --scihub to also try Sci-Hub, or use institutional access / interlibrary loan")
    else:
        fetch.note("  use institutional access / interlibrary loan / a proxy")
    return 1
