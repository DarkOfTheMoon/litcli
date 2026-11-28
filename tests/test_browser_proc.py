"""The broker's process side: launch, discovery, ports, reaping, the lock, the CDP probe.

``bb`` is :mod:`litcli.browser_proc` here, not the broker module: every patch below has to
land on the module whose globals the function under test reads.
"""
import os
import socket
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from litcli import browser_broker, browser_client, browser_proc as bb, paths
from tests.broker_case import BrokerCase


def _fake_chrome(port: int = 4321, *, announce: bool = True):
    """A Popen stand-in that behaves like Chrome: announces its port, then stays up.

    ``announce=False`` is the older shape: no line on stderr, the port only in the file.
    """
    def popen(argv, **_kw):
        child = mock.Mock(pid=4242, poll=mock.Mock(return_value=None))
        child.stderr = iter(
            [b"warn\n",
             f"DevTools listening on ws://127.0.0.1:{port}/devtools/browser/u\n".encode()]
            if announce else [])
        if not announce:
            (paths.browser_profile_dir() / "DevToolsActivePort").write_text(
                f"{port}\n/devtools/browser/x\n", encoding="utf-8")
        return child
    return popen


class PrepareTest(BrokerCase):
    def setUp(self):
        super().setUp()
        paths.browser_profile_dir().mkdir(parents=True, exist_ok=True)

    def test_a_live_devtools_port_is_attached_without_launching(self):
        (paths.browser_profile_dir() / "DevToolsActivePort").write_text("5555\n/x\n")
        with mock.patch.object(bb, "cdp_ready", return_value=True) as ready, \
                mock.patch.object(bb, "_attach_engine", return_value=(object(), None)):
            out = bb.prepare(paths.browser_profile_dir(), True, None, None, None)
        self.assertFalse(out.owns)
        self.assertEqual(out.port, 5555)
        self.assertEqual(ready.call_args.args[0], 5555)

    def test_a_stale_port_file_is_not_attached(self):
        (paths.browser_profile_dir() / "DevToolsActivePort").write_text("5555\n/x\n")
        with mock.patch.object(bb, "cdp_ready", return_value=False), \
                mock.patch.object(bb, "profile_holder", return_value=None), \
                mock.patch.object(bb, "_binary", return_value=("/bin/true", False)), \
                mock.patch.object(bb, "_launch_detached",
                                  return_value=bb.BrowserRuntime(7123, None)) as launch:
            bb.prepare(paths.browser_profile_dir(), True, None, None, None)
        launch.assert_called_once()

    def test_a_held_profile_without_a_port_raises_the_exact_sentence(self):
        with mock.patch.object(bb, "_HOLD_SETTLE", 0.1), \
                mock.patch.object(bb, "live_port", return_value=None), \
                mock.patch.object(bb, "profile_holder", return_value=4242), \
                self.assertRaises(bb.ProfileBusy) as ctx:
            bb.prepare(paths.browser_profile_dir(), True, None, None, None)
        self.assertEqual(ctx.exception.exit_code, 1)
        self.assertEqual(str(ctx.exception), bb._BUSY_SENTENCE)

    def test_a_holder_that_clears_itself_is_waited_for_instead_of_reported(self):
        # The browser being replaced takes a moment to go; a replacement broker arrives in the
        # middle of it and must not call a dying browser "yours, close it".
        gone = iter([4242, 4242, None])

        def holder(_profile):
            return next(gone, None)

        with mock.patch.object(bb, "live_port", return_value=None), \
                mock.patch.object(bb, "profile_holder", side_effect=holder), \
                mock.patch.object(bb, "_reap"), \
                mock.patch.object(bb, "_binary", return_value=("/bin/true", False)), \
                mock.patch.object(bb, "_launch_detached",
                                  return_value=bb.BrowserRuntime(7123, None)) as launch:
            bb.prepare(paths.browser_profile_dir(), True, None, None, None)
        launch.assert_called_once()

    def test_the_profile_directory_and_headless_flag_reach_the_command_line(self):
        with mock.patch.object(bb.subprocess, "Popen", side_effect=_fake_chrome()) as popen, \
                mock.patch.object(bb, "cdp_ready", return_value=True), \
                mock.patch.object(bb, "_attach_engine", return_value=(object(), None)):
            bb._launch_detached("/bin/true", paths.browser_profile_dir(), True, None, "Profile 1")
        argv = popen.call_args.args[0]
        self.assertIn("--profile-directory=Profile 1", argv)
        self.assertIn("--headless=new", argv)

    def test_the_profile_is_always_named_even_when_it_is_the_platform_default(self):
        # A headless Chrome started without --user-data-dir takes a throwaway scoped_dir
        # instead of its default one, and with it an empty cookie store: the user's sign-ins
        # are not there. Only naming the directory points the browser at their real profile.
        with mock.patch.object(bb.paths, "user_browser_profile_dir",
                               return_value=paths.browser_profile_dir()), \
                mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": ""}), \
                mock.patch.object(bb.subprocess, "Popen", side_effect=_fake_chrome()) as popen, \
                mock.patch.object(bb, "cdp_ready", return_value=True), \
                mock.patch.object(bb, "_attach_engine", return_value=(object(), None)):
            bb._launch_detached("/bin/true", paths.browser_profile_dir(), True, None, "Default")
        argv = popen.call_args.args[0]
        self.assertIn(f"--user-data-dir={paths.browser_profile_dir()}", argv)

    def test_any_other_profile_is_named_too(self):
        with mock.patch.object(bb.subprocess, "Popen", side_effect=_fake_chrome()) as popen, \
                mock.patch.object(bb, "cdp_ready", return_value=True), \
                mock.patch.object(bb, "_attach_engine", return_value=(object(), None)):
            bb._launch_detached("/bin/true", Path("/tmp/some-profile"), True, None, "Default")
        self.assertIn(f"--user-data-dir={Path('/tmp/some-profile')}", popen.call_args.args[0])

    def test_the_users_own_profile_child_gets_a_private_config_home(self):
        # Naming the default directory is not enough: Chrome refuses a debugging port while
        # --user-data-dir resolves to its platform default, and it works that default out from
        # XDG_CONFIG_HOME. A private XDG for the child makes the named path non-default again;
        # the cookie store is still the named, real one.
        with mock.patch.object(bb.paths, "user_browser_profile_dir",
                               return_value=paths.browser_profile_dir()), \
                mock.patch.dict(os.environ,
                                {"XDG_CONFIG_HOME": "/nowhere",
                                 "XDG_DATA_HOME": self._home.name}), \
                mock.patch.object(bb.subprocess, "Popen", side_effect=_fake_chrome()) as popen, \
                mock.patch.object(bb, "cdp_ready", return_value=True), \
                mock.patch.object(bb, "_attach_engine", return_value=(object(), None)):
            bb._launch_detached("/bin/true", paths.browser_profile_dir(), True, None, None)
            env = popen.call_args.kwargs["env"]
            self.assertEqual(env["XDG_CONFIG_HOME"], str(paths.browser_private_xdg()))
            self.assertNotEqual(env["XDG_CONFIG_HOME"], "/nowhere")
            # It is the child's copy that changes; this process keeps its own environment,
            # and a data home of the caller's would move the browser's state along with it.
            self.assertEqual(os.environ["XDG_CONFIG_HOME"], "/nowhere")
        self.assertNotIn("XDG_DATA_HOME", env)

    def test_another_profile_child_keeps_the_inherited_environment(self):
        # The dedicated directory is nobody's default, so the port opens there without any
        # help and the child's environment is left exactly as it was.
        with mock.patch.object(bb.subprocess, "Popen", side_effect=_fake_chrome()) as popen, \
                mock.patch.object(bb, "cdp_ready", return_value=True), \
                mock.patch.object(bb, "_attach_engine", return_value=(object(), None)):
            bb._launch_detached("/bin/true", paths.browser_profile_dir(), True, None, None)
        self.assertIsNone(popen.call_args.kwargs["env"])

    def test_a_browser_that_never_opens_a_port_is_killed(self):
        # Left alive it sits on the profile with a SingletonLock and no DevToolsActivePort:
        # nothing can attach, the next launch reads a busy profile, and `browser stop` says
        # "no session" because no session file was ever written.
        with mock.patch.object(bb, "_READY_TIMEOUT", 0.3), \
                mock.patch.object(bb, "cdp_ready", return_value=False), \
                mock.patch.object(bb.subprocess, "Popen", side_effect=_fake_chrome()), \
                mock.patch.object(bb.os, "kill") as kill, \
                self.assertRaises(bb.BrowserUnavailable):
            bb._launch_detached("/bin/true", paths.browser_profile_dir(), True, None, None)
        kill.assert_called_once_with(4242, bb._KILL)

    def test_the_broker_child_can_import_the_package_from_any_directory(self):
        # `./bin/litcli` is run from wherever the user stands, and the child is
        # `python -m litcli.browser_broker`: its search path starts at the cwd. Without the
        # package root handed to it, a command run from another directory spawns a broker
        # that dies on the import before serving one call.
        before = os.getcwd()
        with tempfile.TemporaryDirectory() as elsewhere:
            os.chdir(elsewhere)
            try:
                # An inherited PYTHONPATH would smuggle the root in and hide the defect;
                # emptied, only what `_spawn_broker` hands the child can make the import work.
                with mock.patch.dict(os.environ, {"PYTHONPATH": ""}):
                    proc = browser_client._spawn_broker(
                        [sys.executable, "-m", "litcli.browser_broker", "--help"])
                    self.assertEqual(proc.wait(timeout=60), 0)
            finally:
                os.chdir(before)   # the temporary directory is gone by the time it would exit

    def test_the_channel_and_proxy_reach_prepare(self):
        # `[browser].channel` and `[network].proxy` are parsed by main() and handed on; dropping
        # them starts the bundled Chromium on a direct connection while the request path leaves
        # by the proxy, and a clearance is bound to the IP it was earned on.
        with mock.patch.object(bb, "prepare",
                               return_value=bb.Backend(1, True, None)) as prep:
            broker = browser_broker.Broker(profile=paths.browser_profile_dir(), channel="google-chrome",
                               proxy="http://127.0.0.1:7890")
            broker._bring_up()
        prep.assert_called_once_with(broker.profile, broker.headless, broker.profile_directory,
                                     "google-chrome", "http://127.0.0.1:7890")

    def test_main_hands_the_channel_and_proxy_to_the_broker(self):
        with mock.patch.object(browser_broker, "Broker") as made:
            made.return_value.serve.return_value = 0
            self.assertEqual(browser_broker.main(["--profile", "/p", "--channel", "google-chrome",
                                      "--proxy", "http://p:1"]), 0)
        self.assertEqual(made.call_args.kwargs["channel"], "google-chrome")
        self.assertEqual(made.call_args.kwargs["proxy"], "http://p:1")

    def test_the_users_own_profile_is_started_headless_even_when_a_window_was_asked_for(self):
        # A visible Chrome gives no debugging port on the platform default data directory, and
        # the user's own profile is that directory. Without a port there is no session at all,
        # so the shared browser on it is always hidden; `browser login` is how a window opens.
        with mock.patch.object(bb.paths, "user_browser_profile_dir",
                               return_value=paths.browser_profile_dir()):
            broker = browser_broker.Broker(profile=paths.browser_profile_dir(), headless=False)
        self.assertTrue(broker.headless)

    def test_a_dedicated_profile_stays_headed_when_asked(self):
        with mock.patch.object(bb.paths, "user_browser_profile_dir",
                               return_value=Path("/nowhere/at/all")):
            broker = browser_broker.Broker(profile=paths.browser_profile_dir(), headless=False)
        self.assertFalse(broker.headless)

    def test_the_debugging_port_is_left_to_chrome_and_read_back_from_the_file(self):
        # Chrome writes DevToolsActivePort only when the port is left at 0. A port we pick
        # leaves no file behind, so nothing could find the browser again after a broker kill.
        with mock.patch.object(bb.subprocess, "Popen", side_effect=_fake_chrome()) as popen, \
                mock.patch.object(bb, "cdp_ready", side_effect=lambda port, **_: port == 4321), \
                mock.patch.object(bb, "_attach_engine", return_value=(object(), None)):
            out = bb._launch_detached("/bin/true", paths.browser_profile_dir(), True, None, None)
        self.assertIn("--remote-debugging-port=0", popen.call_args.args[0])
        self.assertEqual(out.port, 4321)

    def test_the_announced_port_is_used_even_with_a_stale_file_beside_it(self):
        # Only the first browser on a data directory writes DevToolsActivePort; the user's own
        # directory is shared with whatever else is open, so the announcement is the source.
        paths.browser_profile_dir().joinpath("DevToolsActivePort").write_text(
            "9999\n/devtools/browser/old\n", encoding="utf-8")
        with mock.patch.object(bb.subprocess, "Popen", side_effect=_fake_chrome()), \
                mock.patch.object(bb, "cdp_ready", side_effect=lambda port, **_: port == 4321), \
                mock.patch.object(bb, "_attach_engine", return_value=(object(), None)):
            out = bb._launch_detached("/bin/true", paths.browser_profile_dir(), True, None, None)
        self.assertEqual(out.port, 4321)

    def test_a_browser_that_does_not_announce_is_still_found_by_its_file(self):
        with mock.patch.object(bb.subprocess, "Popen",
                               side_effect=_fake_chrome(announce=False)), \
                mock.patch.object(bb, "cdp_ready", side_effect=lambda port, **_: port == 4321), \
                mock.patch.object(bb, "_attach_engine", return_value=(object(), None)):
            out = bb._launch_detached("/bin/true", paths.browser_profile_dir(), True, None, None)
        self.assertEqual(out.port, 4321)

    def test_the_launch_writes_its_port_where_the_next_command_looks(self):
        marker = paths.browser_profile_dir() / "DevToolsActivePort"
        with mock.patch.object(bb.subprocess, "Popen", side_effect=_fake_chrome()), \
                mock.patch.object(bb, "cdp_ready", side_effect=lambda port, **_: port == 4321), \
                mock.patch.object(bb, "_attach_engine", return_value=(object(), None)):
            bb._launch_detached("/bin/true", paths.browser_profile_dir(), True, None, None)
        self.assertEqual(marker.read_text().splitlines()[0], "4321")

    def test_a_port_file_from_before_the_launch_is_not_taken_for_the_new_port(self):
        paths.browser_profile_dir().joinpath("DevToolsActivePort").write_text(
            "9999\n/devtools/browser/old\n", encoding="utf-8")
        with mock.patch.object(bb.subprocess, "Popen", side_effect=_fake_chrome()), \
                mock.patch.object(bb, "cdp_ready", side_effect=lambda port, **_: port == 4321), \
                mock.patch.object(bb, "_attach_engine", return_value=(object(), None)):
            out = bb._launch_detached("/bin/true", paths.browser_profile_dir(), True, None, None)
        self.assertEqual(out.port, 4321)

    def test_without_any_chrome_the_bundled_browser_is_launched(self):
        with mock.patch.object(bb.shutil, "which", return_value=None), \
                mock.patch.object(bb, "_bundled_binary", return_value="/b/chrome"), \
                mock.patch.object(bb, "live_port", return_value=None), \
                mock.patch.object(bb, "profile_holder", return_value=None), \
                mock.patch.object(bb, "_launch_detached",
                                  return_value=bb.BrowserRuntime(7123, None)) as launch:
            bb.prepare(paths.browser_profile_dir(), True, None, None, None)
        self.assertEqual(launch.call_args.args[0], "/b/chrome")

    def test_the_bundled_browser_is_launched_without_a_sandbox(self):
        # Playwright's Chromium ships chrome_sandbox non-setuid, so on a machine that also
        # restricts unprivileged user namespaces it aborts with "No usable sandbox".
        with mock.patch.object(bb.subprocess, "Popen", side_effect=_fake_chrome()) as popen, \
                mock.patch.object(bb, "cdp_ready", return_value=True), \
                mock.patch.object(bb, "_attach_engine", return_value=(object(), None)):
            bb._launch_detached("/b/chrome", paths.browser_profile_dir(), True, None,
                                no_sandbox=True)
        self.assertIn("--no-sandbox", popen.call_args.args[0])

    def test_a_chrome_found_on_the_path_keeps_its_sandbox(self):
        with mock.patch.object(bb.shutil, "which", return_value="/usr/bin/google-chrome"), \
                mock.patch.object(bb, "live_port", return_value=None), \
                mock.patch.object(bb, "profile_holder", return_value=None), \
                mock.patch.object(bb, "_launch_detached",
                                  return_value=bb.BrowserRuntime(7123, None)) as launch:
            bb.prepare(paths.browser_profile_dir(), True, None, None, None)
        self.assertFalse(launch.call_args.kwargs.get("no_sandbox", False))

    def test_reap_kills_headless_leftovers_but_not_headed_ones_on_a_user_profile(self):
        elsewhere = paths.browser_profile_dir().parent / "elsewhere"
        with mock.patch.object(bb, "_running_on", return_value=[(1, None), (2, None)]), \
                mock.patch.object(bb, "_is_headless", side_effect=lambda pid: pid == 1), \
                mock.patch.object(bb.os, "kill") as killed:
            bb._reap(elsewhere, keep=None)
            bb._reap(paths.browser_profile_dir(), keep=None)
        pids = [call.args[0] for call in killed.call_args_list]
        self.assertEqual(pids.count(1), 2)   # headless: killed either way
        self.assertEqual(pids.count(2), 1)   # headed: only in the dedicated dir



