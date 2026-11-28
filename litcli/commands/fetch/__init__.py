"""``fetch``: save the fulltext behind an id, or a book by title/ISBN. Read-only, nothing is stored.

One command, one target. ``fetch <doi|arxiv-id|publisher-url|isbn>`` walks the legitimate chain
(local store → Unpaywall/OpenAlex → Europe PMC/Zenodo → ScienceDirect / Wiley / Springer /
Cambridge / AIP / ACM / APS / IOP / Taylor & Francis / AIAA / IEEE when entitled → landing page) and
**saves the file by default**, printing
exactly one line on stdout: the path. Everything else (what source answered, notes, previews) goes
to stderr so ``f=$(litcli fetch <id>)`` stays clean. Exit codes: 0 file saved, 1 nothing found,
2 error.

This module is the command: the 0.1 verb grammar, the chain's sequencing (probe, then emit) and
the book path. The steps live beside it — ``probe`` turns a target into an answer or names where
it stopped, ``emit`` renders an answer and gets its bytes.

Everything the steps share is bound *here* and read back through the package
(``fetch.get_all_backends``, ``fetch.note``), and every step name is re-exported, so the old
single-module surface — and a patch on ``litcli.commands.fetch.<name>`` — keeps working.
"""
from __future__ import annotations

import re
import sys

from litcli.commands import fetch  # this module, for the ``fetch.<step>`` lookups below

from ... import (
    config as config_mod,  # noqa: F401  (re-exported: the old module surface)
    fulltext as fulltext_mod,  # noqa: F401  (re-exported: tests patch ``fetch.fulltext_mod``)
    pdf as pdfutil,  # noqa: F401  (re-exported: tests patch ``fetch.pdfutil``)
    provenance,
    unpaywall as unpaywall,
)
from ...backends.base import Backend, NotSupportedError
from ...browser import looks_like_pdf as looks_like_pdf, session_from_config as session_from_config
from ...browser_broker import ProfileBusy as ProfileBusy
from ...config import get_all_backends as get_all_backends, get_backend
from ...errors import LitcliError
from ...paths import target_path
from ...publishers import _PUBLISHER_SPECS as _PUBLISHER_SPECS, _PublisherSpec as _PublisherSpec
from ..keys import normalize_related_key as normalize_related_key
from . import emit as emit, probe as probe
from .emit import (
    _TEXT_EXTRACTORS as _TEXT_EXTRACTORS,
    _announce_hit as _announce_hit,
    _announce_meta as _announce_meta,
    _download_any as _download_any,
    _emit_fulltext as _emit_fulltext,
    _publisher_for_url as _publisher_for_url,
    _save as _save,
    _verify as _verify,
)
from .probe import (
    _DOI_LIKE_RE as _DOI_LIKE_RE,
    _Probe as _Probe,
    _probe_fulltext as _probe_fulltext,
    _report_no_fulltext as _report_no_fulltext,
    _report_unresolved as _report_unresolved,
    _resolve_oa_email as _resolve_oa_email,
)

_ISBN_RE = re.compile(r"^(?:97[89][\d-]{10,17}|\d{9}[\dXx])$")


def out(text: str) -> None:
    """The machine-readable result line (path or link) — stdout."""
    print(text)


def note(text: str) -> None:
    """Diagnostics, sources and notes — stderr, so stdout stays a single value."""
    print(text, file=sys.stderr)


def _optional_backend(name: str, cfg):
    """Instantiate a registered optional backend, or None when it is not available at all.

    A section that is present but cannot be built (bad cookie_file, unknown type) raises out of
    ``get_backend``; the optional steps of the chain must tolerate that and keep walking.
    """
    try:
        return get_backend(name, cfg)
    except (KeyError, RuntimeError):
        return None


#: The 0.1 subcommands, still accepted in front of the target (``fetch fulltext <doi>``).
_LEGACY_VERBS = {"fulltext": "", "book": "book"}


