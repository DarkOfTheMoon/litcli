"""The chain end to end: a head that yields no file still leaves the tail its turn.

Every head failure -- a wall served as the PDF, a dropped transport, a refusing publisher --
must reach the landing page and Sci-Hub; an empty tail then reports the link and exits 1.
"""
import os
import sys
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from tests.fetch_case import FetchCase


class FetchChainTest(FetchCase):
    """Head failures, the tail's turn, and what the reader is told when nothing answers."""
    def test_a_missing_fulltext_exits_1_with_the_scihub_hint(self):
        rc, out, err, files = self._run(["fetch", "10.1/x"], {"has_fulltext": False})
        self.assertEqual((rc, out, files), (1, "", []))
        self.assertIn("add --scihub", err)

    def test_a_link_that_answers_no_file_still_falls_through_the_chain(self):
        """A head that answers but yields no bytes must not cost the tail its turn.

        Five heads fail in their own way -- a wall served in place of the PDF, a download the
        transport drops, and three publisher endpoints refusing the bytes -- and every one of
        them must still leave the landing page and Sci-Hub their turn. Each case carries the
        checks of the test it replaces.
        """
        import contextlib

        import litcli.cli as cli
        from litcli.errors import Unavailable

        wall = b"<html>sign in</html>"
        scihub = {"has_fulltext": True, "kind": "scihub", "url": "https://sci/x.pdf",
                  "access": "public"}

        def refusing(reason):
            class Pub:
                def get_attachment(self, key):
                    raise RuntimeError(reason)
            return Pub()

        cases = [
            # target, head, download steps, publisher backends, tail, checks
            # a wall served in place of the PDF: the tail still deserves its turn
            ("10.1/x",
             {"has_fulltext": True, "kind": "unpaywall", "format": "pdf",
              "url": "https://legal/wall"},
             [wall, b"%PDF-1.4 sci"], None, scihub, [
                 ("assertEqual", ("rc", 0)),
                 ("assertTrue", ("tail_only",)),
                 ("assertIn", ("public copy", "err")),
                 ("assertEqual", ("downloads", 2)),
                 ("assertEqual", ("files", ["10.1_x.pdf"])),
             ]),
            # the transport drops the download; the tail is still asked
            ("10.1/x",
             {"has_fulltext": True, "kind": "openalex", "format": "pdf",
              "url": "https://x/p.pdf"},
             [Unavailable("connection reset"), b"%PDF-1.4 z"], None,
             {"has_fulltext": True, "kind": "zenodo", "url": "https://z/p.pdf"}, [
                 ("assertEqual", ("rc", 0)),
                 ("assertTrue", ("tail_only",)),
                 ("assertIn", ("connection reset", "err")),
             ]),
            # the publisher endpoint has no bytes for us
            ("10.1063/x",
             {"has_fulltext": True, "kind": "aip", "url": "https://a/article",
              "access": "entitled"},
             [b"%PDF-1.4 sci"], {"aip": refusing("[aip] no PDF bytes")}, scihub, [
                 ("assertEqual", ("rc", 0)),
                 ("assertTrue", ("tail_only",)),
                 ("assertIn", ("public copy", "err")),
             ]),
            # an unentitled Wiley page names a PDF that then refuses the bytes
            ("10.1002/x",
             {"has_fulltext": True, "kind": "wiley", "url": "https://w/article",
              "access": "entitled"},
             [b"%PDF-1.4 sci"], {"wiley": refusing("[wiley] not entitled")}, scihub, [
                 ("assertEqual", ("rc", 0)),
                 ("assertTrue", ("tail_only",)),
                 ("assertIn", ("public copy", "err")),
                 ("assertEqual", ("files", ["10.1002_x.pdf"])),
             ]),
            # a Springer page without entitlement lands back on the page itself
            ("10.1007/x",
             {"has_fulltext": True, "kind": "springer", "url": "https://s/article",
              "access": "entitled"},
             [b"%PDF-1.4 sci"], {"springer": refusing("[springer] no PDF bytes")}, scihub, [
                 ("assertEqual", ("rc", 0)),
                 ("assertTrue", ("tail_only",)),
                 ("assertIn", ("public copy", "err")),
             ]),
        ]
        for target, head, steps, publishers, tail, checks in cases:
            with self.subTest(kind=head["kind"]):
                for stray in os.listdir(self.dir):  # the saved-file checks are per case
                    os.unlink(os.path.join(self.dir, stray))
                said = len(self.err.getvalue())  # only this case's stderr is under test
                with contextlib.ExitStack() as stack:
                    download = stack.enter_context(mock.patch(
                        "litcli.commands.fetch.pdfutil.download", side_effect=steps))
                    resolve = stack.enter_context(mock.patch(
                        "litcli.commands.fetch.fulltext_mod.resolve_fulltext",
                        side_effect=[head, tail]))
                    if publishers is not None:
                        stack.enter_context(mock.patch(
                            "litcli.commands.fetch.get_all_backends",
                            return_value=publishers))
                    rc = cli.main(["fetch", target, "--lines", "0"])
                # A check argument naming a result key is looked up; anything else is literal.
                result = {"rc": rc, "err": self.err.getvalue()[said:],
                          "files": os.listdir(self.dir),
                          "tail_only": resolve.call_args.kwargs.get("tail_only"),
                          "downloads": download.call_count}
                for name, args in checks:
                    getattr(self, name)(*[result.get(arg, arg) if isinstance(arg, str)
                                          else arg for arg in args])

    def test_an_empty_tail_after_a_failed_download_gives_the_link_and_exits_1(self):
        info = {"has_fulltext": True, "kind": "openalex", "format": "pdf", "url": "https://x/wall"}
        rc, out, err, files = self._run(["fetch", "10.1/x"], info,
                                        download=b"<html>wall</html>",
                                        tail={"has_fulltext": False})
        self.assertEqual((rc, out, files), (1, "", []))
        self.assertIn("https://x/wall", err)

    def test_an_empty_tail_after_a_failed_publisher_download_gives_the_link(self):
        from unittest import mock

        import litcli.cli as cli

        class Pub:
            def get_attachment(self, key):
                raise RuntimeError("[wiley] not entitled")

        head = {"has_fulltext": True, "kind": "wiley", "url": "https://w/article",
                "access": "entitled"}
        with mock.patch("litcli.commands.fetch.get_all_backends",
                        return_value={"wiley": Pub()}), \
             mock.patch("litcli.commands.fetch.fulltext_mod.resolve_fulltext",
                        side_effect=[head, {"has_fulltext": False}]):
            rc = cli.main(["fetch", "10.1002/x"])
        self.assertEqual(rc, 1)
        self.assertIn("open the PDF in your entitled browser: https://w/article",
                      self.err.getvalue())

    def test_a_blocked_sciencedirect_leaves_its_reason_and_the_cookie_hint(self):
        info = {"has_fulltext": False, "errors": ["<lambda>: ScienceDirect served its gate"]}
        from unittest import mock

        import litcli.cli as cli

        sentinel = object()
        with mock.patch("litcli.commands.fetch._optional_backend", return_value=sentinel), \
             mock.patch("litcli.commands.fetch.fulltext_mod.resolve_fulltext", return_value=info):
            rc = cli.main(["fetch", "10.1016/x"])
        err = self.err.getvalue()
        self.assertEqual(rc, 1)
        self.assertIn("ScienceDirect served its gate", err)
        self.assertIn("cookie_file", err)

    def test_a_gated_sciencedirect_pdf_reports_the_gate_and_the_link(self):
        from unittest import mock

        from litcli.errors import Unavailable

        backend = mock.Mock()
        backend.get_attachment.side_effect = Unavailable(
            "[sciencedirect] the PDF sits behind a second ScienceDirect acceptance gate")
        info = {"has_fulltext": True, "kind": "sciencedirect", "access": "entitled",
                "format": "pdf", "url": "https://sd/x.pdf"}
        rc, out, err, files = self._run(["fetch", "10.1016/x"], info, sciencedirect=backend,
                                        tail={"has_fulltext": False})
        self.assertEqual((rc, out, files), (1, "", []))
        self.assertIn("acceptance gate", err)
        self.assertIn("https://sd/x.pdf", err)