class RunningLookupTest(BrokerCase):
    def test_running_browsers_are_found_without_their_proc_entry_matching(self):
        # Chrome rewrites its own argv into one space-joined string, so NUL-splitting
        # /proc/<pid>/cmdline never yields an argument and a per-argument match finds nothing.
        # A profile that only shares a prefix with ours is someone else's browser.
        proc = Path(self._home.name) / "proc"
        mine = str(paths.browser_profile_dir())

        def entry(pid, text):
            (proc / pid).mkdir(parents=True)
            (proc / pid / "cmdline").write_bytes(text.encode())

        entry("100", f"/opt/google/chrome/chrome --headless=new --user-data-dir={mine} "
                     "--remote-debugging-port=9333 --no-first-run about:blank")
        entry("101", "\0".join(["/opt/google/chrome/chrome", f"--user-data-dir={mine}",
                                "--remote-debugging-port=9444"]))
        entry("102", f"/opt/google/chrome/chrome --user-data-dir={mine}2 "
                     "--remote-debugging-port=9555")
        entry("103", f"/opt/google/chrome/chrome --type=zygote --user-data-dir={mine} "
                     "--remote-debugging-port=9666")
        entry("104", f"/opt/google/chrome/chrome --user-data-dir={mine} --no-first-run")
        (proc / "self").mkdir()
        # 103 is a child (its port is the parent's): reaping it would kill a renderer, so it is
        # left out. 104 is a browser started without a debugging port — invisible, but a browser.
        self.assertEqual(bb._running_on(paths.browser_profile_dir(), proc),
                         [(100, 9333), (101, 9444), (104, None)])