def cmd_fetch(cfg, args) -> int:
    """Fetch ``args.target``: a book when ``--book`` or the target is an ISBN, else a paper fulltext.

    A leading ``fulltext`` / ``book`` is taken as the 0.1 verb rather than part of the target, and
    the remaining words are rejoined so an unquoted title works.
    """
    parts = [args.target or "", *(getattr(args, "extra", None) or [])]
    verb = _LEGACY_VERBS.get(parts[0].strip().lower())
    if verb is not None:
        parts = parts[1:]
        if verb == "book":
            args.book = True
    target = " ".join(p.strip() for p in parts if p and p.strip())
    if not target:
        note("[error] empty target")
        return 2
    if args.book or _ISBN_RE.match(target):
        return _fetch_book(cfg, args, target)
    return _fetch_fulltext(cfg, args, target)


def _fetch_fulltext(cfg, args, target: str) -> int:
    """Walk the legitimate fulltext chain for ``target`` and save the file (or print the link).

    Sequencing only: the probe step turns the target into an answer (or reports why there is
    none), the emit step renders the answer and gets the bytes. Sci-Hub is opt-in
    (``--scihub``, or by configuring the ``scihub`` backend) and stays last: it is a public copy
    without an open licence, so its hits say so.
    """
    found = fetch._probe_fulltext(cfg, args, target)
    if found is None:  # a malformed target, already reported
        return 2
    try:
        if found.info is None:
            return fetch._report_unresolved(found)
        if not found.info.get("has_fulltext"):
            return fetch._report_no_fulltext(found)
        return fetch._emit_fulltext(args, found)
    finally:
        if found.browser is not None:
            # A file left up in the tab keeps a pdf-renderer spinning after the driver is gone,
            # and its signed address dies in minutes — the desktop should not keep showing it.
            found.browser.reset()
            found.browser.close()


def _fetch_book(cfg, args, target: str) -> int:
    """Resolve ``target`` on a book backend and save the file.

    ``--pick`` selects among the listed candidates; the chosen record is printed, with what
    kind of copy the backend serves, before any bytes are fetched.
    """
    backend = get_backend(args.backend or "zlibrary", cfg)
    candidates = backend.search(target, limit=max(1, args.limit))
    if not candidates:
        note(f"[no books] {target!r}")
        return 1

    note(f"{len(candidates)} candidate(s) from {backend.name}"
         f"{provenance.tag(getattr(backend, 'access', ''))}:")
    for i, item in enumerate(candidates, 1):
        authors = ", ".join(c.get("family", "") for c in item.creators) or "Anon"
        note(f"  {i}. {item.year or '----'}  {authors[:28]:<28} {item.title[:64]}")
        if item.publisher:
            note(f"     {item.publisher}")

    if not 1 <= args.pick <= len(candidates):
        note(f"[error] --pick {args.pick} is outside 1..{len(candidates)}")
        return 2
    chosen = candidates[args.pick - 1]

    try:
        book = backend.get(chosen.key)
    except (LitcliError, RuntimeError) as e:
        note(f"[error] {e}")
        if len(candidates) > 1:
            note(f"        try another candidate: --pick 1..{len(candidates)}")
        return 2
    access = getattr(backend, "access", "")
    if access == provenance.PUBLIC:
        label = f"{backend.name} copy — public copy, not an open-access licence"
    elif access and getattr(type(backend), "get_attachment", None) is not Backend.get_attachment:
        label = f"{backend.name} record ({provenance.label(access)})"
    else:
        label = f"{backend.name} record (metadata only, no file)"
    note(f"  {label}: {book.url}")
    for name, value in (("title", book.title), ("publisher", book.publisher),
                        ("year", book.year), ("edition", book.edition), ("isbn", book.isbn),
                        ("pages", book.page)):
        if value:
            note(f"  {name}: {value}")
    if book.creators:
        note(f"  authors: {', '.join(c.get('family', '') for c in book.creators)}")

    can_download = callable(getattr(backend, "get_attachment", None)) \
        and getattr(type(backend), "get_attachment", None) is not Backend.get_attachment
    if not can_download or args.no_download:
        out(book.url)
        return 0

    try:
        raw = backend.get_attachment(book.key)
    except NotSupportedError:
        note(f"  [{backend.name}] has no downloadable file; open {book.url} instead")
        out(book.url)
        return 1
    path = target_path(args.out, book.isbn or book.key.split("/")[-1], "pdf")
    fetch._save(raw, path, args.lines)
    out(path)
    return 0
