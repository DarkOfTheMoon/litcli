"""The emit step: render the probe's answer, get its bytes and save them (or print the link).

Where the probe decides *what* answered, this decides *how* it reaches the reader, and it owns
the tail: a hit whose bytes never come still leaves the rest of the chain its turn.

The two module objects (``pdf``, ``fulltext``) are shared with the package, so patching a name
on them through ``litcli.commands.fetch`` hits this module too; the plain callables (``note``,
``out``, ``_verify``) are read through the package because a rebind of them there must be seen.
"""
from __future__ import annotations

import contextlib
import os
import tempfile

from litcli.commands import fetch

from ... import fulltext as fulltext_mod, pdf as pdfutil, provenance
from ...browser_broker import ProfileBusy
from ...errors import LitcliError, Unavailable
from ...paths import target_path
from .probe import _Probe

#: Preview extractor per fulltext format (PDF falls through to pdftotext).
_TEXT_EXTRACTORS = {"html": fulltext_mod.html_to_text, "xml": fulltext_mod.xml_to_text}


def _verify(raw: bytes, fmt: str, url: str) -> None:
    """Refuse to call a 200 a file when the bytes are a paywall/error page.

    Only the local store and zlibrary/zenodo used to check; the OA paths would happily save a
    login wall as ``<key>.pdf`` and exit 0.
    """
    if fmt == "pdf" and not raw.startswith(b"%PDF"):
        head = raw[:120].decode("utf-8", "replace").replace("\n", " ").strip()
        raise Unavailable(f"not a PDF from {url} (starts: {head!r})")
    if fmt == "xml" and not raw.lstrip()[:1] == b"<":
        raise Unavailable(f"not XML from {url}")


def _save(raw: bytes, path: str, lines: int, verb: str = "Downloaded", extract=None) -> None:
    """Write the fetched bytes to ``path`` and preview its first ``lines`` lines on stderr.

    ``extract`` differs per format (PDF text via pdftotext, JATS XML, HTML); each takes the
    bytes and returns text. The PDF default is resolved in the body, not as a default
    argument: a default captures the function at import, so a test patching
    ``fetch.pdfutil.extract_text`` would only reach the calls that pass one.
    """
    # Write beside the target and rename: a reader never sees a half file, and a failed write
    # leaves no truncated ``.pdf`` behind. ``mkstemp`` opens with O_EXCL and a unique name.
    directory = os.path.dirname(os.path.abspath(path))
    fd, tmp = tempfile.mkstemp(dir=directory, prefix=f".{os.path.basename(path)}.", suffix=".part")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(raw)
        # mkstemp opens 0600; a downloaded paper is not a credential, so give it the usual
        # 0666 & ~umask (the rename carries the mode over).
        mask = os.umask(0)
        os.umask(mask)
        os.chmod(tmp, 0o666 & ~mask)
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise
    fetch.note(f"  {verb} {len(raw)} bytes to {path}")
    if raw and lines:
        text = (extract or pdfutil.extract_text)(raw)
        fetch.note(f"  --- {lines}-line preview ---\n{pdfutil.first_lines(text, lines)}")


def _publisher_for_url(publishers: dict, url: str):
    """The configured publisher whose site ``url`` lives on, if any.

    An OA link resolved elsewhere (Unpaywall) often points at the publisher's own PDF endpoint,
    which answers a plain client with a challenge: it still needs that publisher's session, so
    the host decides whose session to use when the hit's kind names no backend.
    """
    for backend in publishers.values():
        matches = getattr(backend, "matches_url", None)
        if matches is not None and matches(url):
            return backend
    return None


def _announce_meta(info: dict, kind: str) -> None:
    """Say what class of copy the hit is, and its title/status — before any file handling."""
    access = info.get("access", "")
    if access == provenance.PUBLIC:
        fetch.note(f"  note: {kind} copy — public copy, not an open-access licence")
    elif access == provenance.ENTITLED:
        fetch.note("  note: subscription copy via your institution, not an open-access licence")
    if info.get("format") == "xml":
        fetch.note("  note: open-access JATS XML (text without a PDF; not a rendered article)")
    if info.get("title"):
        fetch.note(f"  title: {info['title'][:70]}")
    if info.get("status"):
        fetch.note(f"  oa_status: {info['status']}")


def _announce_hit(kind: str, info: dict, fmt: str) -> None:
    """Say which step answered and with what, and warn when the answer is a page not a file."""
    fetch.note(f"  source={kind}  {'PDF' if fmt == 'pdf' else fmt.upper()}: {info['url']}")
    if fmt == "html":
        fetch.note("  note: landing page, not a file — open it in a browser")


def _download_any(probe: _Probe, url: str, fmt: str) -> bytes:
    """Get ``url``'s bytes: plain first, then through the browser when the plain way failed.

    A keyless open-access host can still sit behind a bot wall (MDPI answers Cloudflare 403 to
    every plain client, browser UA included), and the configured ``[browser]`` session is the
    only thing that gets past it. Raises when no byte came either way: the failure is the
    caller's to judge (the first caller still has the chain tail to try, the last one is the
    command's answer).
    """
    try:
        raw = pdfutil.download(url)
        fetch._verify(raw, fmt, url)
        return raw
    except (LitcliError, OSError) as e:
        # A 200 that is a paywall / login page is not a file either: verify inside the try so
        # the browser path covers the same failures.
        fetch.note(f"  [skipped] {e}")
        plain_error = e
    if "X-Amz-Expires" in url:
        # A presigned asset address is good for minutes; a retry that reuses it is not the
        # same request as the first, and the failure then says nothing useful without this.
        fetch.note("  note: a signed address expires in minutes; a re-run mints a fresh one")
    if probe.browser is None:
        raise plain_error
    try:
        if not probe.browser.alive():
            probe.browser.start()
        raw = probe.browser.download(url)
        fetch._verify(raw, fmt, url)
        return raw
    except ProfileBusy:
        # Not the site's doing and not the browser's failure: a browser exists but somebody
        # else has it. The caller keeps the sentence to show if nothing else answers.
        raise
    except (LitcliError, RuntimeError, OSError) as e:
        # The browser is the fallback: when it fails too, the plain failure is what describes
        # the host (a wall says nothing about the browser), so that is the one raised.
        fetch.note(f"  [skipped] browser: {e}")
        raise plain_error from e


