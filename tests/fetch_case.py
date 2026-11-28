"""The scratch-cwd harness the three ``fetch`` chain test files share.

Resolvers, backend lookups and the browser session are injected, and the cwd is a fresh
temporary directory, so a save really lands on disk and can be checked.
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

#: Imported for the attribute alone: ``mock.patch`` resolves ``litcli.commands.fetch.<name>``
#: through ``getattr``, so the submodule has to be bound before any patch string is used.
from litcli.commands import fetch  # noqa: F401  (binds the attribute the patches resolve)


class FetchCase(unittest.TestCase):
    def setUp(self):
        import contextlib
        import io
        import tempfile
        from unittest import mock

        self.out, self.err = io.StringIO(), io.StringIO()
        self.dir = tempfile.mkdtemp()
        self.cwd = os.getcwd()
        os.chdir(self.dir)
        self.addCleanup(os.chdir, self.cwd)
        # A session that fails at once: these tests are about the chain's accounting, and a
        # real browser would put the network (and ~seconds) into every failure path.
        self.browser = mock.Mock()
        self.browser.alive.return_value = True
        self.browser.download.side_effect = RuntimeError("no browser session")
        for patcher in (mock.patch("litcli.commands.fetch.get_all_backends", return_value={}),
                        mock.patch("litcli.commands.fetch._optional_backend", return_value=None),
                        mock.patch("litcli.commands.fetch.session_from_config",
                                   return_value=self.browser)):
            patcher.start()
            self.addCleanup(patcher.stop)
        out_ctx = contextlib.redirect_stdout(self.out)
        err_ctx = contextlib.redirect_stderr(self.err)
        out_ctx.__enter__()
        err_ctx.__enter__()
        self.addCleanup(out_ctx.__exit__, None, None, None)
        self.addCleanup(err_ctx.__exit__, None, None, None)

    def _run(self, argv, info, download=None, sciencedirect=None, tail=None):
        import contextlib
        from unittest import mock

        import litcli.cli as cli

        with contextlib.ExitStack() as stack:
            if tail is None:
                stack.enter_context(mock.patch(
                    "litcli.commands.fetch.fulltext_mod.resolve_fulltext", return_value=info))
            else:  # the tail-only retry after a publisher download failed
                stack.enter_context(mock.patch(
                    "litcli.commands.fetch.fulltext_mod.resolve_fulltext",
                    side_effect=[info, tail]))
            if download is not None:
                stack.enter_context(mock.patch("litcli.commands.fetch.pdfutil.download",
                                               return_value=download))
            if sciencedirect is not None:
                stack.enter_context(mock.patch(
                    "litcli.commands.fetch.get_all_backends",
                    return_value={"sciencedirect": sciencedirect}))
            rc = cli.main(argv)
        return rc, self.out.getvalue(), self.err.getvalue(), os.listdir(self.dir)
