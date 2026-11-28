"""The OS side of the browser broker: discovery, launch, ports, reaping and the lock.

Nothing here speaks the control protocol; a client (:mod:`litcli.browser_client`) and the
broker process itself (:mod:`litcli.browser_broker`) are the only callers. The split exists
because "how a Chrome is found, started and proven alive" is a different body of knowledge
from "what a lease means", and the two change for different reasons.

The exceptions live here because both sides raise them; the broker re-exports them so an
importer only ever names one module.
"""
from __future__ import annotations

import contextlib
import http.client
import os
import re
import shutil
import signal
import socket
import subprocess
import threading
import time
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import NamedTuple

from . import paths
from .errors import External

try:  # POSIX
    import fcntl
except ImportError:  # pragma: no cover - Windows
    fcntl = None
try:  # Windows
    import msvcrt
except ImportError:
    msvcrt = None

PROTOCOL_VERSION = 1

#: The Windows spawn flags, spelled out because ``subprocess`` only defines them there.
_DETACHED_PROCESS = getattr(subprocess, "DETACHED_PROCESS", 0x00000008)
_CREATE_NEW_PROCESS_GROUP = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)

#: Where process command lines are read from; absent outside Linux.
_PROC = Path("/proc")

#: The kill that cannot be caught; Windows has only SIGTERM, which is the same thing there.
_KILL = getattr(signal, "SIGKILL", signal.SIGTERM)

#: How long a freshly spawned browser gets to open its debugging port.
_READY_TIMEOUT = 20.0


def _lock(fd: int) -> None:
    if paths._IS_WINDOWS:
        msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)   # one byte at the start, non-blocking
    else:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)


def _unlock(fd: int) -> None:
    if paths._IS_WINDOWS:
        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
    else:
        fcntl.flock(fd, fcntl.LOCK_UN)


@contextlib.contextmanager
def profile_lock(profile: Path, timeout: float = 2.0):
    """Exclusive lock on a profile: whatever is decided under it holds against a new client.

    A client cannot say ``hello`` before it holds this lock, so whoever leaves can trust a
    count of zero taken here. The lock file sits beside the profile, not inside it: Chrome
    owns everything inside ``--user-data-dir``.
    """
    profile = Path(profile)
    path = profile.parent / f"{profile.name}.lock"
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_CREAT | os.O_RDWR, 0o600)
    deadline = time.monotonic() + timeout
    try:
        while True:
            try:
                _lock(fd)
                break
            except OSError:
                if time.monotonic() >= deadline:
                    raise TimeoutError(f"profile is locked: {profile}") from None
                time.sleep(0.05)
        try:
            yield fd
        finally:
            with contextlib.suppress(OSError):
                _unlock(fd)
    finally:
        os.close(fd)


class BrowserUnavailable(External):
    """No usable browser: Playwright missing, the browser not downloaded, or nothing running."""

    exit_code = 2


class BrokerUnavailable(BrowserUnavailable):
    """No broker could be reached, started, or kept."""


class ProfileBusy(BrowserUnavailable):
    """The profile is held by a browser nobody can attach to; the user has to act."""

    exit_code = 1


class Backend(NamedTuple):
    """What the broker ends up owning: a CDP port, whether it started it, and its detach."""

    port: int
    owns: bool
    stop: Callable[[], None] | None
    pid: int | None = None


def cdp_ready(port: int, timeout: float = 0.5) -> bool:
    """Whether a browser answers CDP on ``port`` (the liveness probe for a detached session)."""
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{int(port)}/json/version",
                                    timeout=timeout) as answer:
            return answer.status == 200
    except (OSError, ValueError, http.client.HTTPException):
        # A port that answers something that is not HTTP is not a browser either: a broker's
        # control port answers one JSON line, which is a BadStatusLine here, not an OSError.
        return False


def _attach_engine(port: int):
    """A context of the already-running browser at ``port``, and the stop that detaches from it."""
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as e:
        raise BrowserUnavailable(
            "Playwright is not installed. Install it with `litcli backends install-browser` "
            "and retry (or fall back to a configured cookie + user_agent).") from e
    paths.apply_browser_cache()
    engine = sync_playwright().start()
    try:
        browser = engine.chromium.connect_over_cdp(f"http://127.0.0.1:{int(port)}")
    except Exception as e:
        engine.stop()
        raise BrowserUnavailable(
            f"could not attach to the running browser on port {port}: {e}") from e
    if not browser.contexts:
        engine.stop()
        raise BrowserUnavailable("the running browser has no window to work in")
    return browser.contexts[0], engine.stop


