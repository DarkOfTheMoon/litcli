"""The client side of the broker protocol: take, hold and give back a lease.

A lease is a held-open control connection to the broker serving this profile; its EOF is the
release, which the kernel does even when the client is SIGKILLed. This module also spawns a
broker when none is running. The broker itself is :mod:`litcli.browser_broker`; the process
machinery both use is :mod:`litcli.browser_proc`.
"""
from __future__ import annotations

import contextlib
import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

from . import paths
from .browser_proc import (
    _CREATE_NEW_PROCESS_GROUP,
    _DETACHED_PROCESS,
    _HELLO_TIMEOUT,
    PROTOCOL_VERSION,
    BrokerUnavailable,
    ProfileBusy,
    profile_lock,
)


class Lease:
    """A held-open control connection: the release is its EOF, which the kernel does for us."""

    def __init__(self, sock: socket.socket, reader, control_port: int, cdp_port: int, owns: bool,
                 pinned: bool, version: int, headless: bool = False,
                 browser_pid: int | None = None):
        self._sock: socket.socket | None = sock
        self._reader = reader
        self.control_port = control_port
        self.cdpport = cdp_port
        self.owns = owns
        self.pinned = pinned
        self.version = version
        self.headless = headless   # the broker's browser, not what this caller asked for
        self.browser_pid = browser_pid  # the window, when there is one; gone with stop

    def live(self) -> bool:
        """Whether the broker still answers on this lease's connection."""
        if self._sock is None:
            return False
        try:
            self._sock.sendall(b'{"cmd":"status"}\n')
            # The broker serves one connection at a time and ``status`` heals first: the wait
            # is the heal's budget, or a healthy broker reads as dead for the whole of it.
            self._sock.settimeout(_HELLO_TIMEOUT)
            line = self._reader.readline()
            return bool(line) and isinstance(json.loads(line), dict)
        except (OSError, ValueError):
            return False

    def close(self) -> None:
        sock, self._sock = self._sock, None
        if sock is not None:
            with contextlib.suppress(OSError):
                sock.close()


def _conn(control_port: int, timeout: float = 2.0):
    try:
        sock = socket.create_connection(("127.0.0.1", int(control_port)), timeout=timeout)
    except OSError as e:
        raise BrokerUnavailable(f"no browser broker on port {control_port}: {e}") from e
    return sock, sock.makefile("rb")


def _error_of(answer: dict) -> str | None:
    """The broker's reason out of a reply, when it answered with one instead of data."""
    error = answer.get("error")
    return error if isinstance(error, str) and error else None


def _exchange(control_port: int, msg: dict, timeout: float = 2.0) -> dict:
    sock, reader = _conn(control_port, timeout)
    try:
        sock.sendall((json.dumps(msg) + "\n").encode())
        answer = json.loads(reader.readline())
    finally:
        with contextlib.suppress(OSError):
            sock.close()
    error = _error_of(answer) if isinstance(answer, dict) else None
    if error is not None:
        raise BrokerUnavailable(error)
    return answer


def connect(control_port, *, version: int = PROTOCOL_VERSION, headless: bool,
            timeout: float = 2.0, heal: bool = True) -> Lease:
    """Take a lease on an existing broker; a busy or dead port raises ``BrokerUnavailable``.

    ``heal`` is what a caller that means to keep the session wants. ``browser stop`` turns it
    off: a heal there relaunches a browser the user has just closed, and the stop would take
    that new one down again -- a window flashing up in the middle of a stop.
    """
    sock, reader = _conn(control_port, timeout)
    try:
        # The broker heals before answering a hello, and a heal may relaunch the browser: as
        # long a wait as a cold launch, not the 2 s a broker with nothing to do needs.
        sock.settimeout(_HELLO_TIMEOUT)
        sock.sendall((json.dumps({"cmd": "hello", "version": version, "heal": heal,
                                  "headless": headless, "pid": os.getpid()}) + "\n").encode())
        answer = json.loads(reader.readline())
    except (OSError, ValueError) as e:
        with contextlib.suppress(OSError):
            sock.close()
        raise BrokerUnavailable(f"the broker on port {control_port} did not answer: {e}") from e
    error = _error_of(answer) if isinstance(answer, dict) else None
    if error is not None:
        with contextlib.suppress(OSError):
            sock.close()
        raise BrokerUnavailable(error)
    return Lease(sock, reader, int(control_port), int(answer["cdp_port"]),
                 bool(answer.get("owns")), bool(answer.get("pinned")),
                 int(answer.get("version", PROTOCOL_VERSION)),
                 bool(answer.get("headless")),
                 answer.get("browser_pid"))


def shutdown(control_port, *, force: bool = False) -> dict:
    return _exchange(control_port, {"cmd": "shutdown", "force": force})


def pin(control_port, *, pinned: bool = True) -> dict:
    return _exchange(control_port, {"cmd": "pin", "pinned": pinned})


def status(control_port, *, timeout: float = _HELLO_TIMEOUT) -> dict:
    """One status snapshot of the broker on ``control_port``.

    The default is the heal budget: the broker heals before it answers, and a caller that gave
    up sooner reads a healing broker as absent -- `_others_on` would then replace it under its
    own clients.
    """
    return _exchange(control_port, {"cmd": "status"}, timeout)


