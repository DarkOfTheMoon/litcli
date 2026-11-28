"""The one owner of a browser per profile: it launches, holds and shuts it down.

Every command used to scan ``/proc`` and reap whatever else was on the profile, so two
commands at once killed each other's browser. The broker takes that over: the first command
that needs a browser gets one, everybody after it joins, and the last one to leave decides
when it goes. Clients keep the data path for themselves -- they attach over CDP to the port
the broker publishes -- so ``Session.page`` and ``Session.download`` are untouched.

A client holds a lease by keeping its ``hello`` connection open; EOF is the release, which
the kernel does even when the client is SIGKILLed. The broker is a supervisor, not a proxy.

This module holds the server (``Broker``, whose ``serve`` is the accept loop, and the command
line ``main``). The process side it stands on is :mod:`litcli.browser_proc`, the client side
:mod:`litcli.browser_client`;
both are re-exported here, so ``litcli.browser_broker`` still names everything it named
before the split.
"""
from __future__ import annotations

import contextlib
import json
import os
import selectors
import socket
import sys
import threading
import time
from pathlib import Path

from . import paths
from .browser_client import (
    Lease as Lease,
    _await_retired as _await_retired,
    _broker_argv as _broker_argv,
    _child_stderr as _child_stderr,
    _conn as _conn,
    _error_of as _error_of,
    _exchange as _exchange,
    _join as _join,
    _same_profile as _same_profile,
    _spawn_broker as _spawn_broker,
    connect as connect,
    ensure_lease as ensure_lease,
    pin as pin,
    read_session as read_session,
    shutdown as shutdown,
    status as status,
)

#: The rest of the process layer, re-exported for the tests that reach into it by name.
from .browser_proc import (
    _BUSY_SENTENCE as _BUSY_SENTENCE,
    _CHROME_BINARIES as _CHROME_BINARIES,
    _CREATE_NEW_PROCESS_GROUP as _CREATE_NEW_PROCESS_GROUP,
    _DETACHED_PROCESS as _DETACHED_PROCESS,
    _HEAL_BUDGET as _HEAL_BUDGET,
    _HELLO_TIMEOUT as _HELLO_TIMEOUT,
    _HOLD_SETTLE as _HOLD_SETTLE,
    _KILL as _KILL,
    _LISTENING as _LISTENING,
    _LOCK_WAIT as _LOCK_WAIT,
    _PROC as _PROC,
    _READY_TIMEOUT as _READY_TIMEOUT,
    PROTOCOL_VERSION as PROTOCOL_VERSION,
    Backend as Backend,
    BrokerUnavailable as BrokerUnavailable,
    BrowserRuntime as BrowserRuntime,
    BrowserUnavailable as BrowserUnavailable,
    ProfileBusy as ProfileBusy,
    _attach_engine as _attach_engine,
    _await_port as _await_port,
    _binary as _binary,
    _bundled_binary as _bundled_binary,
    _is_headless as _is_headless,
    _launch_detached as _launch_detached,
    _lock as _lock,
    _pid_alive as _pid_alive,
    _port_file as _port_file,
    _reap as _reap,
    _running_on as _running_on,
    _stop_child as _stop_child,
    _unlock as _unlock,
    _wait_gone as _wait_gone,
    cdp_ready as cdp_ready,
    live_port as live_port,
    prepare as prepare,
    profile_holder as profile_holder,
    profile_lock as profile_lock,
)


