"""The browser session object: one running instance, discoverable, reusable.

The launcher is injected, so nothing here opens a browser.
"""
import functools
import http.server
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import litcli.browser as browser
import litcli.browser_broker as browser_broker
import litcli.paths as paths
from litcli.browser import Session
from tests.browser_case import CHILD, REPO, SessionCase
from tests.fake_browser import FakeLease


class LeaseClientTest(SessionCase):
    """The session is a *client* of a broker: it holds a lease, never the browser itself."""

    def test_cookies_before_a_start_are_empty(self):
        # A jar that cannot be read is a downgrade, not an error; with nothing started there
        # is no context to read it from.
        self.assertEqual(self.s.cookies("https://example.org/"), [])

    def test_start_names_the_mode_from_ownership(self):
        self.s.start()
        self.assertEqual(self.s.mode, "attached")
        self.assertTrue(self.s.alive())

    def test_alive_is_false_once_the_lease_is_gone(self):
        self.s.start()
        self.lease.alive_flag = False
        self.assertFalse(self.s.alive())

    def test_each_session_gets_its_own_page_and_never_pages_zero(self):
        self.s.start()
        self.assertIs(self.s._page(), self.s._page())
        self.assertIsNot(self.s._page(), self.s._runtime.context.pages[0])

    def test_close_releases_the_lease_before_the_page(self):
        order = []
        self.s.start()
        self.s._page()
        self.s._lease.close = lambda: order.append("lease")
        self.s._page_.close = lambda: order.append("page")
        self.s.close()
        self.assertEqual(order[:2], ["lease", "page"])

    def test_terminate_asks_the_broker_to_stop(self):
        self.s.start()
        with mock.patch.object(browser.browser_broker, "shutdown") as down:
            self.s.terminate()
        down.assert_called_once_with(self.lease.control_port, force=True)

    def test_reset_parks_only_its_own_page(self):
        self.s.start()
        own, first = self.s._page(), self.s._runtime.context.pages[0]
        self.s.reset()
        own.goto.assert_called_with("about:blank")
        first.goto.assert_not_called()

    def test_a_dead_engine_rebinds_and_retries_once(self):
        self.s.start()
        with mock.patch.object(self.s, "_goto",
                               side_effect=[browser.PlaywrightError("Target closed"), None]):
            self.s.page("https://example.org/a")
        self.assertEqual(browser._attach_engine.call_count, 2)
        self.stop.assert_called_once()  # the dead engine goes before the new one is bound


