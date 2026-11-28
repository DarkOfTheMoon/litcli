"""The PDF download: where the bytes come from, the deadline, and the fallbacks."""
import os
import sys
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import litcli.browser as browser
import litcli.browser_fetch as browser_fetch
import litcli.browser_nav as browser_nav
from tests.browser_case import FakeClock, SessionCase
from tests.fake_browser import FakeDownload


class FetchTest(SessionCase):
    def test_a_download_returns_the_bytes(self):
        self.s.start()
        self.runtime.queue.append(b"%PDF-1.4 body")
        self.assertTrue(self.s.download("https://x/a.pdf").startswith(b"%PDF"))

    def test_a_download_interrupted_by_the_challenges_own_reload_still_delivers(self):
        # The same self-reload the probe tolerates happens under a file address too: the
        # challenge replaces the document and Playwright reports the navigation as
        # interrupted. That is the gate in progress, not a dead endpoint -- falling through to
        # the request context is what gets the bytes.
        self.s.start()
        self.runtime.queue.append(browser.PlaywrightError(
            'Page.goto: Navigation to "https://x/a.pdf" is interrupted by another navigation '
            'to "https://x/b"'))
        with mock.patch.object(browser_fetch, "_REDIRECT_GRACE", 0):
            self.assertTrue(self.s.download("https://x/a.pdf").startswith(b"%PDF"))
        (url, _kw), = self.s._runtime.context.request.calls
        self.assertEqual(url, "https://x/a.pdf")

    def test_a_pdf_gets_five_minutes_to_arrive(self):
        # The wait covers the challenge being solved and a slow link alike; four seconds cut
        # both off and sent the request context at the interstitial instead of the file.
        self.assertEqual(browser_fetch._DOWNLOAD_WAIT, 300.0)

    def test_the_navigation_and_the_transfer_share_one_clock(self):
        # Without a bound each of navigation, challenge wait and fallback request carried its
        # own full five minutes, so one dead item held the run for a quarter of an hour. The
        # navigation is now capped short of the whole, and the request gets only the rest.
        self.s.start()
        page = mock.MagicMock()
        page.url = "https://x/a.pdf"
        page.content.return_value = "<html>Just a moment...</html>"
        seen = {}
        clock = FakeClock()

        def goto(url, **kw):
            seen["goto"] = kw.get("timeout")
            clock.now += browser_fetch._NAV_WAIT  # the navigation spent its whole share
            return mock.Mock(status=200, headers={}, url=url)

        page.goto.side_effect = goto
        with mock.patch.object(self.s, "_page", return_value=page), \
                mock.patch.object(browser.time, "monotonic", clock), \
                mock.patch.object(browser_nav, "_CHALLENGE_POLL", 0):
            self.s.download("https://x/a.pdf")
        (_url, kw), = self.s._runtime.context.request.calls
        self.assertEqual(seen["goto"], browser_fetch._NAV_WAIT * 1000)
        self.assertEqual(kw["timeout"], (browser_fetch._DOWNLOAD_WAIT - browser_fetch._NAV_WAIT) * 1000,
                         "what the navigation spent is gone from the transfer's budget")

    def test_a_challenge_that_never_resolves_is_cut_at_the_deadline(self):
        # The loop used to poll only until its own five minutes, on top of the navigation's:
        # a host that never solves had the run sit there. One deadline ends it, and the
        # fallback request still gets its minimum rather than a zero timeout.
        self.s.start()
        page = mock.MagicMock()
        page.url = "https://x/am/pii/S1"
        page.content.return_value = "<html>Just a moment...</html>"
        clock = FakeClock()

        def goto(url, **_kw):
            clock.now += 3.5  # the navigation took almost all of the four seconds
            return mock.Mock(status=403, headers={}, url=url)

        page.goto.side_effect = goto
        polls = []

        def wait(ms):
            polls.append(ms)
            clock.now += ms / 1000.0

        page.wait_for_timeout.side_effect = wait
        with mock.patch.object(self.s, "_page", return_value=page), \
                mock.patch.object(browser.time, "monotonic", clock), \
                mock.patch.object(browser_fetch, "_DOWNLOAD_WAIT", 4.0), \
                mock.patch.object(browser_nav, "_CHALLENGE_POLL", 0.5):
            self.assertEqual(self.s.download("https://x/am/pii/S1"), b"%PDF inline")
        self.assertLessEqual(len(polls), 2, "the loop spent more than the navigation left")
        (_url, kw), = self.s._runtime.context.request.calls
        # The clock being spent must not cut the last-resort request to the leftover second:
        # it still gets the navigation's own budget.
        self.assertEqual(kw["timeout"], browser_fetch._FALLBACK_WAIT * 1000)

    def test_a_navigation_that_never_answers_does_not_reuse_the_last_file(self):
        # The tab is shared by every item of a run: when the navigation dies without a word,
        # ``page.url`` still shows the previous paper's PDF. Trusting it broke the wait at once
        # and re-requested the previous address, so the previous bytes were saved under the
        # current DOI.
        self.s.start()
        page = mock.MagicMock()
        page.url = "https://x/previous.pdf"
        page.goto.side_effect = browser.PlaywrightTimeoutError("Page.goto: Timeout")
        page.content.return_value = "%PDF-1.4 previous"
        with mock.patch.object(self.s, "_page", return_value=page), \
                mock.patch.object(browser_fetch, "_REDIRECT_GRACE", 0), \
                mock.patch.object(browser_nav, "_CHALLENGE_POLL", 0):
            data = self.s.download("https://x/current.pdf")
        self.assertTrue(data.startswith(b"%PDF"))
        (url, _kw), = self.s._runtime.context.request.calls
        self.assertEqual(url, "https://x/current.pdf")

    def test_a_download_that_starts_late_is_still_taken(self):
        # A gated host serves the interstitial and only becomes the file once it is solved.
        self.s.start()
        page = mock.MagicMock()
        page.goto.return_value = mock.Mock(status=403, headers={}, url="https://x/a.pdf")
        state = {"solved": False, "polls": 0}
        handlers = {}
        page.on.side_effect = lambda name, fn: handlers.__setitem__(name, fn)
        page.content.side_effect = lambda: ("<html>PDF viewer</html>" if state["solved"]
                                            else "<html>Just a moment...</html>")

        def wait(_ms):
            state["polls"] += 1
            if state["polls"] == 3:
                state["solved"] = True
                handlers["download"](FakeDownload(b"%PDF-1.4 late"))

        page.wait_for_timeout.side_effect = wait
        with mock.patch.object(self.s, "_page", return_value=page), \
                mock.patch.object(browser_nav, "_CHALLENGE_POLL", 0):
            data = self.s.download("https://x/a.pdf")
        self.assertTrue(data.startswith(b"%PDF"))
        self.assertEqual(state["polls"], 3)
        self.assertEqual(self.s._runtime.context.request.calls, [], "the file never arrived "
                         "as a download, so the fallback must not have run")

    def test_a_viewer_page_falls_back_without_burning_the_whole_wait(self):
        # An inline-rendered PDF never fires a download; waiting the full two minutes for one
        # would be dead time, so a document that is no longer a challenge means "read it now".
        self.s.start()
        page = mock.MagicMock()
        page.goto.return_value = mock.Mock(status=200, headers={}, url="https://x/a.pdf")
        page.content.return_value = '<html><embed type="application/pdf"></html>'
        page.url = "https://x/a.pdf"
        polls = []
        page.wait_for_timeout.side_effect = polls.append
        with mock.patch.object(self.s, "_page", return_value=page), \
                mock.patch.object(browser_nav, "_CHALLENGE_POLL", 0):
            data = self.s.download("https://x/a.pdf")
        self.assertTrue(data.startswith(b"%PDF"))
        self.assertLess(len(polls), 5)
        # The fallback keeps the patience of the download it stands in for, and the session's
        # other waits get their default back.
        (_url, kw), = self.s._runtime.context.request.calls
        self.assertAlmostEqual(kw["timeout"], browser_fetch._DOWNLOAD_WAIT * 1000, delta=1000)
        self.assertIsNone(self.s._runtime.context.timeout)  # None == the library default

    def test_a_file_reached_by_redirect_is_read_from_where_it_landed(self):
        # An open-archive route serves the viewer shell of itself and only then redirects to
        # the file's own signed address; asking the request context for the route instead gets
        # the site's bot check, not the file, so the fallback has to use the landed address.
        self.s.start()
        page = mock.MagicMock()
        page.goto.return_value = mock.Mock(status=200, headers={},
                                          url="https://x/am/pii/S1")
        page.url = "https://x/am/pii/S1"
        page.content.return_value = "<html><body></body></html>"  # the viewer shell
        landed = "https://cdn.example/1-s2.0-S1/am.pdf?sig=1"

        def wait(_ms):
            page.url = landed
            page.content.return_value = "<html><body></body></html>"

        page.wait_for_timeout.side_effect = wait
        with mock.patch.object(self.s, "_page", return_value=page), \
                mock.patch.object(browser_nav, "_CHALLENGE_POLL", 0):
            data = self.s.download("https://x/am/pii/S1")
        self.assertTrue(data.startswith(b"%PDF"))
        (url, _kw), = self.s._runtime.context.request.calls
        self.assertEqual(url, landed)

    def test_an_answer_in_place_is_not_waited_out_to_the_cap(self):
        # An unentitled endpoint may answer with a page at its own address instead of sending
        # the client anywhere; that document is the answer, and five minutes would be dead time.
        self.s.start()
        page = mock.MagicMock()
        page.goto.return_value = mock.Mock(status=200, headers={}, url="https://x/pii/S1/pdfft")
        page.url = "https://x/pii/S1/pdfft"
        page.content.return_value = "<html><title>ScienceDirect</title></html>"
        polls = []
        page.wait_for_timeout.side_effect = polls.append
        with mock.patch.object(self.s, "_page", return_value=page), \
                mock.patch.object(browser_nav, "_CHALLENGE_POLL", 0), \
                mock.patch.object(browser_fetch, "_REDIRECT_GRACE", 0):
            self.s.download("https://x/pii/S1/pdfft")
        self.assertLess(len(polls), 5)

    def test_a_navigation_that_never_answers_falls_back_instead_of_failing(self):
        # An endpoint that accepts the request and then says nothing (a handle 302ing to a
        # repository) runs the navigation out. The file is still worth one direct request,
        # which is where a dead navigation used to leave the caller empty-handed.
        self.s.start()
        page = mock.MagicMock()
        page.goto.side_effect = browser.PlaywrightTimeoutError("Page.goto: Timeout 300000ms "
                                                              "exceeded.")
        page.url = "https://hdl.handle.net/11511/123"
        page.content.return_value = "<html>" + "x" * 50 + "</html>"
        with mock.patch.object(self.s, "_page", return_value=page), \
                mock.patch.object(browser_nav, "_CHALLENGE_POLL", 0), \
                mock.patch.object(browser_fetch, "_REDIRECT_GRACE", 0):
            data = self.s.download("https://hdl.handle.net/11511/123")
        self.assertTrue(data.startswith(b"%PDF"))

    def test_a_browser_dying_mid_download_is_an_unavailable(self):
        # A Chrome closed while the download is awaited raises TargetClosedError, which is a
        # Playwright error and not a timeout: unmapped it leaves the typed catches behind.
        self.s.start()
        page = mock.MagicMock()
        page.goto.return_value = mock.Mock(status=403, headers={}, url="https://x/a.pdf")
        page.content.return_value = "<html>Just a moment...</html>"
        page.wait_for_timeout.side_effect = browser.PlaywrightError(
            "Target page, context or browser has been closed")
        with mock.patch.object(self.s, "_page", return_value=page), \
                mock.patch.object(browser_nav, "_CHALLENGE_POLL", 0), \
                self.assertRaises(browser.BrowserUnavailable):
            self.s.download("https://x/a.pdf")