class Broker:
    """Serves the control port over a socket only this profile's clients know about."""

    def __init__(self, *, profile: Path, headless: bool = False,
                 profile_directory: str | None = None, source: str = "default",
                 pinned: bool = False, idle_minutes: float = 10.0, channel: str | None = None,
                 proxy: str | None = None, backend=None, clock=time.monotonic):
        self.profile = Path(profile)
        # The user's own profile is their Chrome's home: a visible window of ours there would
        # shadow it, so the shared browser on it is always hidden whatever the caller asked.
        # `browser login` is the one place a window is due, and it starts a browser of its own
        # instead of a broker. Everywhere else the caller's choice stands.
        self.headless = headless or paths.same_profile(
            self.profile, paths.user_browser_profile_dir())
        self.profile_directory = profile_directory
        self.source = source
        self.channel = channel
        self.proxy = proxy
        self.pinned = pinned
        self.idle_minutes = idle_minutes
        self._backend = backend
        self._be: Backend | None = None
        self._clock = clock
        self._listener: socket.socket | None = None
        self._thread: threading.Thread | None = None
        self._selector = selectors.DefaultSelector()
        self._conns: set[socket.socket] = set()
        self._buffers: dict[socket.socket, bytes] = {}
        self._leases: set[socket.socket] = set()
        self._last_release = clock()
        self._stopping = False
        self._torn_down = False
        self._exited = False
        self._last_busy: str | None = None
        self.control_port = 0

    # -- control port ----------------------------------------------------------

    def bind(self, host: str, port: int) -> None:
        """Bind the control port; ``port=0`` picks a free one (tests bind before serving)."""
        listener = socket.socket()
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.bind((host, port))
        listener.listen()
        self._listener = listener
        self.control_port = listener.getsockname()[1]

    @property
    def leases(self) -> int:
        return len(self._leases)

    @property
    def exited(self) -> bool:
        return self._exited

    def pin(self, pinned: bool = True) -> bool:
        """A pinned broker ignores the idle timer until something clears it or stops it."""
        self.pinned = bool(pinned)
        return self.pinned

    def tick(self) -> None:
        """One idle decision: exit when nobody has held a lease for ``idle_minutes``.

        The count is re-read under the lock so a client that is between "decided to connect"
        and "sent hello" is not cut off by the broker leaving underneath it.
        """
        if self._stopping or self.leases or self.pinned or self.idle_minutes <= 0:
            return
        if self._clock() - self._last_release < self.idle_minutes * 60:
            return
        with self._locked() as locked:
            if not locked:
                return  # somebody is deciding right now; the next tick sees where it landed
            if self.leases or self._stopping:
                return
            self._leave()
            # The teardown stays under this lock: a client arriving now must not read the
            # file, join, and be handed the browser that is being killed this second.
            self._teardown_locked()

    @contextlib.contextmanager
    def _locked(self, timeout: float = 2.0):
        """``profile_lock`` as a context, yielding whether it was actually taken.

        A lock that cannot be had is not an error here: the caller's clients take it again a
        moment later and re-read the world, so giving up is safe.
        """
        try:
            with profile_lock(self.profile, timeout=timeout):
                yield True
        except TimeoutError:
            yield False

    def _leave(self) -> None:
        self._stopping = True
        self._exited = True

    def _teardown_locked(self) -> None:
        if self._torn_down:
            return
        self._teardown()
        self._torn_down = True

    def _finish(self) -> None:
        """Tear down for good, holding the profile lock while the browser goes."""
        with self._locked():
            self._teardown_locked()

    def stop(self, *, join: float | None = 5.0) -> None:
        """Leave the loop; idempotent, and safe from another thread.

        Joins the serving thread when called from outside it, so a caller that deletes the
        profile it served from does not race the teardown.
        """
        self._stopping = True
        if join and self._thread is not None and self._thread is not threading.current_thread():
            self._thread.join(join)

    # -- lifetime --------------------------------------------------------------

    def serve(self) -> int:
        """Prepare the backend, publish it, and serve until asked to stop. Exit code."""
        if self._listener is None:
            self.bind("127.0.0.1", 0)
        assert self._listener is not None
        self._selector.register(self._listener, selectors.EVENT_READ, "listener")
        try:
            be = self._be = self._bring_up()
        except BrowserUnavailable as e:
            # Nobody reads this process's stderr directly -- it is a pipe read by the spawning
            # client -- but an escaping exception would print nothing at all: no line and a
            # traceback on an unread pipe. The sentence and the code are what the client shows.
            print(str(e), file=sys.stderr)
            self._close_listener()
            self._exited = True
            return e.exit_code
        if be is None:
            self._close_listener()
            self._exited = True
            return 1
        self._write_session(be)
        try:
            self._loop()
        finally:
            self._finish()
        return 0

    def _bring_up(self, quiet: bool = False) -> Backend | None:
        """Ask the injected backend for a browser; a busy profile becomes exit code 1.

        ``quiet`` keeps the busy sentence off stderr for a first attempt that will be retried.
        A busy profile leaves its sentence in ``_last_busy``: ``None`` here means "no browser",
        but the caller's reply should still say what the user has to do about it.
        """
        self._last_busy = None
        if self._backend is None:
            from .browser_proc import prepare  # own module: keeps the name patchable

            self._backend = (lambda: prepare(self.profile, self.headless,
                                             self.profile_directory, self.channel,
                                             self.proxy))
        try:
            return self._backend()
        except ProfileBusy as e:
            self._last_busy = str(e)
            if not quiet:
                print(str(e), file=sys.stderr)
            return None

    def _loop(self) -> None:
        next_tick = time.monotonic() + 1.0
        while not self._stopping:
            for key, _mask in self._selector.select(0.2):
                if key.data == "listener":
                    self._accept()
                else:
                    self._readable(key.fileobj)
            now = time.monotonic()
            if now >= next_tick:
                next_tick = now + 1.0
                self.tick()

    def _accept(self) -> None:
        assert self._listener is not None
        conn, _peer = self._listener.accept()
        self._conns.add(conn)
        self._buffers[conn] = b""
        self._selector.register(conn, selectors.EVENT_READ, "client")

    def _readable(self, conn: socket.socket) -> None:
        try:
            data = conn.recv(4096)
        except OSError:
            data = b""
        if not data:
            self._drop(conn)
            return
        buf = self._buffers.get(conn, b"") + data
        while b"\n" in buf:
            line, buf = buf.split(b"\n", 1)
            if line.strip():
                self._dispatch(conn, line)
                if conn not in self._conns:  # an error closed it
                    return
        self._buffers[conn] = buf

    def _drop(self, conn: socket.socket) -> None:
        with contextlib.suppress(OSError):
            self._selector.unregister(conn)
        with contextlib.suppress(OSError):
            conn.close()
        self._conns.discard(conn)
        self._buffers.pop(conn, None)
        if conn in self._leases:
            self._leases.discard(conn)
            self._last_release = self._clock()

    def _dispatch(self, conn: socket.socket, line: bytes) -> None:
        try:
            msg = json.loads(line)
            cmd = msg["cmd"]
        except (ValueError, KeyError, TypeError):
            self._reply(conn, {"error": "one JSON object with a cmd per line"})
            self._drop(conn)
            return
        handler = getattr(self, f"_cmd_{cmd}", None)
        if handler is None:
            self._reply(conn, {"error": f"unknown command: {cmd}"})
            self._drop(conn)
            return
        handler(conn, msg)
        if cmd != "hello" and conn not in self._leases and conn in self._conns:
            self._drop(conn)  # one command per connection -- except a lease, which keeps its own

    def _reply(self, conn: socket.socket, payload: dict) -> None:
        with contextlib.suppress(OSError):
            conn.sendall((json.dumps(payload) + "\n").encode())

    # -- commands --------------------------------------------------------------

    def _heal(self) -> str | None:
        """Replace a backend whose browser is gone, before a client is told its port.

        An attached browser dies whenever the user closes its window or Chrome crashes; the
        broker would otherwise keep handing out the stale port and every later command would
        fail until it idled out. A browser of our own is checked the same way -- a crashed one
        leaves exactly the same corpse. Returns why it could not, or ``None`` when it healed
        (or had nothing to heal).
        """
        be = self._be
        if be is None or cdp_ready(be.port, timeout=0.5):
            return None
        if cdp_ready(be.port, timeout=2.0):
            return None  # a busy browser, not a dead one: a page loading can outlast a probe
        with contextlib.suppress(Exception):
            if be.stop is not None:
                be.stop()
        new, failure, spoken = None, None, False
        for attempt in range(2):
            try:
                with profile_lock(self.profile, timeout=_LOCK_WAIT):
                    new = self._bring_up(quiet=attempt == 0)
            except (BrowserUnavailable, TimeoutError) as e:
                failure, spoken = e, False
            else:
                failure = self._last_busy
                # The attempt itself says a busy sentence when it is not the quiet first one.
                spoken = failure is not None and attempt > 0
            if new is not None:
                break
            if attempt == 0:
                # A hold that clears itself (the old browser still letting go, or the user
                # opening Chrome right now) is not worth the broker every client is on.
                time.sleep(_HOLD_SETTLE)
        if new is None:
            # Either way this broker has no browser it can serve, so it leaves and the next
            # client starts a fresh one. The reply carries the reason: the stderr pipe of a
            # detached broker has no reader. A sentence the attempt already printed is not
            # printed a second time here; a failed relaunch has not been said yet.
            reason = str(failure) if failure else "the browser is gone"
            if not spoken:
                print(reason, file=sys.stderr)
            self._leave()
            return reason
        self._be = new
        self._write_session(new)
        return None

    def _cmd_hello(self, conn: socket.socket, msg: dict) -> None:
        # A client that is about to stop the broker asks not to be healed: the relaunch would
        # only be undone a moment later, and the stale backend holds the pid stop reports.
        reason = self._heal() if msg.get("heal", True) else None
        if reason is not None:
            self._reply(conn, {"error": reason})
            return
        assert self._be is not None
        self._leases.add(conn)
        self._reply(conn, {"cdp_port": self._be.port, "broker_pid": os.getpid(),
                           "browser_pid": self._be.pid,
                           "headless": self.headless, "pinned": self.pinned,
                           "owns": self._be.owns, "version": PROTOCOL_VERSION})

    def _cmd_status(self, conn: socket.socket, msg: dict) -> None:
        reason = self._heal()
        if reason is not None:
            self._reply(conn, {"error": reason})
            return
        assert self._be is not None
        self._reply(conn, {"cdp_port": self._be.port, "pid": os.getpid(),
                           "headless": self.headless, "leases": self.leases,
                           "idle_s": 0.0 if self.leases
                           else self._clock() - self._last_release,
                           "version": PROTOCOL_VERSION, "profile": str(self.profile),
                           "profile_directory": self.profile_directory,
                           "source": self.source, "owns": self._be.owns})

    def _cmd_shutdown(self, conn: socket.socket, msg: dict) -> None:
        force = bool(msg.get("force"))
        with self._locked() as locked:
            # A forced stop does not wait for a decidier that is busy.
            if not (force or locked) or (not force and self.leases):
                self._reply(conn, {"ok": True, "stopped": False})
                return
            # The reply goes first: the teardown drops this connection.
            self._reply(conn, {"ok": True, "stopped": True})
            self._leave()
            self._teardown_locked()

    def _cmd_pin(self, conn: socket.socket, msg: dict) -> None:
        self._reply(conn, {"ok": True, "pinned": self.pin(bool(msg.get("pinned", True)))})

    # -- publishing and teardown ----------------------------------------------

    def _session_fields(self, be: Backend) -> dict:
        return {"pid": os.getpid(), "control_port": self.control_port,
                "cdp_port": be.port, "browser_pid": be.pid, "profile": str(self.profile),
                "profile_directory": self.profile_directory, "source": self.source,
                "owns": be.owns, "version": PROTOCOL_VERSION, "headless": self.headless,
                "pinned": self.pinned, "started": time.time(), "leases": self.leases}

    def _write_session(self, be: Backend) -> None:
        # Renamed into place: a reader sees either no file or a whole one, never a torn line.
        path = paths.browser_session_file()
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        fd = os.open(tmp, os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(self._session_fields(be), fh)
        os.replace(tmp, path)

    def _teardown(self) -> None:
        # ``self._be``, not the one ``serve`` started with: a backend replaced by ``_heal``
        # is the live one, and the old one was detached when it was replaced.
        be = self._be
        for conn in list(self._conns):
            self._drop(conn)
        if be is not None:
            if be.stop is not None:
                with contextlib.suppress(Exception):
                    be.stop()
            if be.owns and self.headless and be.pid:
                # Only a headless browser we started is invisible enough to be nobody's to close.
                with contextlib.suppress(OSError):
                    os.kill(be.pid, _KILL)
                with contextlib.suppress(OSError):
                    _wait_gone(be.pid)
        # The browser is gone now, so the file may follow it: a reader that finds it still
        # gets a broker whose browser answers. It is only removed while it is still ours.
        info = read_session()
        if info is None or info.get("control_port") == self.control_port:
            with contextlib.suppress(OSError):
                paths.browser_session_file().unlink()
        self._close_listener()
        self._exited = True

    def _close_listener(self) -> None:
        if self._listener is not None:
            with contextlib.suppress(OSError):
                self._selector.unregister(self._listener)
            with contextlib.suppress(OSError):
                self._listener.close()
            self._listener = None


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(prog="litcli.browser_broker")
    parser.add_argument("--profile", required=True)
    parser.add_argument("--profile-directory")
    parser.add_argument("--source", default="default")
    parser.add_argument("--headless", action="store_true")
    parser.add_argument("--channel")
    parser.add_argument("--proxy")
    parser.add_argument("--pinned", action="store_true")
    parser.add_argument("--idle-minutes", type=float, default=10.0)
    args = parser.parse_args(argv)
    broker = Broker(profile=Path(args.profile), headless=args.headless,
                    profile_directory=args.profile_directory, source=args.source,
                    pinned=args.pinned, idle_minutes=args.idle_minutes,
                    channel=args.channel, proxy=args.proxy)
    return broker.serve()


if __name__ == "__main__":
    # `-m` makes this file __main__: a second module with a second copy of every class, while
    # the relative imports inside it hand back the package's copies. Every `isinstance` and
    # `except` across that seam compares two different classes and quietly misses. Entering
    # through the package's own module keeps one copy of each.
    from .browser_broker import main as package_main

    sys.exit(package_main())