class SessionTest(SessionCase):
    def test_a_second_start_reuses_the_running_one(self):
        self.s.start()
        self.s.start()
        self.assertEqual(browser._attach_engine.call_count, 1)

    def test_the_mode_is_launched_for_a_broker_this_session_started(self):
        self.lease.owns = True
        self.s.start()
        self.assertEqual(self.s.mode, "launched")

    def test_no_lease_and_no_broker_is_mode_none(self):
        self.assertEqual(self.s.mode, "none")

    def test_alive_probes_the_broker_without_holding_it(self):
        paths.browser_session_file().write_text(json.dumps(
            {"pid": os.getpid(), "control_port": 4321, "cdp_port": 41_000}))
        with mock.patch.object(browser.browser_broker, "connect") as conn:
            self.assertTrue(self.s.alive())
        conn.return_value.close.assert_called_once()

    def test_alive_is_false_when_the_probe_fails(self):
        paths.browser_session_file().write_text(json.dumps(
            {"pid": os.getpid(), "control_port": 4321, "cdp_port": 41_000}))
        gone = browser.browser_broker.BrokerUnavailable("no")
        with mock.patch.object(browser.browser_broker, "connect", side_effect=gone):
            self.assertFalse(self.s.alive())

    def test_the_lease_carries_the_profile_it_was_configured_with(self):
        self.s = Session(profile="dedicated", profile_directory="Profile 1",
                         profile_source="config", pinned=True, lease_factory=self.factory)
        self.s.start()
        self.assertEqual(self.factory_kwargs["profile"], paths.browser_profile_dir())
        self.assertEqual(self.factory_kwargs["profile_directory"], "Profile 1")
        self.assertEqual(self.factory_kwargs["source"], "config")
        self.assertTrue(self.factory_kwargs["pinned"])

    def test_a_lease_from_an_older_broker_is_replaced(self):
        stale = FakeLease(owns=False)
        stale.version = 0
        leases = iter([stale, self.lease])

        def factory(**_kw):
            return next(leases)

        self.s = Session(lease_factory=factory)
        with mock.patch.object(browser.browser_broker, "shutdown") as down:
            self.s.start()
        down.assert_called_once_with(stale.control_port, force=True)
        self.assertEqual(self.s._lease.version, browser.browser_broker.PROTOCOL_VERSION)

    def test_an_older_broker_without_other_leases_is_replaced_even_if_it_owns_the_browser(self):
        # The rule is lease-count, not ownership: nobody else can read our protocol, and the
        # browser itself is found again by its port after the replacement.
        stale = FakeLease(owns=True)
        stale.version = 0
        leases = iter([stale, self.lease])

        def factory(**_kw):
            return next(leases)

        self.s = Session(lease_factory=factory)
        with mock.patch.object(browser.debug, "warn") as told, \
                mock.patch.object(browser.browser_broker, "status", return_value={"leases": 1}), \
                mock.patch.object(browser.browser_broker, "shutdown") as down:
            self.s.start()
        down.assert_called_once_with(stale.control_port, force=True)
        down.assert_called_once()
        told.assert_not_called()
        self.assertEqual(self.s._lease.version, browser.browser_broker.PROTOCOL_VERSION)

    def test_the_replaced_broker_is_waited_for_before_the_next_lease(self):
        # A shutdown reply is sent before the teardown runs; asking for a new broker at once
        # lands in the middle of the old one killing its browser.
        stale = FakeLease(owns=True)
        stale.version = 0
        order = []
        leases = iter([stale, self.lease])

        def factory(**_kw):
            order.append("lease")
            return next(leases)

        self.s = Session(lease_factory=factory)
        with mock.patch.object(browser.browser_broker, "status", return_value={"leases": 1}), \
                mock.patch.object(browser.browser_broker, "shutdown"), \
                mock.patch.object(browser, "_wait_replaced",
                                  side_effect=lambda *_a: order.append("wait")):
            self.s.start()
        self.assertEqual(order, ["lease", "wait", "lease"])

    def test_an_older_broker_someone_else_holds_is_kept_and_named_once(self):
        self.lease.version = 0
        with mock.patch.object(browser.debug, "warn") as told, \
                mock.patch.object(browser.browser_broker, "status", return_value={"leases": 2}), \
                mock.patch.object(browser.browser_broker, "shutdown") as down:
            self.s.start()
        down.assert_not_called()
        told.assert_called_once()

    def test_reset_without_a_browser_is_quiet(self):
        self.s.reset()

    def test_proxy_reaches_the_lease_factory(self):
        Session(proxy="http://127.0.0.1:7890", lease_factory=self.factory).start()
        self.assertEqual(self.factory_kwargs["proxy"], "http://127.0.0.1:7890")

    def test_close_when_never_started_is_quiet(self):
        self.s.close()

    def test_terminate_waits_for_a_forced_stop_to_be_over(self):
        self.s.start()
        with mock.patch.object(browser.browser_broker, "shutdown"), \
                mock.patch.object(browser, "_wait_replaced") as waited:
            self.s.terminate()
        waited.assert_called_once_with(self.lease.control_port, self.s._profile)

    def test_terminate_without_force_does_not_wait(self):
        self.s.start()
        with mock.patch.object(browser.browser_broker, "shutdown"), \
                mock.patch.object(browser, "_wait_replaced") as waited:
            self.s.terminate(force=False)
        waited.assert_not_called()

    def test_terminate_when_never_started_still_asks_the_broker(self):
        with mock.patch.object(browser.browser_broker, "shutdown") as down:
            self.s.terminate()
        down.assert_not_called()


    def test_a_dead_engine_with_nowhere_to_go_is_unavailable(self):
        # The retry is one attempt, not a loop: a browser that cannot come back is the copy's
        # failure, and the walk records it instead of unwinding the driver's own error.
        self.s.start()
        page = mock.MagicMock()
        page.goto.side_effect = browser.PlaywrightError("Target closed")
        with mock.patch.object(self.s, "_page", return_value=page), \
                mock.patch.object(browser, "_attach_engine",
                                  side_effect=browser.BrowserUnavailable("gone")), \
                self.assertRaises(browser.BrowserUnavailable):
            self.s.page("https://e.test/a")

    def test_a_stale_session_file_is_not_alive(self):
        paths.browser_session_file().write_text('{"pid": 999999, "profile": "/x"}')
        self.assertFalse(self.s.alive())

    def test_alive_is_false_once_closed(self):
        self.s.start()
        self.s.close()
        self.assertFalse(self.s.alive())