class WindowsTest(BrokerCase):
    """The Windows shapes: a detached spawn, a byte lock, and no /proc to read."""

    def test_windows_lock_uses_locking_and_unlocks_on_exit(self):
        with mock.patch.object(bb.paths, "_IS_WINDOWS", True), \
                mock.patch.object(bb, "msvcrt") as lock, bb.profile_lock(paths.browser_profile_dir()):
            pass
        self.assertEqual([c.args[1] for c in lock.locking.call_args_list],
                         [lock.LK_NBLCK, lock.LK_UNLCK])

    def test_a_busy_windows_lock_times_out(self):
        with mock.patch.object(bb.paths, "_IS_WINDOWS", True), \
                mock.patch.object(bb, "msvcrt") as lock:
            lock.locking.side_effect = OSError("locked")
            with self.assertRaises(TimeoutError), bb.profile_lock(paths.browser_profile_dir(), timeout=0.1):
                pass

    def test_a_lock_written_as_a_plain_file_still_names_its_pid(self):
        # A symlink needs privilege on Windows, so the lock is a file with "<host>-<pid>" in it.
        # Without the text fallback the busy check finds nobody and launches into a held
        # profile, which only surfaces 20 s later as "never opened its debugging port".
        # An explicit directory: ``_IS_WINDOWS`` also moves where the default one lives.
        profile = Path(self._home.name) / "prof"
        profile.mkdir(parents=True)
        (profile / "SingletonLock").write_text(f"{socket.gethostname()}-4242")
        with mock.patch.object(bb, "os") as os_mod, \
                mock.patch.object(bb, "_pid_alive", return_value=True):
            os_mod.readlink.side_effect = OSError("not a link")
            os_mod.path = os.path
            self.assertEqual(bb.profile_holder(profile), 4242)

    def test_a_lock_left_by_a_dead_pid_names_no_holder(self):
        # Chrome does not clean the lock up after a crash, and on Windows a pid number is the
        # whole story unless it is checked. A stale lock read as a live holder blocks every
        # launch on the profile until the pid number is reused.
        profile = Path(self._home.name) / "prof"
        profile.mkdir(parents=True)
        (profile / "SingletonLock").write_text(f"{socket.gethostname()}-4242")
        with mock.patch.object(bb.paths, "_IS_WINDOWS", True), \
                mock.patch.object(bb, "os") as os_mod, \
                mock.patch.object(bb, "_pid_alive", return_value=False):
            os_mod.readlink.side_effect = OSError("not a link")
            os_mod.path = os.path
            self.assertIsNone(bb.profile_holder(profile))

    def test_the_holder_probe_does_not_terminate_what_it_probes(self):
        # os.kill(pid, 0) is TerminateProcess on Windows, so probing with it would kill the
        # browser that is being checked.
        profile = Path(self._home.name) / "prof"
        profile.mkdir(parents=True)
        (profile / "SingletonLock").write_text(f"{socket.gethostname()}-4242")
        with mock.patch.object(bb.paths, "_IS_WINDOWS", True), \
                mock.patch.object(bb, "os") as os_mod, \
                mock.patch.object(bb, "_pid_alive", return_value=True):
            os_mod.readlink.side_effect = OSError("not a link")
            os_mod.path = os.path
            self.assertEqual(bb.profile_holder(profile), 4242)
        os_mod.kill.assert_not_called()

    def test_a_leftover_on_a_profile_without_proc_is_reaped_through_its_lock(self):
        # No /proc: the lock is the only place a leftover can be found, and without this the
        # dedicated directory fills up with dead browsers run after run.
        profile = paths.browser_profile_dir()
        with mock.patch.object(bb, "_running_on", return_value=[]), \
                mock.patch.object(bb, "_PROC", Path("/no/such/proc")), \
                mock.patch.object(bb, "profile_holder", return_value=4242), \
                mock.patch.object(bb.os, "kill") as killed:
            bb._reap(profile, keep=None)
        killed.assert_called_once_with(4242, bb.signal.SIGTERM)

    def test_headless_lookup_without_proc_says_headed(self):
        # /proc is a Linux thing. Without it a leftover reads as headed, which is the safe
        # way round: a headed browser is left alone.
        with mock.patch.object(bb, "_PROC", Path("/no/such/proc")):
            self.assertFalse(bb._is_headless(os.getpid()))



