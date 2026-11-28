"""The broker's client side: join, spawn, retire, and the Windows spawn flags.

``bb`` is :mod:`litcli.browser_client` here: a patch has to land on the module whose
globals the function under test reads.
"""
import json
import os
import threading
from pathlib import Path
from unittest import mock

from litcli import browser_client as bb, browser_proc, paths
from tests.broker_case import BrokerCase


class WindowsSpawnTest(BrokerCase):
    def test_windows_spawn_is_detached(self):
        with mock.patch.object(bb.paths, "_IS_WINDOWS", True), \
                mock.patch.object(bb.subprocess, "Popen") as popen:
            bb._spawn_broker(["x"])
        self.assertIn("creationflags", popen.call_args.kwargs)
        self.assertTrue(popen.call_args.kwargs["close_fds"])
        self.assertNotIn("start_new_session", popen.call_args.kwargs)


def _spawn_that_fails(stderr, code=1):
    def spawn(argv, **kw):
        return mock.Mock(returncode=code, poll=lambda: code,
                         communicate=lambda timeout=None: (b"", stderr.encode()))
    return spawn


def _spawn_that_brings_up(port):
    def spawn(argv, **kw):
        threading.Timer(0.05, lambda: paths.browser_session_file().write_text(json.dumps(
            {"pid": os.getpid(), "control_port": port, "cdp_port": 41_000,
             "version": bb.PROTOCOL_VERSION}))).start()
        return mock.Mock(poll=lambda: None)
    return spawn


class JoinProfileTest(BrokerCase):
    def test_a_broker_serving_another_profile_is_not_joined(self):
        port = 41999
        info = {"control_port": port, "profile": "/old/profile"}
        with mock.patch.object(bb, "connect", return_value="lease") as joined:
            self.assertIsNone(bb._join(info, bb.PROTOCOL_VERSION, True, Path("/new")))
        joined.assert_not_called()
        with mock.patch.object(bb, "connect", return_value="lease"):
            self.assertEqual(bb._join(info, bb.PROTOCOL_VERSION, True, Path("/old/profile")),
                             "lease")

    def test_a_profile_spelled_differently_is_the_same_profile(self):
        # `/p/`, `/p/.` and a symlink to `/p` are one directory; comparing the strings spends
        # the running broker on a spelling.
        info = {"control_port": 41999, "profile": "/p/"}
        with mock.patch.object(bb, "connect", return_value="lease"):
            self.assertEqual(bb._join(info, bb.PROTOCOL_VERSION, True, Path("/p")), "lease")

    def test_a_file_without_a_profile_is_joined(self):
        # Older brokers and the test doubles do not carry the field; guessing "different"
        # would replace a perfectly good broker on every command.
        with mock.patch.object(bb, "connect", return_value="lease"):
            self.assertEqual(bb._join({"control_port": 41999}, bb.PROTOCOL_VERSION, True,
                                      Path("/new")), "lease")

    def test_a_broker_only_removes_a_discovery_file_that_is_still_its_own(self):
        # After a profile change two brokers overlap; the one leaving must not delete the
        # newcomer's file.
        with self._launch(backend=lambda: browser_proc.Backend(41_000, True, None),
                          idle_minutes=0) as (_b, port):
            # The broker published its own file first; without that check the write below could
            # be overwriting the broker's own file and the teardown case would go unexercised.
            self.assertEqual(bb.read_session()["control_port"], port)
            paths.browser_session_file().write_text(json.dumps({"control_port": 1}))
        self.assertEqual(bb.read_session()["control_port"], 1)



class EnsureLeaseTest(BrokerCase):
    def test_a_changed_profile_retires_the_broker_of_the_old_one(self):
        # `[browser].profile` was edited while a broker ran on the old profile. Joining it
        # would hand back the old port and the setting would silently do nothing.
        stale = {"control_port": 41998, "profile": "/old/profile"}
        with mock.patch.object(bb, "read_session", return_value=stale), \
                mock.patch.object(bb, "shutdown") as stopped, \
                mock.patch.object(bb, "_await_retired") as waited, \
                mock.patch.object(bb, "connect", return_value="lease"):
            lease = bb.ensure_lease(paths.browser_profile_dir(), headless=True,
                                    spawn=_spawn_that_brings_up(41998))
        self.assertEqual(lease, "lease")
        stopped.assert_called_once_with(41998, force=True)
        waited.assert_called_once_with(41998)

    def test_a_running_broker_is_joined(self):
        with self._launch() as (_b, port):
            paths.browser_session_file().write_text(json.dumps(
                {"pid": os.getpid(), "control_port": port, "cdp_port": 41_000,
                 "version": bb.PROTOCOL_VERSION}))
            lease = bb.ensure_lease(paths.browser_profile_dir(), headless=True)
            self.assertEqual(lease.cdpport, 41_000)
            lease.close()

    def test_a_dead_broker_is_replaced(self):
        paths.browser_session_file().write_text(json.dumps(
            {"pid": 1, "control_port": 1, "version": bb.PROTOCOL_VERSION}))
        with self._launch() as (_b, port):
            paths.browser_session_file().unlink()   # the fresh broker will write its own
            with mock.patch.object(bb, "_spawn_broker", side_effect=_spawn_that_brings_up(port)):
                lease = bb.ensure_lease(paths.browser_profile_dir(), headless=True)
            self.assertEqual(lease.cdpport, 41_000)
            lease.close()

    def test_a_busy_profile_surfaces_as_exit_1_with_the_sentence(self):
        with mock.patch.object(bb, "_spawn_broker",
                               side_effect=_spawn_that_fails(browser_proc._BUSY_SENTENCE)), \
                self.assertRaises(bb.ProfileBusy) as ctx:
            bb.ensure_lease(paths.browser_profile_dir(), headless=True)
        self.assertEqual(ctx.exception.exit_code, 1)
        self.assertIn("without a debugging port", str(ctx.exception))

    def test_no_broker_by_the_deadline_is_unavailable(self):
        with mock.patch.object(bb, "_spawn_broker", return_value=mock.Mock(poll=lambda: None)), \
                self.assertRaises(bb.BrokerUnavailable):
            bb.ensure_lease(paths.browser_profile_dir(), headless=True, wait=0.3)

    def test_live_follows_the_socket(self):
        with self._launch() as (_b, port):
            paths.browser_session_file().write_text(json.dumps(
                {"pid": os.getpid(), "control_port": port, "cdp_port": 41_000,
                 "version": bb.PROTOCOL_VERSION}))
            lease = bb.ensure_lease(paths.browser_profile_dir(), headless=True)
            self.assertTrue(lease.live())
            lease.close()
            self.assertFalse(lease.live())