class _Handler(http.server.SimpleHTTPRequestHandler):
    """Serves ``*.pdf`` as an attachment (``*.inline.pdf`` renders in the viewer instead)."""

    def end_headers(self):
        if self.path.endswith(".pdf") and not self.path.endswith(".inline.pdf"):
            self.send_header("Content-Disposition", "attachment")
        super().end_headers()

    def log_message(self, *_args):
        pass


class SharedSessionTest(unittest.TestCase):
    """The session is shared *across processes*: `browser login` outlives itself.

    That is the whole point of the browser path (the clearance lives in the browser, not in a
    copied cookie), so the discovery file has to name something that survives the process that
    wrote it — the browser, not the CLI — and a later command has to be able to attach to it.
    """

    def setUp(self):
        if not any(shutil.which(binary) for binary in browser._CHROME_BINARIES):
            self.skipTest("no Chrome on this machine")
        try:
            import playwright.sync_api  # noqa: F401
        except ImportError:
            self.skipTest("playwright is not installed")
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        cache = os.environ.get("PLAYWRIGHT_BROWSERS_PATH") or str(
            os.path.join(os.path.expanduser("~"), ".cache", "ms-playwright"))
        self.env = mock.patch.dict(os.environ, {"XDG_DATA_HOME": self.tmp.name,
                                                "PYTHONPATH": REPO,
                                                "PLAYWRIGHT_BROWSERS_PATH": cache})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.session = Session(profile=paths.browser_profile_dir(), headless=True)
        # `terminate`, not `close`: three tests in this class each start a browser in a helper
        # subprocess, so nothing here owns one and `close` alone would leave one up per test.
        self.addCleanup(self._stop_session)
        self.port = 0
        handler = functools.partial(_Handler, directory=self.tmp.name)
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self.server.RequestHandlerClass.log_message = lambda *a: None
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}/"

    def test_a_session_outlives_the_process_that_started_it_and_is_attachable(self):
        started = subprocess.run([sys.executable, "-c", CHILD], cwd=REPO, env=dict(os.environ),
                                 capture_output=True, text=True, timeout=120)
        self.assertEqual(started.returncode, 0, started.stderr)
        record = json.loads(paths.browser_session_file().read_text())
        self.assertNotEqual(record["pid"], os.getpid(), "the pid must be the browser's")
        self.assertTrue(self.session.alive())
        self.assertEqual(self.session.page(self.url).status, 200)

    def _stop_session(self):
        """Stop the session, then wait out the browser process itself.

        Chromium writes its whole data dir into ``self.tmp`` (``XDG_DATA_HOME``), and its own
        exit can still be unlinking files after the control port is already free — long
        enough for ``tmp.cleanup``, which runs right behind this, to hit a file mid-unlink.
        """
        pid = getattr(self.session._lease, "browser_pid", None)
        self.session.terminate(force=True)
        deadline = time.monotonic() + 10.0
        while pid and browser_broker._pid_alive(pid) and time.monotonic() < deadline:
            time.sleep(0.05)

    def test_downloads_survive_the_attach(self):
        subprocess.run([sys.executable, "-c", CHILD], cwd=REPO, env=dict(os.environ),
                       capture_output=True, text=True, timeout=120, check=True)
        with open(os.path.join(self.tmp.name, "a.pdf"), "wb") as fh:
            fh.write(b"%PDF-1.4\n%fake\n")
        self.assertTrue(self.session.download(self.url + "a.pdf").startswith(b"%PDF"))

    def test_a_pdf_rendered_inline_is_read_from_the_response(self):
        subprocess.run([sys.executable, "-c", CHILD], cwd=REPO, env=dict(os.environ),
                       capture_output=True, text=True, timeout=120, check=True)
        with open(os.path.join(self.tmp.name, "b.inline.pdf"), "wb") as fh:
            fh.write(b"%PDF-1.4\n%inline\n")
        self.assertTrue(self.session.download(self.url + "b.inline.pdf").startswith(b"%PDF"))