class KillTest(unittest.TestCase):
    def test_the_escalation_uses_a_signal_the_platform_has(self):
        # Windows has no SIGKILL; asking for it raises AttributeError outside the suppress and
        # takes the broker down with a traceback nobody reads.
        with mock.patch.object(bb, "_KILL", 9), mock.patch.object(bb.os, "kill") as killed:
            bb._wait_gone(99, timeout=0)
        killed.assert_called_once_with(99, 9)


class CdpProbeTest(BrokerCase):
    def _answering(self, payload: bytes) -> int:
        """A listener that sends ``payload`` to one caller and closes; its port."""
        server = socket.socket()
        server.bind(("127.0.0.1", 0))
        server.listen(1)
        self.addCleanup(server.close)

        def serve():
            conn, _peer = server.accept()
            with conn:
                conn.sendall(payload)

        threading.Thread(target=serve, daemon=True).start()
        return server.getsockname()[1]

    def test_a_line_that_is_not_http_is_not_ready(self):
        # A broker control port answers one JSON line. Probed as a CDP port that is a
        # BadStatusLine -- an HTTPException, not an OSError -- and it used to escape the probe
        # and kill whatever thread was serving a command.
        port = self._answering(b'{"error": "one JSON object with a cmd per line"}\n')
        self.assertFalse(bb.cdp_ready(port, timeout=1.0))
