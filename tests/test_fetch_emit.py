"""The emit step of ``fetch``: save / print / refuse, and the download that gets the bytes.

The resolvers and the byte download are injected; the cwd is scratch, so a save is checkable.
"""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from tests.fetch_case import FetchCase


class FetchEmitTest(FetchCase):
    """What reaches stdout, what reaches disk, and the copy labels — one file at a time."""
    def test_saved_bytes_go_to_disk_and_only_the_path_reaches_stdout(self):
        info = {"has_fulltext": True, "kind": "local", "access": "local", "data": b"%PDF-1.4 x",
                "source": "zotero", "key": "K1"}
        rc, out, err, files = self._run(["fetch", "10.1/x", "--lines", "0"], info)
        self.assertEqual(rc, 0)
        self.assertEqual(out, "10.1_x.pdf\n")  # a bare relative name in the cwd; nothing else
        self.assertEqual(files, ["10.1_x.pdf"])
        self.assertIn("Saved 10 bytes to 10.1_x.pdf", err)

    def test_a_verify_rebound_on_the_package_is_the_one_that_runs(self):
        # The emit docstring promises a rebind through the package is seen, so the call has
        # to go through ``fetch.``, not this module's own name.
        info = {"has_fulltext": True, "kind": "unpaywall", "format": "pdf", "url": "https://x/a.pdf"}
        seen = []
        with mock.patch("litcli.commands.fetch._verify",
                        side_effect=lambda *a: seen.append(a)):
            rc, _out, _err, _files = self._run(["fetch", "10.1/x"], info, download=b"%PDF-1.4 x")
        self.assertEqual(rc, 0)
        self.assertTrue(seen)

    def test_a_defaulted_preview_reads_the_extractor_at_call_time(self):
        # ``extract`` used to be a default argument, i.e. captured at import time, so a patch
        # on ``fetch.pdfutil.extract_text`` reached only the calls that pass one. The local
        # store's save is a defaulted one — that is the case here.
        info = {"has_fulltext": True, "kind": "local", "access": "local", "data": b"%PDF-1.4 x",
                "source": "zotero", "key": "K1"}
        with mock.patch("litcli.commands.fetch.pdfutil.extract_text",
                        return_value="patched preview line"):
            rc, _out, err, _files = self._run(["fetch", "10.1/x", "--lines", "3"], info)
        self.assertEqual(rc, 0)
        self.assertIn("patched preview line", err)

    def test_no_download_prints_the_attachment_url_and_writes_nothing(self):
        info = {"has_fulltext": True, "kind": "local", "access": "local", "data": b"%PDF-1.4 x",
                "source": "zotero", "key": "K1", "url": "https://local/K1"}
        rc, out, _err, files = self._run(["fetch", "10.1/x", "--no-download"], info)
        self.assertEqual((rc, out, files), (0, "https://local/K1\n", []))

    def test_a_landing_page_only_returns_the_link_without_downloading(self):
        info = {"has_fulltext": True, "kind": "unpaywall", "format": "html", "url": "https://legal/page"}
        rc, out, err, files = self._run(["fetch", "10.1/x"], info)
        self.assertEqual((rc, out, files), (0, "https://legal/page\n", []))
        self.assertIn("landing page, not a file", err)

    def test_a_paywall_page_instead_of_a_pdf_is_an_error_not_a_saved_file(self):
        info = {"has_fulltext": True, "kind": "openalex", "format": "pdf", "url": "https://x/wall"}
        rc, out, err, files = self._run(["fetch", "10.1/x"], info, download=b"<html>sign in</html>")
        self.assertEqual((rc, out, files), (2, "", []))
        self.assertIn("[error] not a PDF from https://x/wall", err)

    @unittest.skipIf(os.name == "nt", "POSIX mode bits only")
    def test_a_saved_paper_is_readable_by_others_not_0600(self):
        # mkstemp opens 0600; a downloaded paper is not a credential, so it must take the
        # ordinary umask-derived mode.
        info = {"has_fulltext": True, "kind": "local", "access": "local", "data": b"%PDF-1.4 x",
                "source": "zotero", "key": "K1"}
        old = os.umask(0o022)
        try:
            rc, _out, _err, files = self._run(["fetch", "10.1/x", "--lines", "0"], info)
        finally:
            os.umask(old)
        self.assertEqual((rc, files), (0, ["10.1_x.pdf"]))
        self.assertEqual(os.stat(os.path.join(self.dir, "10.1_x.pdf")).st_mode & 0o777, 0o644)

    def test_a_save_leaves_no_part_file_and_overwrites_cleanly(self):
        info = {"has_fulltext": True, "kind": "local", "access": "local", "data": b"%PDF-1.4 new",
                "source": "zotero", "key": "K1"}
        written = os.path.join(self.dir, "10.1_x.pdf")
        with open(written, "wb") as f:
            f.write(b"%PDF-1.4 old")
        rc, _out, _err, files = self._run(["fetch", "10.1/x"], info)
        self.assertEqual((rc, files), (0, ["10.1_x.pdf"]))
        with open(written, "rb") as f:
            self.assertEqual(f.read(), b"%PDF-1.4 new")

    def test_xml_fulltext_is_saved_with_an_xml_suffix(self):
        info = {"has_fulltext": True, "kind": "europepmc", "format": "xml", "url": "https://x/fullTextXML"}
        rc, out, _err, files = self._run(["fetch", "10.1/x"], info, download=b"<article/>")
        self.assertEqual(rc, 0)
        self.assertTrue(out.endswith(".xml\n"))
        self.assertEqual(files, [f"{out.strip().rsplit(os.sep, 1)[-1]}"])

    def test_the_extractor_table_is_read_through_the_package(self):
        # The table is re-exported by the package; a rebind there must be the one used, or the
        # per-format extractor cannot be forced from a test either.
        info = {"has_fulltext": True, "kind": "europepmc", "format": "xml",
                "url": "https://x/fullTextXML"}
        with mock.patch("litcli.commands.fetch._TEXT_EXTRACTORS",
                        {"xml": lambda raw: "table line"}), \
             mock.patch("litcli.commands.fetch.pdfutil.extract_text") as fallback:
            rc, _out, err, _files = self._run(["fetch", "10.1/x", "--lines", "3"], info,
                                              download=b"<article/>")
        self.assertEqual(rc, 0)
        fallback.assert_not_called()
        self.assertIn("table line", err)

    def test_an_oa_link_on_a_publisher_host_downloads_through_that_session(self):
        # Unpaywall often answers with the publisher's own PDF endpoint, which still challenges
        # a bare client: the host, not the hit's kind, decides whose session carries the fetch.

        import litcli.cli as cli

        class Pub:
            def matches_url(self, url):
                return url.startswith("https://iopscience.iop.org/")

            def get_attachment(self, key):
                return b"%PDF-1.4 session"

        head = {"has_fulltext": True, "kind": "unpaywall", "access": "oa",
                "url": "https://iopscience.iop.org/article/10.1088/x/pdf"}
        with mock.patch("litcli.commands.fetch.get_all_backends",
                        return_value={"iop": Pub()}), \
             mock.patch("litcli.commands.fetch.fulltext_mod.resolve_fulltext",
                        return_value=head), \
             mock.patch("litcli.commands.fetch.pdfutil.download") as plain:
            rc = cli.main(["fetch", "10.1088/x", "--lines", "0"])
        self.assertEqual(rc, 0)
        self.assertFalse(plain.called)

    def test_an_entitled_copy_says_it_is_not_open_access(self):

        # The PDF must come through the backends's own session, not a plain client.
        backend = mock.Mock()
        backend.get_attachment.return_value = b"%PDF-1.4 sd"
        info = {"has_fulltext": True, "kind": "sciencedirect", "access": "entitled",
                "format": "pdf", "url": "https://sd/x.pdf"}
        rc, _out, err, files = self._run(["fetch", "10.1016/x"], info, sciencedirect=backend)
        self.assertEqual(rc, 0)
        self.assertEqual(files, ["10.1016_x.pdf"])
        self.assertIn("subscription copy via your institution", err)
        backend.get_attachment.assert_called_once_with("10.1016/x")
