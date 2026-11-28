"""The broker's control port: one line per command, EOF is a released lease."""
import io
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from litcli import browser_broker as bb, browser_client, paths
from tests.broker_case import BrokerCase, _backend_from, _hold, _line


class BrokerTest(BrokerCase):
    def test_hello_answers_the_cdp_port_and_becomes_a_lease(self):
        # The connection is kept, not closed like `_line` does: the lease ends with the socket,
        # and a closed one may already be gone by the time the count is read.
        with self._launch() as (b, port):
            s = _hold(port)
            try:
                self.assertEqual(b.leases, 1)
            finally:
                s.close()
        # _hold's answer is the same reply `connect` reads; its fields are covered next.

    def test_the_hello_reply_carries_the_port_and_ownership(self):
        with self._launch() as (_b, port):
            answer = _line(port, {"cmd": "hello", "version": bb.PROTOCOL_VERSION,
                                  "headless": True, "pid": 1})
            self.assertEqual(answer["cdp_port"], 41_000)
            self.assertTrue(answer["owns"])

    def test_hello_names_the_browser_pid_beside_the_broker_pid(self):
        # "close the window to end it" has to name the window: the broker's own pid goes with
        # the broker, and the window outlives it.
        with self._launch(backend=lambda: bb.Backend(41_000, True, None, 4242)) as (_b, port):
            answer = _line(port, {"cmd": "hello", "version": bb.PROTOCOL_VERSION,
                                  "headless": False, "pid": 1})
            self.assertEqual(answer["browser_pid"], 4242)
            self.assertEqual(answer["broker_pid"], os.getpid())

    def test_connect_carries_the_browser_pid_to_the_lease(self):
        # `browser stop` prints this pid. Without it the message falls back to the broker's own,
        # which dies with the stop, so the reader is handed a pid that is already gone.
        with self._launch(backend=lambda: bb.Backend(41_000, True, None, 4242)) as (_b, port):
            lease = bb.connect(port, headless=False)
            try:
                self.assertEqual(lease.browser_pid, 4242)
            finally:
                lease.close()

    def test_closing_the_hello_connection_releases_the_lease(self):
        with self._launch() as (b, port):
            s = _hold(port)
            self.assertEqual(b.leases, 1)
            s.close()
            for _ in range(100):
                if b.leases == 0:
                    break
                time.sleep(0.02)
            self.assertEqual(b.leases, 0)

    def test_an_unknown_command_is_one_error_line_and_the_others_survive(self):
        with self._launch() as (_b, port):
            self.assertIn("error", _line(port, {"cmd": "wat"}))
            lease = _hold(port)
            status = _line(port, {"cmd": "status"})
            self.assertEqual(status["leases"], 1)
            self.assertEqual(status["profile"], str(paths.browser_profile_dir()))
            lease.close()

    def test_a_dead_attached_browser_is_replaced_before_the_next_lease_is_answered(self):
        # The user closed the window this broker had attached to. Nothing else notices, so
        # without a look here every later command binds the stale port and fails, and the
        # broker keeps serving the corpse until it idles out.
        stops = []
        answers = iter([bb.Backend(41_001, False, lambda: stops.append("old")),
                        bb.Backend(41_002, True, lambda: stops.append("new"), 777)])
        with mock.patch.object(bb, "cdp_ready",
                               side_effect=lambda port, timeout=0.5: port == 41_002), \
                self._launch(backend=lambda: next(answers), idle_minutes=0) as (_b, port):
            answer = _line(port, {"cmd": "hello", "version": bb.PROTOCOL_VERSION,
                                  "headless": True, "pid": 1})
            live = bb.read_session()["cdp_port"]
        self.assertEqual(answer["cdp_port"], 41_002)
        self.assertTrue(answer["owns"])
        # The dead attach is detached; the new backend's own stop runs at the broker's teardown.
        self.assertEqual(stops, ["old", "new"])
        self.assertEqual(live, 41_002)

    def test_teardown_stops_the_browser_before_the_discovery_file_goes(self):
        # The file is what a client follows. Gone first, the client starts a new broker which
        # finds the old browser still answering and attaches to it -- and the old one is killed
        # a moment later, leaving the new broker on a corpse.
        seen = []

        def stop():
            seen.append(bb.read_session() is not None)

        with self._launch(backend=lambda: bb.Backend(41_000, True, stop), idle_minutes=0) as (_b, _port):
            pass
        self.assertEqual(seen, [True])
        self.assertIsNone(bb.read_session())

    def test_teardown_holds_the_profile_lock_while_the_browser_goes(self):
        # A client's "read the file, take the lock, start if gone" must not run mid-teardown.
        held = []

        def stop():
            def probe():
                try:
                    with bb.profile_lock(paths.browser_profile_dir(), timeout=0.2):
                        held.append("free")
                except TimeoutError:
                    held.append("locked")
            t = threading.Thread(target=probe)
            t.start()
            t.join()

        with self._launch(backend=lambda: bb.Backend(41_000, True, stop), idle_minutes=0) as (_b, _port):
            pass
        self.assertEqual(held, ["locked"])

    def test_status_also_looks_at_a_browser_that_died(self):
        answers = iter([bb.Backend(41_001, False, None), bb.Backend(41_002, True, None, 7)])
        with mock.patch.object(bb, "cdp_ready",
                               side_effect=lambda port, timeout=0.5: port == 41_002), \
                self._launch(backend=lambda: next(answers), idle_minutes=0) as (_b, port):
            self.assertEqual(_line(port, {"cmd": "status"})["cdp_port"], 41_002)

    def test_status_names_the_profile_directory(self):
        with self._launch(profile_directory="Profile 1") as (_b, port):
            self.assertEqual(_line(port, {"cmd": "status"})["profile_directory"], "Profile 1")

    def test_a_browser_that_cannot_start_is_a_message_not_a_traceback(self):
        # The broker is spawned detached, so its stderr is a pipe nobody reads: an exception
        # escaping ``main`` prints nothing and the client's only clue is an empty pipe. The
        # exit code and the sentence are what the client turns into the user's error.
        def boom():
            raise bb.BrowserUnavailable("no display here for a window")

        b = bb.Broker(profile=paths.browser_profile_dir(), backend=boom)
        b.bind("127.0.0.1", 0)
        err = io.StringIO()
        with mock.patch.object(bb.sys, "stderr", err):
            self.assertEqual(b.serve(), 2)
        self.assertIn("no display here for a window", err.getvalue())
        self.assertTrue(b.exited)

    def test_a_slow_answer_is_not_a_dead_browser(self):
        # A busy browser can take longer than half a second to answer /json/version without
        # being gone (a page loading, a renderer stalled). One short probe would replace a
        # perfectly good browser, and a replacement on the user's own profile means a relaunch.
        calls = []

        def ready(port, timeout=0.5):
            calls.append(timeout)
            return len(calls) > 1

        with mock.patch.object(bb, "cdp_ready", side_effect=ready), \
                self._launch(backend=lambda: bb.Backend(41_001, False, None),
                             idle_minutes=0) as (_b, port):
            self.assertEqual(_line(port, {"cmd": "status"})["cdp_port"], 41_001)
        self.assertEqual(calls, [0.5, 2.0])  # the second look waits longer

    def test_a_temporarily_held_profile_gets_a_second_try_before_the_broker_leaves(self):
        # The old browser is still letting go of the lock, or the user is opening Chrome this
        # very second. Leaving on the first refusal kills the broker every in-flight client is
        # attached to, over a hold that clears a moment later.
        backend = _backend_from(bb.Backend(41_001, True, None),     # up, then dies
                                bb.ProfileBusy(bb._BUSY_SENTENCE),  # the name is briefly taken
                                bb.Backend(41_002, True, None, 9))
        with mock.patch.object(bb.sys, "stderr", io.StringIO()), \
                mock.patch.object(bb, "cdp_ready",
                                  side_effect=lambda port, timeout=0.5: port == 41_002), \
                mock.patch.object(bb, "_HOLD_SETTLE", 0.05), \
                self._launch(backend=backend, idle_minutes=0) as (_b, port):
            self.assertEqual(_line(port, {"cmd": "status"})["cdp_port"], 41_002)
            self.assertEqual(bb.read_session()["cdp_port"], 41_002)

    def test_a_failed_relaunch_says_why_before_the_broker_leaves(self):
        # Otherwise the client is left with "did not answer" and knows nothing about the cause,
        # which is the same silence the traceback gave, only shorter.
        backend = _backend_from(bb.Backend(41_001, True, None),
                                bb.BrowserUnavailable("no usable browser here"),
                                bb.BrowserUnavailable("no usable browser here"))
        err = io.StringIO()
        with mock.patch.object(bb.sys, "stderr", err), \
                mock.patch.object(bb, "cdp_ready", return_value=False), \
                mock.patch.object(bb, "_HOLD_SETTLE", 0.05), \
                self._launch(backend=backend, idle_minutes=0) as (_b, port):
            _line(port, {"cmd": "status"})
        self.assertIn("no usable browser here", err.getvalue())
        self.assertEqual(err.getvalue().count("no usable browser here"), 1)

    def test_teardown_kills_only_a_headless_browser_it_started(self):
        # `browser stop`'s contract: our own headless browser goes, a window of ours is left
        # for the user to close, and a browser we merely attached to is never touched.
        cases = [(True, True, True), (True, False, False), (False, True, False)]
        for owns, headless, killed in cases:
            with self.subTest(owns=owns, headless=headless):
                with mock.patch.object(bb.os, "kill") as kill, \
                        mock.patch.object(bb, "_wait_gone"), \
                        self._launch(backend=lambda owns=owns: bb.Backend(
                            41_000, owns, None, 4242),
                            headless=headless, idle_minutes=0) as (_b, _port):
                    pass
                self.assertEqual(kill.called, killed)
                if killed:
                    kill.assert_called_once_with(4242, bb._KILL)

    def test_the_hello_waits_out_a_heal(self):
        # ``hello`` heals first, and a heal may relaunch the browser: that takes as long as a
        # cold launch, far longer than the 2 s that is enough for a broker that has nothing to
        # do. The read timeout for the hello is the heal budget, not a guess.
        sock = mock.Mock()
        reader = mock.Mock()
        reader.readline.return_value = json.dumps({"cdp_port": 41_000}).encode()
        with mock.patch.object(browser_client, "_conn", return_value=(sock, reader)):
            lease = bb.connect(41999, headless=True)
        lease.close()
        timeouts = [c.args[0] for c in sock.settimeout.call_args_list]
        self.assertTrue(any(t >= bb._READY_TIMEOUT for t in timeouts), timeouts)

    def test_the_hello_budget_covers_the_worst_case_heal(self):
        # Two attempts, each a lock wait plus a full launch, plus the settle between them: a
        # hello that gave up sooner would time out a heal that is still within its own budget.
        worst = 2 * (bb._READY_TIMEOUT + bb._LOCK_WAIT) + bb._HOLD_SETTLE
        self.assertGreaterEqual(bb._HELLO_TIMEOUT, worst)

    def test_a_lease_status_waits_out_a_heal(self):
        # ``status`` heals too, and the broker serves one connection at a time: during a heal
        # this lease's own check waits as long as possible, otherwise a healthy broker reads as
        # dead and the caller burns its one retry.
        sock = mock.Mock()
        reader = mock.Mock()
        reader.readline.return_value = b'{"ok": true}\n'
        lease = bb.Lease(sock, reader, 41999, 41_000, True, False, bb.PROTOCOL_VERSION, True,
                         None)
        self.assertTrue(lease.live())
        self.assertEqual(sock.settimeout.call_args.args[0], bb._HELLO_TIMEOUT)

    def test_a_status_call_waits_as_long_as_a_hello(self):
        # ``status`` is what `_others_on` asks to decide a replacement; on the 2 s default a
        # heal would time out and the broker would be replaced under its own clients.
        self.assertEqual(bb.status.__kwdefaults__["timeout"], bb._HELLO_TIMEOUT)

    def test_a_hello_can_skip_the_heal(self):
        # `browser stop` is about to end this session. Healing first would relaunch a browser
        # the user has just closed -- a window popping up during a stop -- only for the stop to
        # take it down again; the stale pid it reports is the fact stop wants. The backend here
        # can be called once, so a heal would be a second call and blow up.
        backend = _backend_from(bb.Backend(41_000, True, None, 4242))
        with mock.patch.object(bb, "cdp_ready", return_value=False), \
                self._launch(backend=backend, idle_minutes=0) as (_b, port):
            lease = bb.connect(port, headless=True, heal=False)
            try:
                self.assertEqual(lease.browser_pid, 4242)
            finally:
                lease.close()

    def test_a_heal_that_stays_busy_answers_with_the_busy_sentence(self):
        # Both attempts finding the profile held is not the same as a dead browser: the client
        # should hear the sentence that says what to do (close Chrome, or restart it with a
        # debugging port), not the generic "gone".
        busy = "your Chrome is already running on this profile without a debugging port"
        backend = _backend_from(bb.Backend(41_002, True, None),
                                bb.ProfileBusy(busy), bb.ProfileBusy(busy))
        with mock.patch.object(bb, "cdp_ready", return_value=False), \
                mock.patch.object(bb, "_HOLD_SETTLE", 0.05), \
                mock.patch.object(bb.sys, "stderr", io.StringIO()), \
                self.assertRaises(bb.BrokerUnavailable) as caught, \
                self._launch(backend=backend, idle_minutes=0) as (_b, port):
            bb.status(port)
        self.assertIn("without a debugging port", str(caught.exception))

    def test_a_busy_sentence_is_printed_once_not_twice(self):
        # Both the non-quiet attempt and the close-out print it today; the broker's stderr is
        # only read while it is attached, and the same line twice reads like two problems.
        busy = "your Chrome is already running on this profile without a debugging port"
        backend = _backend_from(bb.Backend(41_002, True, None), bb.ProfileBusy(busy),
                                bb.ProfileBusy(busy))
        said = io.StringIO()
        with mock.patch.object(bb, "cdp_ready", return_value=False), \
                mock.patch.object(bb, "_HOLD_SETTLE", 0.05), \
                mock.patch.object(bb.sys, "stderr", said), \
                self.assertRaises(bb.BrokerUnavailable), \
                self._launch(backend=backend, idle_minutes=0) as (_b, port):
            bb.status(port)
        self.assertEqual(said.getvalue().count(busy), 1)

    def test_an_empty_busy_reason_is_still_a_refusal(self):
        # `_error_of` reads an empty string as "no error", so an empty reason would answer a
        # dict without a port and the client would die on the missing key instead.
        backend = _backend_from(bb.Backend(41_002, True, None), bb.ProfileBusy(""),
                                bb.ProfileBusy(""))
        with mock.patch.object(bb, "cdp_ready", return_value=False), \
                mock.patch.object(bb, "_HOLD_SETTLE", 0.05), \
                mock.patch.object(bb.sys, "stderr", io.StringIO()), \
                self.assertRaises(bb.BrokerUnavailable) as caught, \
                self._launch(backend=backend, idle_minutes=0) as (_b, port):
            bb.connect(port, headless=True)
        self.assertIn("the browser is gone", str(caught.exception))

    def test_a_failed_heal_answers_with_its_reason(self):
        # The broker leaves after a failed heal; without the reason on the reply the client
        # attaches to the port of the browser that is gone and reports only that.
        backend = _backend_from(bb.Backend(41_001, True, None),
                                bb.BrowserUnavailable("no usable browser here"),
                                bb.BrowserUnavailable("no usable browser here"))
        err = io.StringIO()
        with mock.patch.object(bb.sys, "stderr", err), \
                mock.patch.object(bb, "cdp_ready", return_value=False), \
                mock.patch.object(bb, "_HOLD_SETTLE", 0.05), \
                self.assertRaises(bb.BrokerUnavailable) as caught, \
                self._launch(backend=backend, idle_minutes=0) as (_b, port):
            bb.status(port)
        self.assertIn("no usable browser here", str(caught.exception))