#: How long a browser that holds the profile is given to finish disappearing before the
#: profile is called somebody else's (a replacement arrives while the old browser is leaving).
_HOLD_SETTLE = 2.0
#: How long a heal waits for the profile lock, each of its two attempts.
_LOCK_WAIT = 5.0
_BUSY_SENTENCE = (
    "your Chrome is already running on this profile without a debugging port - close it, "
    "or start it with --remote-debugging-port=0")

#: The longest a heal can take: two attempts, each a lock wait and a full launch, plus the
#: settle between them.
_HEAL_BUDGET = 2 * (_READY_TIMEOUT + _LOCK_WAIT) + _HOLD_SETTLE
#: How long a hello (and a lease's own status check) waits for its answer. Both heal first,
#: and a heal may relaunch a browser.
_HELLO_TIMEOUT = _HEAL_BUDGET + 10.0

#: How a real Chrome is spelled on each platform (the ``chrome`` channel needs one installed).
_CHROME_BINARIES = ("google-chrome", "google-chrome-stable", "chrome", "chromium", "chromium-browser")


class BrowserRuntime(NamedTuple):
    """A browser this process started: its port, its detach, its pid, and the attached context."""

    port: int
    stop: Callable[[], None] | None
    pid: int | None = None
    context: object | None = None


def _running_on(profile: Path, root: Path | None = None) -> list[tuple[int, int | None]]:
    """``(pid, debugging port)`` for every browser already started on this profile.

    Process rows only — a zygote or renderer carries the same command line and would otherwise
    be reaped on its own (it goes with the browser that forked it).

    Chrome keeps no list of itself, so this reads ``/proc``: a browser whose discovery file
    was lost (a crashed run, a cleaned ``/tmp``) is still there and still usable, and starting
    a second one per command is what fills the machine with them. Profiles carry across
    processes, so the ``user-data-dir`` argument is the whole match.

    The command line is read as a whole string, not split on NUL: Chrome rewrites its own
    argv into one space-joined line, so a per-argument match finds nothing at all.
    """
    marker = f"--user-data-dir={profile}"
    found = []
    try:
        entries = list((root or _PROC).iterdir())
    except OSError:
        return found  # not Linux: no /proc, and nothing is found (a launch follows)
    for entry in entries:
        if not entry.name.isdigit():
            continue
        try:
            line = (entry / "cmdline").read_bytes().decode("utf-8", "replace")
        except OSError:
            continue  # it exited under us
        at = line.find(marker)
        after = line[at + len(marker):at + len(marker) + 1] if at >= 0 else ""
        if at < 0 or after not in (" ", "\0", ""):
            continue  # absent, or a profile that only shares a prefix with ours
        if "--type=" in line:
            continue  # a zygote, renderer or utility process: it goes with its browser
        # Only the browser process takes a debugging port; its zygotes and renderers do not,
        # which is what picks the one that can be talked to out of the group.
        port = re.search(r"--remote-debugging-port=(\d+)", line)
        found.append((int(entry.name), int(port.group(1)) if port else None))
    return sorted(found)


def _wait_gone(pid: int, timeout: float = 3.0) -> None:
    """Wait for ``pid`` to disappear, escalating to SIGKILL.

    A browser takes a moment to shut down, and the next command (or a test's temp-dir cleanup)
    arrives immediately: without the wait it can still hold the profile lock, or still be
    writing into a directory about to be removed.
    """
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            os.kill(pid, 0)
        except OSError:
            return
        time.sleep(0.05)
    with contextlib.suppress(OSError):
        os.kill(pid, _KILL)


def _is_headless(pid: int) -> bool:
    """Whether ``pid`` runs without a window (its command line says so)."""
    try:
        line = (_PROC / str(pid) / "cmdline").read_bytes().decode("utf-8", "replace")
    except OSError:
        return False
    return "--headless" in line


def _port_file(profile: Path) -> Path:
    return Path(profile) / "DevToolsActivePort"


#: The line a browser prints once its debugging port is up.
_LISTENING = re.compile(r"DevTools listening on ws://127\.0\.0\.1:(\d+)/")


def _stop_child(child) -> None:
    """Kill a browser whose port never came.

    Left alive it holds the profile with a lock and no ``DevToolsActivePort``: nothing can
    attach, the next launch reads a busy profile, and `browser stop` says "no session" because
    no session file was ever written.
    """
    with contextlib.suppress(OSError):
        os.kill(child.pid, _KILL)
    with contextlib.suppress(OSError, subprocess.TimeoutExpired):
        child.wait(5.0)


