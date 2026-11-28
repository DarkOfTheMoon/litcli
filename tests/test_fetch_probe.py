"""The probe step of ``fetch``: who gets probed for which target, and what a bad key reports.

The chain resolvers and the backend lookups are injected; no file is saved here.
"""
import os
import sys
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from tests.fetch_case import FetchCase


class FetchProbeTest(FetchCase):
    """Target normalization, the per-site guards, and the report when a target cannot key."""
    def _guarded_probe(self, name, target):

        import litcli.cli as cli

        sentinel = object()
        with mock.patch("litcli.commands.fetch._optional_backend", return_value=sentinel), \
             mock.patch("litcli.commands.fetch.fulltext_mod.resolve_fulltext",
                        return_value={"has_fulltext": False}) as resolve:
            cli.main(["fetch", target])
        return resolve.call_args.kwargs["publishers"].get(name)

    def test_an_elsevier_doi_probes_sciencedirect_even_unconfigured(self):
        self.assertIsNotNone(self._guarded_probe("sciencedirect", "10.1016/j.cma.2004.11.019"))

    def test_another_publisher_does_not_pay_a_sciencedirect_probe(self):
        self.assertIsNone(self._guarded_probe("sciencedirect", "10.1103/PhysRevLett.126.151601"))

    def test_a_disabled_publisher_is_reported_as_switched_off_and_not_probed(self):
        # ``enabled = false`` raises out of ``get_backend``, so the report used to call the
        # user's own switch a broken backend — and still built and probed it.
        import contextlib
        import io

        import litcli.cli as cli

        cfg = {"backends": {"wiley": {"type": "wiley", "enabled": False}}}
        err = io.StringIO()
        with mock.patch("litcli.cli.load_config", return_value=cfg), \
             mock.patch("litcli.commands.fetch._optional_backend",
                        return_value=None) as optional, \
             mock.patch("litcli.commands.fetch.fulltext_mod.resolve_fulltext",
                        return_value={"has_fulltext": False}), \
             contextlib.redirect_stderr(err):
            cli.main(["fetch", "10.1002/nme.1628", "--no-download"])
        self.assertIn("10.1002/nme.1628", err.getvalue())
        self.assertIn("disabled in the config", err.getvalue())
        self.assertNotIn("wiley", [c.args[0] for c in optional.call_args_list])

    def test_a_wiley_doi_probes_wiley_even_unconfigured(self):
        self.assertIsNotNone(self._guarded_probe("wiley", "10.1002/nme.1628"))

    def test_another_publisher_does_not_pay_a_wiley_probe(self):
        self.assertIsNone(self._guarded_probe("wiley", "10.1103/PhysRevLett.126.151601"))

    def test_a_wiley_url_normalizes_to_its_doi(self):

        import litcli.cli as cli

        with mock.patch("litcli.commands.fetch.fulltext_mod.resolve_fulltext",
                        return_value={"has_fulltext": False}) as resolve:
            cli.main(["fetch", "https://onlinelibrary.wiley.com/doi/abs/10.1002/nme.1628"])
        self.assertEqual(resolve.call_args.args[0], "10.1002/nme.1628")

    def test_a_jphysiol_doi_probes_wiley_too(self):
        self.assertIsNotNone(self._guarded_probe("wiley", "10.1113/JP280000"))

    def test_a_springer_doi_probes_springer_even_unconfigured(self):
        self.assertIsNotNone(self._guarded_probe("springer", "10.1007/s11831-021-09587-6"))

    def test_a_nature_doi_probes_springer_too(self):
        self.assertIsNotNone(self._guarded_probe("springer", "10.1038/s41598-024-80509-9"))

    def test_a_wiley_doi_does_not_pay_a_springer_probe(self):
        self.assertIsNone(self._guarded_probe("springer", "10.1002/nme.1628"))

    def test_a_springer_url_normalizes_to_its_doi(self):

        import litcli.cli as cli

        with mock.patch("litcli.commands.fetch.fulltext_mod.resolve_fulltext",
                        return_value={"has_fulltext": False}) as resolve:
            cli.main(["fetch", "https://link.springer.com/article/10.1007/s11831-021-09587-6"])
        self.assertEqual(resolve.call_args.args[0], "10.1007/s11831-021-09587-6")

    def test_a_nature_url_normalizes_to_its_doi_instead_of_exiting_2(self):
        # nature.com is named by the Springer matcher, so its URLs must enter the chain too.

        import litcli.cli as cli

        with mock.patch("litcli.commands.fetch.fulltext_mod.resolve_fulltext",
                        return_value={"has_fulltext": False}) as resolve:
            cli.main(["fetch", "https://www.nature.com/articles/s41598-024-80509-9"])
        self.assertEqual(resolve.call_args.args[0], "10.1038/s41598-024-80509-9")

    def test_a_cambridge_doi_probes_cambridge_even_unconfigured(self):
        self.assertIsNotNone(self._guarded_probe("cambridge", "10.1017/jfm.2016.10"))

    def test_another_publisher_does_not_pay_a_cambridge_probe(self):
        self.assertIsNone(self._guarded_probe("cambridge", "10.1103/PhysRevLett.126.151601"))

    def test_a_cambridge_url_is_resolved_and_its_doi_reaches_the_chain(self):
        # The URL path carries Cambridge's own product id, so only the page can say the DOI.

        import litcli.cli as cli

        class Pub:
            def get(self, key):
                class Item:
                    doi = "10.1017/jfm.2016.10"
                    title = "T"
                    attachments: tuple = ("https://c/x.pdf",)
                    access = ""
                return Item()

        url = ("https://www.cambridge.org/core/journals/jfm/article/abs/cavity/"
               "273B8416BB80A7AE23315B948FD7ACB9")
        with mock.patch("litcli.commands.fetch._optional_backend", return_value=Pub()), \
             mock.patch("litcli.commands.fetch.fulltext_mod.resolve_fulltext",
                        return_value={"has_fulltext": False}):
            rc = cli.main(["fetch", url, "--no-download"])
        self.assertEqual(rc, 0)
        # The page's own link is already in hand, so the chain is not consulted at all.
        self.assertEqual(self.out.getvalue().strip(), "https://c/x.pdf")
        self.assertIn("subscription copy via your institution", self.err.getvalue())

    def test_a_target_the_probe_calls_a_pdf_is_used_as_the_url(self):
        """``looks_like_pdf`` is re-exported by the package, so a patch there must be seen.

        The probe kept its own import of the name; a patch on ``litcli.commands.fetch`` was a
        silent no-op, and the direct-link branch could not be forced from a test at all.
        """
        import litcli.cli as cli

        target = "https://example.org/get?token=abc"  # no ``.pdf``: only the patch says yes
        with mock.patch("litcli.commands.fetch.looks_like_pdf", return_value=True), \
             mock.patch("litcli.commands.fetch.fulltext_mod.resolve_fulltext",
                        return_value={"has_fulltext": False}) as resolve:
            rc = cli.main(["fetch", target, "--no-download"])
        resolve.assert_not_called()
        self.assertEqual((rc, self.out.getvalue().strip()), (0, target))

    def test_the_target_is_normalized_through_the_package(self):
        import litcli.cli as cli

        with mock.patch("litcli.commands.fetch.normalize_related_key",
                        return_value="10.1000/x") as normalize, \
             mock.patch("litcli.commands.fetch.fulltext_mod.resolve_fulltext",
                        return_value={"has_fulltext": False}):
            cli.main(["fetch", "not-a-key-at-all", "--no-download"])
        normalize.assert_called_once_with("not-a-key-at-all")

    def test_a_pasted_page_with_no_backend_names_the_step(self):
        # The report has to say which step did not run; this is its "backend unavailable"
        # branch (the class fixture stubs ``_optional_backend`` to None).
        import litcli.cli as cli

        url = ("https://www.cambridge.org/core/journals/jfm/article/abs/nothing-here/"
               "273B8416BB80A7AE23315B948FD7ACB9")
        rc = cli.main(["fetch", url, "--no-download"])
        self.assertEqual(rc, 1)
        self.assertIn("cambridge", self.err.getvalue())
        self.assertIn("backend unavailable", self.err.getvalue())

    def test_a_malformed_cambridge_key_exits_2_instead_of_drifting_down_the_chain(self):
        rc, _out, err, _files = self._run(["fetch", "cambridge:"], {"has_fulltext": False})
        self.assertEqual(rc, 2)
        self.assertIn("[error] [cambridge] empty key", err)
        self.assertIn("cambridge:<DOI>", err)

    def test_an_aip_doi_probes_aip_even_unconfigured(self):
        self.assertIsNotNone(self._guarded_probe("aip", "10.1063/1.870872"))

    def test_a_jasa_doi_probes_aip_too(self):
        self.assertIsNotNone(self._guarded_probe("aip", "10.1121/1.1902154"))

    def test_another_publisher_does_not_pay_an_aip_probe(self):
        self.assertIsNone(self._guarded_probe("aip", "10.1103/PhysRevLett.126.151601"))

    def test_a_legacy_aip_url_normalizes_to_its_doi(self):

        import litcli.cli as cli

        with mock.patch("litcli.commands.fetch.fulltext_mod.resolve_fulltext",
                        return_value={"has_fulltext": False}) as resolve:
            cli.main(["fetch", "https://aip.scitation.org/doi/abs/10.1063/1.870872"])
        self.assertEqual(resolve.call_args.args[0], "10.1063/1.870872")

    def test_each_guarded_doi_probes_its_own_backend(self):
        for name, doi in (("acm", "10.1145/3290605.3300233"),
                          ("aps", "10.1103/PhysRevLett.116.061102"),
                          ("iop", "10.1088/1742-6596/1382/1/012030"),
                          ("tandf", "10.1080/17460441.2026.2762809"),
                          ("aiaa", "10.2514/6.2018-1756"),
                          ("ieee", "10.1109/20.951156")):
            with self.subTest(name):
                self.assertIsNotNone(self._guarded_probe(name, doi))

    def test_a_guarded_doi_does_not_pay_the_other_guards(self):
        probe = self._guarded_probe
        for other in ("acm", "iop", "tandf", "aiaa", "ieee"):
            with self.subTest(other):
                self.assertIsNone(probe(other, "10.1103/PhysRevLett.116.061102"))

    def test_a_guarded_page_url_normalizes_to_its_doi(self):

        import litcli.cli as cli

        with mock.patch("litcli.commands.fetch.fulltext_mod.resolve_fulltext",
                        return_value={"has_fulltext": False}) as resolve:
            cli.main(["fetch", "https://link.aps.org/doi/10.1103/PhysRevLett.116.061102"])
        self.assertEqual(resolve.call_args.args[0], "10.1103/PhysRevLett.116.061102")

    def test_the_site_the_url_lives_on_normalizes_it_first(self):
        # SpringerLink's generic ``/article/<DOI>`` shape would otherwise eat an IOP URL and
        # leave its sub-page on the DOI, which is not the registered form.

        import litcli.cli as cli

        url = "https://iopscience.iop.org/article/10.1088/1674-1137/aea10c/pdf"
        with mock.patch("litcli.commands.fetch.fulltext_mod.resolve_fulltext",
                        return_value={"has_fulltext": False}) as resolve:
            cli.main(["fetch", url])
        self.assertEqual(resolve.call_args.args[0], "10.1088/1674-1137/aea10c")

    def test_an_ieee_document_url_stays_a_url_for_the_page_step(self):
        # The path carries an internal arnumber, so only the page can name the DOI.

        import litcli.cli as cli

        class Pub:
            def get(self, key):
                self.key = key
                return type("I", (), {"doi": "10.1109/20.951156", "title": "T",
                                      "attachments": ("https://e/x.pdf",), "access": ""})()

        pub = Pub()
        url = "https://ieeexplore.ieee.org/document/11682754/"
        with mock.patch("litcli.commands.fetch._optional_backend", return_value=pub), \
             mock.patch("litcli.commands.fetch.fulltext_mod.resolve_fulltext",
                        return_value={"has_fulltext": False}):
            rc = cli.main(["fetch", url, "--no-download"])
        self.assertEqual((rc, self.out.getvalue().strip()), (0, "https://e/x.pdf"))
        self.assertEqual(pub.key, f"url:{url}")

    def test_a_malformed_guarded_key_exits_2(self):
        for name in ("acm", "aps", "iop", "tandf", "aiaa", "ieee"):
            with self.subTest(name):
                rc, _out, err, _files = self._run(["fetch", f"{name}:"], {"has_fulltext": False})
                self.assertEqual(rc, 2)
                self.assertIn(f"[error] [{name}] empty key", err)
                self.assertIn(f"{name}:<DOI>", err)

    def test_a_malformed_aip_key_exits_2_instead_of_drifting_down_the_chain(self):
        rc, _out, err, _files = self._run(["fetch", "aip:"], {"has_fulltext": False})
        self.assertEqual(rc, 2)
        self.assertIn("[error] [aip] empty key", err)
        self.assertIn("aip:<DOI>", err)

    def test_a_malformed_springer_key_exits_2_instead_of_drifting_down_the_chain(self):
        rc, _out, err, _files = self._run(["fetch", "springer:"], {"has_fulltext": False})
        self.assertEqual(rc, 2)
        self.assertIn("[error] [springer] not a DOI", err)

    def test_a_malformed_wiley_key_exits_2_instead_of_drifting_down_the_chain(self):
        rc, _out, err, _files = self._run(["fetch", "wiley:"], {"has_fulltext": False})
        self.assertEqual(rc, 2)
        self.assertIn("[error] [wiley] not a DOI", err)

    def test_a_sciencedirect_url_is_resolved_and_continues_with_its_doi(self):

        import litcli.cli as cli

        item = type("I", (), {"doi": "10.1016/x", "title": "T", "attachments": []})()
        backend = mock.Mock()
        backend.get.return_value = item
        chain = {"has_fulltext": True, "kind": "openalex", "url": "https://oa/x.pdf"}
        with mock.patch("litcli.commands.fetch.get_all_backends",
                        return_value={"sciencedirect": backend}), \
             mock.patch("litcli.commands.fetch.fulltext_mod.resolve_fulltext",
                        return_value=chain) as resolve:
            rc = cli.main(["fetch", "https://www.sciencedirect.com/science/article/pii/S0045782505000733",
                           "--no-download"])
        self.assertEqual(rc, 0)
        backend.get.assert_called_once_with("pii:S0045782505000733")
        self.assertEqual(resolve.call_args.args[0], "10.1016/x")

    def test_a_blocked_sciencedirect_url_reports_the_gate_without_the_chain(self):

        import litcli.cli as cli

        backend = mock.Mock()
        backend.get.side_effect = RuntimeError("[sciencedirect] gate: supply a cookie")
        with mock.patch("litcli.commands.fetch.get_all_backends",
                        return_value={"sciencedirect": backend}), \
             mock.patch("litcli.commands.fetch.fulltext_mod.resolve_fulltext") as resolve:
            rc = cli.main(["fetch", "S0045782505000733"])
        self.assertEqual(rc, 1)
        resolve.assert_not_called()
        self.assertIn("supply a cookie", self.err.getvalue())