class LifecycleTest(BrokerTest):
    def setUp(self):
        super().setUp()
        self.clock = mock.Mock(return_value=1000.0)

    def test_the_discovery_file_is_written_private_and_complete(self):
        with self._launch(clock=self.clock) as (_b, port):
            info = json.loads(paths.browser_session_file().read_text())
            self.assertEqual(info["control_port"], port)
            self.assertEqual(info["leases"], 0)
            self.assertFalse(info["pinned"])
            self.assertEqual(info["pid"], os.getpid())
            if not paths._IS_WINDOWS:  # Windows has no POSIX bits; it reports 0o666 either way
                self.assertEqual(paths.browser_session_file().stat().st_mode & 0o777, 0o600)

    def test_a_reader_never_sees_half_a_written_session_file(self):
        with self._launch(clock=self.clock) as (b, port):
            seen = []
            real_dump = json.dump

            def dump(obj, fh, **kw):
                try:
                    seen.append(paths.browser_session_file().read_text())
                except FileNotFoundError:
                    seen.append(None)
                return real_dump(obj, fh, **kw)

            with mock.patch.object(bb.json, "dump", side_effect=dump):
                b._write_session(b._be)
            self.assertTrue(seen)
            for text in seen:
                self.assertIsInstance(json.loads(text), dict)
            self.assertEqual(bb.read_session()["control_port"], port)
            self.assertFalse(paths.browser_session_file().with_name(
                paths.browser_session_file().name + ".tmp").exists())

    def test_an_idle_broker_exits_and_a_pinned_one_does_not(self):
        for pinned, expected in ((False, True), (True, False)):
            self.clock.return_value = 1000.0
            with self._launch(clock=self.clock, pinned=pinned) as (b, _port):
                self.clock.return_value = 1000.0 + 11 * 60
                b.tick()
                self.assertEqual(b.exited, expected)

    def test_zero_idle_minutes_never_exits(self):
        with self._launch(clock=self.clock, idle_minutes=0) as (b, _port):
            self.clock.return_value = 10**6
            b.tick()
            self.assertFalse(b.exited)

    def test_an_idle_exit_backs_off_when_the_lock_is_busy(self):
        with self._launch(clock=self.clock) as (b, _port):
            self.clock.return_value = 1000.0 + 11 * 60
            with mock.patch.object(bb, "profile_lock", side_effect=TimeoutError):
                b.tick()
            self.assertFalse(b.exited)

    def test_shutdown_waits_for_leases_unless_forced(self):
        with self._launch() as (_b, port):
            lease = _hold(port)
            self.assertFalse(_line(port, {"cmd": "shutdown", "force": False})["stopped"])
            self.assertTrue(_line(port, {"cmd": "shutdown", "force": True})["stopped"])
            lease.close()

    def test_pin_sets_and_clears(self):
        with self._launch() as (_b, port):
            self.assertTrue(_line(port, {"cmd": "pin"})["pinned"])
            self.assertFalse(_line(port, {"cmd": "pin", "pinned": False})["pinned"])

    def test_the_lock_is_exclusive(self):
        with bb.profile_lock(paths.browser_profile_dir()), \
                self.assertRaises(TimeoutError), \
                bb.profile_lock(paths.browser_profile_dir(), timeout=0.2):
            pass


class MainEntryTest(unittest.TestCase):
    """The module's own entry point, the way production spawns it: ``python -m``."""

    def test_a_failed_launch_leaves_a_message_not_a_traceback(self):
        # `-m` runs this file as __main__, a second module holding a second copy of every
        # class, while relative imports get the package's copies back. An except clause in the
        # __main__ copy then does not match what `prepare` raises, and the failure escapes as a
        # traceback on a stderr pipe nobody reads.
        try:
            import playwright  # noqa: F401
        except ImportError:
            self.skipTest("playwright is not installed")
        repo = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as home:
            env = {**os.environ, "PATH": str(Path(home) / "nobin"),
                   "XDG_DATA_HOME": str(Path(home) / "data"),
                   "PLAYWRIGHT_BROWSERS_PATH": str(Path(home) / "nobrowsers")}
            proc = subprocess.run(
                [sys.executable, "-m", "litcli.browser_broker",
                 "--profile", str(Path(home) / "prof"), "--headless"],
                cwd=repo, env=env, capture_output=True, text=True, timeout=180)
        self.assertEqual(proc.returncode, 2, proc.stderr)
        self.assertIn("could not start", proc.stderr)
        self.assertNotIn("Traceback", proc.stderr)