def _await_port(marker: Path, before: str | None, child, binary: str, start: float) -> int:
    """The port the new browser announced, or the one it put in its file.

    The announcement is the dependable source: only the first browser on a data directory
    writes ``DevToolsActivePort``, and the user's own directory is shared with whatever else
    they have open. The file is the fallback for a build that stays quiet, and only content
    that changed after the spawn counts (a dead run leaves its own behind).
    """
    announced: dict = {}

    def read_announcement() -> None:
        with contextlib.suppress(OSError, ValueError):
            for raw in child.stderr:  # a pipe, drained as it comes, so it cannot fill up
                found = _LISTENING.search(raw.decode("utf-8", "replace"))
                if found and "port" not in announced:
                    announced["port"] = int(found.group(1))

    threading.Thread(target=read_announcement, daemon=True).start()
    deadline = start + _READY_TIMEOUT
    while time.monotonic() < deadline:
        if child.poll() is not None:
            if child.returncode == 0:
                raise ProfileBusy(_BUSY_SENTENCE)
            raise BrowserUnavailable(
                f"{binary} exited at once (code {child.returncode}); a headed browser needs a "
                "display", hint="litcli backends install-browser")
        if announced.get("port") and cdp_ready(announced["port"]):
            return announced["port"]
        try:
            after = marker.read_text(encoding="utf-8")
        except OSError:
            after = None
        if after and after != before:
            with contextlib.suppress(ValueError, IndexError):
                port = int(after.splitlines()[0])
                if cdp_ready(port):
                    return port
        time.sleep(0.1)
    raise BrowserUnavailable(
        f"{binary} never opened its debugging port (pid {child.pid})",
        hint="litcli backends install-browser")


def _launch_detached(binary: str, profile, headless: bool, proxy: str | None,
                     profile_directory: str | None = None, no_sandbox: bool = False) -> BrowserRuntime:
    """Start a Chrome that outlives this process, then attach to it.

    Detached on purpose (``start_new_session``): `browser login` exits and the clearance must
    still be there for the next command, which attaches over CDP from a process of its own.
    """
    profile = Path(profile)
    profile.mkdir(parents=True, exist_ok=True)
    marker = _port_file(profile)
    try:
        before = marker.read_text(encoding="utf-8")
    except OSError:
        before = None
    # Always named: a headless Chrome left to pick its own directory works in a throwaway
    # scoped_dir with an empty cookie store, so nothing the user signed in would be read. The
    # name alone is not enough on the user's own profile, though -- see ``env`` below.
    argv = [binary, f"--user-data-dir={profile}"]
    # Port 0, and Chrome picks: it writes the port it got into DevToolsActivePort, but only
    # for an automatic port, so a port we pick would leave nothing behind for the next command
    # (or the one after a broker was killed) to find.
    argv += ["--remote-debugging-port=0", "--no-first-run", "--no-default-browser-check",
             "about:blank"]
    if no_sandbox:
        argv.insert(1, "--no-sandbox")
    if headless:
        argv.insert(1, "--headless=new")
    if profile_directory:
        argv.insert(1, f"--profile-directory={profile_directory}")
    if proxy:
        # The clearance is bound to the egress IP, so the browser must leave by the same proxy
        # as httpx or every cookie it earned is worthless to the request path.
        argv.insert(1, f"--proxy-server={proxy}")
    env = None
    if paths.same_profile(profile, paths.user_browser_profile_dir()):
        # Naming the directory is not enough: Chrome opens no debugging port while the named
        # path is its platform default, and that default is derived from XDG_CONFIG_HOME. A
        # private config home for the child makes the named path non-default; the cookies are
        # in the directory either way.
        env = dict(os.environ)
        env.pop("XDG_DATA_HOME", None)
        private = paths.browser_private_xdg()
        private.mkdir(parents=True, exist_ok=True)
        env["XDG_CONFIG_HOME"] = str(private)
    start = time.monotonic()
    try:
        child = subprocess.Popen(argv, start_new_session=True, stdout=subprocess.DEVNULL,
                                 stderr=subprocess.PIPE, env=env)
    except OSError as e:
        raise BrowserUnavailable(f"could not start {binary}: {e}",
                                 hint="litcli backends install-browser") from e
    try:
        port = _await_port(marker, before, child, binary, start)
    except (BrowserUnavailable, ProfileBusy):
        _stop_child(child)
        raise
    try:
        known = marker.read_text(encoding="utf-8").splitlines()[:1]
    except OSError:
        known = []
    if known != [str(port)]:  # the next command looks here, and the file may hold another's
        with contextlib.suppress(OSError):
            marker.write_text(f"{port}\n", encoding="utf-8")
    context, stop = _attach_engine(port)
    return BrowserRuntime(port, stop, child.pid, context)


