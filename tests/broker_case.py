"""The broker test base: a served broker on a temp home, and the two wire helpers.

Not collected on its own (the discovery pattern is ``test*.py``): every module that serves a
real broker imports :class:`BrokerCase` from here, so the setup and the helpers exist once.
"""
import contextlib
import json
import os
import socket
import tempfile
import threading
import time
import unittest
from unittest import mock

from litcli import browser_broker as bb, paths


def _serve(backend=lambda: bb.Backend(41_000, True, None), **kw):
    """Run a broker in a thread; return (broker, control_port)."""
    b = bb.Broker(profile=paths.browser_profile_dir(), **kw, backend=backend)
    b.bind("127.0.0.1", 0)
    b._thread = threading.Thread(target=b.serve, daemon=True)
    b._thread.start()
    for _ in range(100):
        info = bb.read_session()
        if info and info["control_port"] == b.control_port:
            break
        time.sleep(0.02)
    return b, b.control_port


def _line(port, msg, timeout=bb._HELLO_TIMEOUT):
    # The client wait is the implementation's own: a hello heals first, and the first
    # `urlopen` of a process pays the TLS-context cost (on Windows it walks the certificate
    # store, which alone outlasts a couple of seconds).
    with socket.create_connection(("127.0.0.1", port), timeout=timeout) as s:
        s.sendall((json.dumps(msg) + "\n").encode())
        return json.loads(s.makefile().readline())


def _hold(port, version=bb.PROTOCOL_VERSION):
    """Open a hello connection and keep it (one lease); the caller closes it."""
    s = socket.create_connection(("127.0.0.1", port), timeout=bb._HELLO_TIMEOUT)
    s.sendall((json.dumps({"cmd": "hello", "version": version,
                           "headless": True, "pid": 1}) + "\n").encode())
    s.makefile().readline()
    return s


def _backend_from(*items):
    """A backend giving back the listed backends and raising the listed exceptions, in order."""
    answers = iter(items)

    def backend():
        answer = next(answers)
        if isinstance(answer, Exception):
            raise answer
        return answer

    return backend


class BrokerCase(unittest.TestCase):
    def setUp(self):
        self._home = tempfile.TemporaryDirectory()
        self.addCleanup(self._home.cleanup)
        patcher = mock.patch.dict(os.environ, {"XDG_DATA_HOME": self._home.name})
        patcher.start()
        self.addCleanup(patcher.stop)
        paths.browser_session_file().parent.mkdir(parents=True, exist_ok=True)

    @contextlib.contextmanager
    def _launch(self, **kw):
        """Serve a broker, yield it once its port is up, and stop it on the way out.

        Enter it innermost in a ``with`` so the ``finally``'s ``stop()`` still runs under the
        caller's patches: teardown reads ``cdp_ready``/``_HOLD_SETTLE`` and writes stderr.
        """
        b, port = _serve(**kw)
        try:
            yield b, port
        finally:
            b.stop()
