"""The copy path: which attachment a row is tried with, and what a failure costs it.

A gate or a dead session may cost the copy, never the candidate or the record.
"""
import contextlib
import io
import os
import sys
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from litcli import project
from litcli.commands import survey
from litcli.errors import BotWall, Unavailable
from litcli.models import AcademicItem
from tests.survey_fakes import FakePublisher, RankedDiscovery, SurveyRunBase, raising


class DownloadTest(SurveyRunBase):
    def test_a_browser_timeout_keeps_the_candidate_and_the_run(self):
        # A handle that 302s to a repository accepting `application/pdf` and then never
        # answering raises playwright's own TimeoutError, which is not an OSError: uncaught it
        # ended the whole run at hop 0, on a seed, with nothing walked.
        from litcli.browser import PlaywrightTimeoutError

        self.deps.publishers = {}  # the browser is the only route left, as it was on the handle
        self.deps.browser_fetch = raising(PlaywrightTimeoutError("Timeout 30000ms exceeded"))
        with contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(survey.cmd_survey_run(self.cfg, self.args()), 1)
        self.assertEqual(self.seen_for("10.1002/seed")["download"], "unavailable")
        self.assertTrue(self.seen_for("10.1002/x"))
        self.assertTrue(list((self.project.root / "corpus").glob("*.json")))

    def test_a_downloaded_copy_lands_in_the_corpus(self):
        survey.run_loop(self.project, self.deps)
        files = [p for p in (self.project.root / "corpus").iterdir() if p.suffix == ".pdf"]
        self.assertEqual(sorted(f.name for f in files),
                         ["10.1002_seed.pdf", "10.1002_x.pdf"])  # the seed copies too
        self.assertTrue(all(f.read_bytes().startswith(b"%PDF") for f in files))

    def test_a_gated_answer_falls_back_to_the_works_open_access_attachment(self):
        # Unpaywall answers a lot of DOIs with a publisher url that answers only a browser, and
        # the chain therefore never asks OpenAlex: the work's own OA attachment (arXiv here)
        # has to be the next thing tried, not the end of the download.
        self.deps.publishers = {}
        gated = "https://link.aps.org/pdf/10.1002/x"
        self.deps.resolve = lambda doi: {"has_fulltext": True, "kind": "unpaywall",
                                         "format": "pdf", "url": gated}
        self.backend.get = lambda key: AcademicItem(
            source="openalex", key="W1", doi="10.1002/x", title="t",
            attachments=["https://arxiv.org/pdf/1602.03837"])
        self.deps.browser_fetch = lambda url: (b"%PDF-1.4\narxiv\n"
                                               if "arxiv" in url else raising(BotWall("gate"))())
        patcher = mock.patch.object(survey.walk, "download_bytes", raising(BotWall("403")))
        patcher.start()
        self.addCleanup(patcher.stop)
        survey.run_loop(self.project, self.deps)
        self.assertEqual(self.seen_for("10.1002/x")["download"], "ok")
        self.assertIn(b"arxiv", (self.project.root / "corpus" / "10.1002_x.pdf").read_bytes())

    def test_a_corpus_file_carries_one_extension(self):
        # safe_filename(..., "") leaves a trailing dot, so appending ".pdf" to it yields
        # "10.1002_x..pdf".
        survey.run_loop(self.project, self.deps)
        names = [p.name for p in (self.project.root / "corpus").iterdir()]
        self.assertTrue(names)
        self.assertTrue(all(".." not in name for name in names), names)
    def test_a_browser_that_dies_mid_hop_falls_back_for_that_download(self):
        self.session.alive = iter([True, False]).__next__
        survey.run_loop(self.project, self.deps)
        self.assertEqual(self.seen_for("10.1002/x")["download"], "cookie")
        self.assertIsNone(self.publisher.session)

    def test_a_demoted_candidate_is_not_downloaded(self):
        # A publisher allowance can run out inside one hop, which would mask the rule: keep it
        # open so the only thing that can stop `A` from being asked is that the cap demoted it
        # (it is on the frontier, to be expanded, but it never enters the collection).
        self._envelope(admit=1, publisher_cap=6, max_hops=3)
        self.deps.graph = [RankedDiscovery()]
        asked = []
        real = self.deps.resolve
        self.deps.resolve = lambda doi: (asked.append(doi), real(doi))[1]
        survey.run_loop(self.project, self.deps)
        self.assertIn("10.1002/B", asked)
        self.assertNotIn("10.1002/A", asked)

    def test_a_gated_open_access_link_is_fetched_through_the_browser(self):
        # Unpaywall answers many DOIs with an OA PDF url on a publisher host that sits behind
        # its bot gate (link.aps.org does): plain HTTP gets a 403, while the same url in the
        # live browser is one page request away from the bytes.
        self.deps.publishers = {}
        self.deps.resolve = lambda doi: {"has_fulltext": True, "kind": "unpaywall",
                                         "format": "pdf",
                                         "url": f"https://link.aps.org/pdf/{doi}"}
        asked = []
        self.deps.browser_fetch = lambda url: asked.append(url) or b"%PDF-1.4\n%live\n"
        patcher = mock.patch.object(survey.walk, "download_bytes", raising(BotWall("403")))
        patcher.start()
        self.addCleanup(patcher.stop)
        survey.run_loop(self.project, self.deps)
        self.assertEqual(self.seen_for("10.1002/x")["download"], "ok")
        self.assertIn("https://link.aps.org/pdf/10.1002/x", asked)

    def test_plain_http_is_tried_before_the_browser(self):
        self.deps.publishers = {}
        self.deps.resolve = lambda doi: {"has_fulltext": True, "kind": "unpaywall",
                                         "format": "pdf", "url": f"https://e.test/{doi}.pdf"}
        asked = []
        self.deps.browser_fetch = lambda url: asked.append(url) or b"%PDF-1.4\n%live\n"
        patcher = mock.patch.object(survey.walk, "download_bytes",
                                    lambda url: b"%PDF-1.4\n%plain\n")
        patcher.start()
        self.addCleanup(patcher.stop)
        survey.run_loop(self.project, self.deps)
        self.assertEqual(self.seen_for("10.1002/x")["download"], "ok")
        self.assertEqual(asked, [])  # no publisher matched, and plain HTTP answered

    def test_a_copy_that_landed_after_the_browser_died_counts_as_landed(self):
        # The cookie retry records its copy as `cookie`, not `ok`: the exit code has to see it.
        self.session.alive = iter([True, False]).__next__
        with contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(survey.cmd_survey_run(self.cfg, self.args()), 0)
        self.assertTrue(list((self.project.root / "corpus").glob("*.pdf")))

    def test_the_seed_is_downloaded_like_any_admitted_work(self):
        # A seed is admitted without ever being scored, so the only path that used to download
        # was the new-candidate one: the seed kept no copy at all, and the survey left without
        # the work it was started from.
        survey.run_loop(self.project, self.deps)
        self.assertEqual(self.seen_for("10.1002/seed")["download"], "ok")
        self.assertTrue((self.project.root / "corpus" / "10.1002_seed.pdf").exists())

    def test_a_gate_on_download_keeps_the_candidate(self):
        self.deps.resolve = raising(BotWall("gate"))
        survey.run_loop(self.project, self.deps)
        rec = self.seen_for("10.1002/x")
        self.assertTrue(rec["admit"])
        self.assertEqual(rec["download"], "unavailable")

    def test_a_download_that_raises_anything_still_lands_its_row(self):
        with mock.patch.object(survey.walk, "_download",
                               raising(TimeoutError("Timeout 30000ms exceeded"))), \
                contextlib.redirect_stderr(io.StringIO()), \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(survey.cmd_survey_run(self.cfg, self.args()), 1)
        self.assertEqual(self.seen_for("10.1002/seed")["download"], "error:TimeoutError")

    def test_a_candidate_without_a_doi_is_recorded_but_not_downloaded(self):
        self.backend._candidate = lambda: AcademicItem(
            source="openalex", key="W9", doi="", title="No DOI", year="2020",
            cited_by_count=40, extra={"openalex_type": "article", "referenced_works": []})
        calls = []
        self.deps.resolve = lambda doi: calls.append(doi) or {"has_fulltext": True}
        survey.run_loop(self.project, self.deps)
        rows = [r for r in project.read_seen(self.project)
                if r.get("key") == "W9" and r.get("admit")]
        self.assertTrue(rows)
        self.assertEqual(rows[-1]["download"], "no-doi")
        self.assertEqual(calls, ["10.1002/seed"])  # the seed, not the DOI-less candidate
        self.assertTrue([p for p in (self.project.root / "corpus").iterdir()
                         if p.suffix == ".json"])

    def test_a_download_cut_by_the_dying_browser_retries_without_the_session(self):
        # A window that closes while the bytes are being fetched is the browser's failurenym,
        # not the site's: that one download goes out again cookie-only.
        seen = []

        class Cutting(FakePublisher):
            def get_attachment(self, doi):
                seen.append(self.session)
                if self.session is not None:
                    raise Unavailable("the session browser failed during the download")
                return b"%PDF-1.4\n%fake\n"

        self.deps.publishers = {"wiley": Cutting(self.session)}
        # the hop start and the seed's download both see it alive; then it is gone
        answers = iter([True, True, False, False])
        self.session.alive = lambda: next(answers, False)
        survey.run_loop(self.project, self.deps)
        self.assertEqual(self.seen_for("10.1002/x")["download"], "cookie")
        self.assertEqual(len(seen), 3)  # the seed, then its retry, then the candidate
        self.assertIsNone(seen[1])

    def test_a_resume_does_not_download_the_seed_again(self):
        survey.run_loop(self.project, self.deps)
        asked = []
        self.deps.resolve = lambda doi: asked.append(doi) or {"has_fulltext": False}
        survey.run_loop(self.project, self.deps)
        self.assertNotIn("10.1002/seed", asked)