def read_session() -> dict | None:
    """The discovery file as a dict, or ``None`` when it is absent or unreadable."""
    try:
        info = json.loads(paths.browser_session_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return info if isinstance(info, dict) and info.get("control_port") else None


def _spawn_broker(argv: list[str], spawn=None):
    """Start a broker of its own, outliving this process (the same reason the browser does)."""
    spawn = spawn or subprocess.Popen   # looked up late, so a test can stand in for it
    env = dict(os.environ)
    # The child is `python -m litcli.browser_broker` and its search path starts at the cwd, but
    # the command that spawns it runs from wherever the user stands. The package root (in an
    # install, site-packages; from source, the repo) makes the import independent of both.
    root = str(Path(__file__).resolve().parent.parent)
    env["PYTHONPATH"] = os.pathsep.join(filter(None, [root, env.get("PYTHONPATH")]))
    kw: dict = {"stdout": subprocess.DEVNULL, "stderr": subprocess.PIPE, "close_fds": True,
                "env": env}
    if paths._IS_WINDOWS:
        kw["creationflags"] = _DETACHED_PROCESS | _CREATE_NEW_PROCESS_GROUP
    else:
        kw["start_new_session"] = True
    return spawn(argv, **kw)


def _broker_argv(profile: Path, *, headless: bool, profile_directory, source,
                 idle_minutes: float, channel, proxy, pinned: bool) -> list[str]:
    argv = [sys.executable, "-m", "litcli.browser_broker", "--profile", str(profile),
            "--idle-minutes", str(idle_minutes), "--source", source]
    if profile_directory:
        argv += ["--profile-directory", profile_directory]
    if headless:
        argv.append("--headless")
    if channel:
        argv += ["--channel", channel]
    if proxy:
        argv += ["--proxy", proxy]
    if pinned:
        argv.append("--pinned")
    return argv


def _same_profile(spelled, profile) -> bool:
    """Whether a discovery file's profile is ``profile``, however each is spelled.

    ``/p/``, ``/p/.`` and a symlinked ``/p`` are one directory; a string compare spends a
    healthy broker (and the browser it holds) on a spelling.
    """
    if spelled in (None, ""):
        return True  # older files carry no field; guessing "different" replaces needlessly
    return paths.same_profile(spelled, profile)


def _join(info: dict | None, version: int, headless: bool,
          profile: Path | None = None) -> Lease | None:
    """A lease on the broker ``info`` names -- unless it serves another profile.

    ``[browser].profile`` can be edited while a broker runs. Joining it anyway would hand back
    the old profile's port and the new setting would silently do nothing.
    """
    if not info:
        return None
    if profile is not None and not _same_profile(info.get("profile"), profile):
        return None
    try:
        return connect(info["control_port"], version=version, headless=headless)
    except BrokerUnavailable:
        return None


def _await_retired(control_port: int, timeout: float = 10.0) -> None:
    """Wait for a broker that was told to leave, and the browser it goes down with.

    Its teardown removes the discovery file only once the browser is gone, so the file
    disappearing (or changing hands) is what says the profile is free again.
    """
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        info = read_session()
        if info is None or info.get("control_port") != control_port:
            return
        time.sleep(0.05)


def _child_stderr(child) -> str:
    try:
        _out, err = child.communicate(timeout=2.0)
    except Exception:  # a mock, or a pipe that will not drain
        return ""
    return (err or b"").decode("utf-8", "replace").strip()


def ensure_lease(profile, *, headless: bool, profile_directory=None, source: str = "default",
                 idle_minutes: float = 10.0, channel=None, proxy=None, pinned: bool = False,
                 version: int = PROTOCOL_VERSION, wait: float = 20.0,
                 spawn=subprocess.Popen) -> Lease:
    """Join the broker on ``profile``, or start one. Everything below the lock re-reads.

    The lock is held across "read again, decide, spawn" so two clients cannot both decide the
    profile is free and both launch a browser into it.
    """
    profile = Path(profile)
    lease = _join(read_session(), version, headless, profile)
    if lease is not None:
        return lease
    try:
        with profile_lock(profile, timeout=wait):
            info = read_session()
            lease = _join(info, version, headless, profile)
            if lease is not None:
                return lease
            if info and not _same_profile(info.get("profile"), profile):
                # It serves another profile: stop it (nobody there can use it for this one)
                # and wait for its browser before a new broker comes up on ours.
                with contextlib.suppress(BrokerUnavailable, OSError):
                    shutdown(info["control_port"], force=True)
                _await_retired(info["control_port"])
            child = _spawn_broker(_broker_argv(
                profile, headless=headless, profile_directory=profile_directory,
                source=source, idle_minutes=idle_minutes, channel=channel, proxy=proxy,
                pinned=pinned), spawn=spawn)
    except TimeoutError as e:
        raise BrokerUnavailable(f"the profile stayed locked: {profile}") from e
    deadline = time.monotonic() + wait
    while time.monotonic() < deadline:
        lease = _join(read_session(), version, headless)
        if lease is not None:
            return lease
        if child.poll() is not None:
            err = _child_stderr(child)
            if "without a debugging port" in err:
                raise ProfileBusy(err)
            raise BrokerUnavailable(err or f"the browser broker exited ({child.returncode})")
        time.sleep(0.05)
    raise BrokerUnavailable(
        f"the browser broker did not come up within {wait:g}s",
        hint="litcli browser status; LITCLI_DEBUG=1 litcli browser status shows the broker")
