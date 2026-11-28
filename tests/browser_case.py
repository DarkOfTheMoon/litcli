"""The session fixture the browser tests share: a fake lease and a fake engine.

Not collected on its own (the discovery pattern is ``test*.py``): the three ``test_browser*``
modules import :class:`SessionCase` from here, so the setup exists once.
"""
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import litcli.browser as browser
import litcli.paths as paths
from litcli.browser import Session
from tests.fake_browser import FakeLease, FakeRuntime

#: A pid no process has: the runtime's browser was reaped under it.
DEAD_PID = 999999


def kill_unless_gone(pid, *_args):
    """``os.kill`` stand-in: the dead pid has gone, everything else still answers."""
    if int(pid) == DEAD_PID:
        raise ProcessLookupError(pid)


class FakeClock:
    """A monotonic clock a test moves by hand: nothing here waits in real time."""

    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
#: A child process that starts the shared session and then exits, like `browser login` does.
CHILD = """
import sys
from litcli import paths
from litcli.browser import Session
Session(profile=paths.browser_profile_dir(), headless=True).start()
print("up", flush=True)
"""


class SessionCase(unittest.TestCase):
    """A session holding a fake lease; the driver stays out of it (``_attach_engine`` is stubbed).

    Nothing here starts a process: the lease is what a broker would answer, and the context is
    a :class:`FakeRuntime` whose pages serve a queue.
    """

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        patcher = mock.patch.object(paths, "_IS_WINDOWS", False)
        patcher.start()
        self.addCleanup(patcher.stop)
        env = mock.patch.dict(os.environ, {"XDG_DATA_HOME": self.tmp.name})
        env.start()
        self.addCleanup(env.stop)
        paths.browser_profile_dir().mkdir(parents=True)
        self.lease = FakeLease()
        self.runtime = FakeRuntime()
        self.context = self.runtime
        self.stop = mock.Mock()
        self.factory_kwargs: dict = {}
        attach = mock.patch.object(browser, "_attach_engine",
                                   return_value=(self.context, self.stop))
        attach.start()
        self.addCleanup(attach.stop)
        self.s = Session(lease_factory=self.factory)

    def factory(self, **kw):
        self.factory_kwargs = kw
        return self.lease