def live_port(profile: Path) -> int | None:
    """The port a live browser on ``profile`` answers on, or ``None``.

    ``DevToolsActivePort`` can be stale (left from an earlier port-flagged run), so the file
    alone proves nothing: the port it names has to answer.
    """
    try:
        first = (Path(profile) / "DevToolsActivePort").read_text(encoding="utf-8").splitlines()[0]
        port = int(first.strip())
    except (OSError, IndexError, ValueError):
        return None
    return port if cdp_ready(port, timeout=2.0) else None


def _pid_alive(pid: int) -> bool:
    """Whether ``pid`` exists, without disturbing it.

    ``os.kill(pid, 0)`` is ``TerminateProcess`` on Windows, so it cannot be used as a probe
    there: the query-and-close below is read-only. Elsewhere signal 0 does nothing at all.
    """
    if not paths._IS_WINDOWS:
        try:
            os.kill(pid, 0)
        except OSError:
            return False
        return True
    try:
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return False
        try:
            code = wintypes.DWORD()
            if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
                return False
            return code.value == 259  # STILL_ACTIVE
        finally:
            kernel32.CloseHandle(handle)
    except OSError:
        return False


def profile_holder(profile: Path) -> int | None:
    """The pid a running browser holds ``profile``'s singleton lock with, if any.

    The lock is a symlink named ``<hostname>-<pid>``. A lock from another machine names a pid
    that means nothing here, hence the hostname check.
    """
    lock = Path(profile) / "SingletonLock"
    try:
        target = os.readlink(lock)
    except OSError:
        # Windows writes the lock as a plain file (a symlink needs privilege there); the text
        # carries the same ``<hostname>-<pid>``.
        try:
            target = lock.read_text(encoding="utf-8").strip()
        except (OSError, UnicodeDecodeError):
            return None
    host, _sep, pid = target.rpartition("-")
    if host != socket.gethostname() or not pid.isdigit():
        return None
    # A crashed browser leaves its lock behind and nobody cleans it up, so the pid has to be
    # checked: a stale lock read as a holder blocks every launch until the number is reused.
    return int(pid) if _pid_alive(int(pid)) else None


def _bundled_binary() -> str:
    """The Chromium that ships with Playwright: the browser of last resort."""
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as e:
        raise BrowserUnavailable(
            "Playwright is not installed. Install it with `litcli backends install-browser` "
            "and retry (or fall back to a configured cookie + user_agent).") from e
    paths.apply_browser_cache()
    engine = sync_playwright().start()
    try:
        return engine.chromium.executable_path
    finally:
        engine.stop()


def _binary(channel: str | None) -> tuple[str, bool]:
    """A Chrome to launch and whether it needs ``--no-sandbox``: channel, known name, bundled.

    Playwright's Chromium ships ``chrome_sandbox`` not setuid, so on a machine that also
    restricts unprivileged user namespaces it aborts at once with "No usable sandbox".
    """
    for name in ((channel,) if channel else ()):
        if found := shutil.which(name):
            return found, False
    for name in _CHROME_BINARIES:
        if found := shutil.which(name):
            return found, False
    return _bundled_binary(), True


def _reap(profile: Path, keep: int | None) -> None:
    """Stop leftovers on ``profile``: headless ones anywhere, everything in our own dir.

    A headed browser on a profile the user may own is theirs to keep; only the dedicated
    directory has no other user's things in it, so there the old clean sweep still applies.
    """
    dedicated = paths.same_profile(profile, paths.browser_profile_dir())
    found = _running_on(profile)
    if not found and not _PROC.is_dir():
        # No /proc: the lock is the only place a leftover can be found there.
        pid = profile_holder(profile)
        found = [(pid, None)] if pid is not None else []
    for pid, _port in found:
        if pid == keep:
            continue
        if not dedicated and not _is_headless(pid):
            continue
        with contextlib.suppress(OSError):
            os.kill(pid, signal.SIGTERM)


def prepare(profile, headless: bool, profile_directory: str | None, channel: str | None,
            proxy: str | None) -> Backend:
    """Attach, report, or launch -- the three states, in that order of preference."""
    profile = Path(profile)
    deadline = time.monotonic() + _HOLD_SETTLE
    while True:
        port = live_port(profile)
        if port is not None:
            _context, stop = _attach_engine(port)
            return Backend(port, False, stop)
        if profile_holder(profile) is None:
            break
        if time.monotonic() >= deadline:
            raise ProfileBusy(_BUSY_SENTENCE)
        time.sleep(0.05)
    _reap(profile, keep=None)
    binary, no_sandbox = _binary(channel)
    rt = _launch_detached(binary, profile, headless, proxy, profile_directory,
                          no_sandbox=no_sandbox)
    return Backend(rt.port, True, rt.stop, rt.pid)