class AliveProbeTest(unittest.TestCase):
    """A discovery file whose broker is gone must read as dead."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        env = mock.patch.dict(os.environ, {"XDG_DATA_HOME": self.tmp.name})
        env.start()
        self.addCleanup(env.stop)
        file = paths.browser_session_file()
        file.parent.mkdir(parents=True, exist_ok=True)
        self.file = file
        self.session = Session(headless=True)

    def test_a_control_port_nothing_answers_on_is_dead(self):
        self.file.write_text(json.dumps({"pid": os.getpid(), "control_port": 1,
                                         "cdp_port": 9333, "profile": "/x"}))
        self.assertFalse(self.session.alive())

    def test_no_discovery_file_is_dead(self):
        self.assertFalse(self.session.alive())


class WaitReplacedTest(unittest.TestCase):
    """``_wait_replaced`` ends on any answer that means the profile is free again."""

    def test_a_browser_that_is_still_there_ends_the_wait(self):
        with mock.patch.object(browser.browser_broker, "live_port", return_value=9333):
            browser._wait_replaced(1, "/x", timeout=1.0)

    def test_a_gone_broker_and_a_free_profile_end_the_wait(self):
        with mock.patch.object(browser.browser_broker, "live_port", return_value=None), \
                mock.patch.object(browser.browser_broker, "profile_holder", return_value=None), \
                mock.patch.object(browser.socket, "create_connection", side_effect=OSError):
            browser._wait_replaced(1, "/x", timeout=1.0)

    def test_a_profile_someone_still_holds_runs_the_clock_out(self):
        # A broker that is leaving but a browser still up: the loop polls until the deadline
        # instead of asking the next broker too early.
        clock = iter([0.0, 0.0, 0.6, 1.2])
        with mock.patch.object(browser.browser_broker, "live_port", return_value=None), \
                mock.patch.object(browser.browser_broker, "profile_holder", return_value=4242), \
                mock.patch.object(browser.socket, "create_connection", side_effect=OSError), \
                mock.patch.object(browser.time, "monotonic", lambda: next(clock)), \
                mock.patch.object(browser.time, "sleep") as slept:
            browser._wait_replaced(1, "/x", timeout=1.0)
        self.assertTrue(slept.called)


class MissingPlaywrightTest(unittest.TestCase):
    def test_the_error_names_the_install_command(self):
        # Reached in-process: the broker would be a child with its own imports, where the
        # ``sys.modules`` patch below does not reach.
        with mock.patch.dict(sys.modules, {"playwright.sync_api": None}), \
                mock.patch.dict(os.environ, {"XDG_DATA_HOME": tempfile.mkdtemp()}), \
                self.assertRaises(Exception) as ctx:
            browser.browser_broker._bundled_binary()
        self.assertIn("install", str(ctx.exception).lower())