def _emit_fulltext(args, probe: _Probe) -> int:
    """Render the hit, get its bytes and save them; fall back to the chain tail on a failure."""
    key, publishers = probe.key, probe.publishers
    info = probe.info
    kind = info["kind"]
    _announce_meta(info, kind)

    if info.get("data") is not None:  # bytes in hand: local store, or an attachment backend
        source = info.get("source") or kind
        local = info.get("access") == "local"
        label = (f"local store [{source}] attachment matched (key={info.get('key')})" if local
                 else f"{source} attachment (key={info.get('key')})")
        fetch.note(f"  {label}")
        if args.no_download and info.get("url"):
            fetch.out(info["url"])
            return 0
        path = target_path(args.out, key, "pdf")
        _save(info["data"], path, args.lines, verb="Saved")
        fetch.out(path)
        return 0

    fmt = info.get("format") or "pdf"
    _announce_hit(kind, info, fmt)
    if args.no_download:
        fetch.out(info["url"])
        return 0
    if fmt == "html" and probe.scihub_backend is not None:
        # The user asked for a copy and allowed a public one, and a landing page is no copy:
        # stopping on it without even asking Sci-Hub reads as the flag being ignored. Only a
        # step that answers with a file displaces the page; the page still wins otherwise.
        tail = fulltext_mod.resolve_fulltext(key, probe.email, tail_only=True,
                                             scihub_backend=probe.scihub_backend)
        for reason in tail.get("errors") or []:
            fetch.note(f"  [skipped] {reason}")
        if tail.get("has_fulltext") and tail.get("url") and tail.get("format") != "html":
            fetch.note("  note: the landing page is not a file; a copy was found behind it")
            info, kind = tail, tail["kind"]
            _announce_meta(info, kind)
            fmt = info.get("format") or "pdf"
            _announce_hit(kind, info, fmt)
    if fmt == "html":
        fetch.out(info["url"])
        return 0

    raw = None
    busy = None
    publisher = publishers.get(kind) or _publisher_for_url(publishers, info["url"])
    # Where to send the reader when no byte comes at all (shown only if the whole chain fails).
    link_hint = f"  open the PDF in your {'entitled ' if publisher else ''}browser: {info['url']}"
    if publisher is not None:
        # The PDF needs the same entitled session as the page (and may sit behind a second
        # gate), so downloading it through a plain client would only collect a challenge page.
        try:
            raw = publisher.get_attachment(key)
        except (LitcliError, RuntimeError) as e:
            fetch.note(f"  [skipped] {e}")
            raw = None
    if raw is None and (publisher is None or info.get("direct")):
        # No session-carrying backend for this host: plain bytes, then the browser if the site
        # walls plain clients off. A failure here is not yet the answer — the tail still runs.
        try:
            raw = _download_any(probe, info["url"], fmt)
        except ProfileBusy as e:
            busy = e
            raw = None
        except (LitcliError, RuntimeError, OSError):
            raw = None
    if raw is None:
        # The hit answered (or the bytes were wrong) but no file came — a link that always
        # exists, e.g. Wiley's unentitled ``pdfdirect``, or an OA link that turned into a wall.
        # The rest of the chain still deserves its turn before this is a failure.
        tail = fulltext_mod.resolve_fulltext(key, probe.email, tail_only=True,
                                             scihub_backend=probe.scihub_backend)
        for reason in tail.get("errors") or []:
            fetch.note(f"  [skipped] {reason}")
        if not (tail.get("has_fulltext") and tail.get("url")):
            if busy is not None:
                fetch.note(f"  [browser] {busy}")
            fetch.note(link_hint)
            return 1
        info = tail
        kind = info["kind"]
        _announce_meta(info, kind)
        fmt = info.get("format") or "pdf"
        _announce_hit(kind, info, fmt)
        if args.no_download or fmt == "html":
            fetch.out(info["url"])
            return 0
        # Last answer in the chain: its failure is the command's answer, so the exception goes
        # on to the error mapping instead of turning into another "no file" turn.
        raw = _download_any(probe, info["url"], fmt)
    # Always verified here, including the plain-download branch above (which also verifies, so a
    # non-file never reaches the save): one place proves every saved byte.
    # UNVERIFIED edge: a local-store hit carries no ``format``, so it is checked as a PDF. A
    # local attachment that is an HTML snapshot would fail here; the parent-item path filters on
    # ``contentType == application/pdf`` (see zotero_local), so it has not been observed — no
    # real HTML-snapshot sample was run.
    fetch._verify(raw, fmt, info["url"])
    path = target_path(args.out, key, fmt)
    _save(raw, path, args.lines, extract=fetch._TEXT_EXTRACTORS.get(fmt, pdfutil.extract_text))
    fetch.out(path)
    return 0
