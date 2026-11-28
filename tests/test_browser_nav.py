"""Page navigation: the tab, the challenge wait, and what a landing hands back."""
import os
import sys
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import litcli.browser as browser
import litcli.browser_nav as browser_nav
import litcli.paths as paths
from litcli.browser import Session
from tests.browser_case import SessionCase


class NavTest(SessionCase):
    def test_a_challenge_that_solves_is_waited_out(self):
        # A managed challenge paints "Just a moment..." first and replaces itself ~10 s later;
        # judged on the first paint every gated site reads as unusable while it is a direct
        # load away from the article.
        self.s.start()
        self.runtime.queue.append((403, "<html><title>Just a moment...</title></html>",
                                    "<html><title>APS Journals</title></html>"))
        answer = self.s.page("https://link.aps.org/")
        self.assertEqual((answer.status, "Just a moment" in answer.text), (200, False))

    def test_a_challenge_that_never_solves_keeps_its_gate(self):
        self.s.start()
        self.runtime.queue.append((403, "<html><title>Just a moment...</title></html>"))
        with mock.patch.object(browser_nav, "_CHALLENGE_WAIT", 0):
            answer = self.s.page("https://link.aps.org/")
        self.assertEqual(answer.status, 403)

    def test_a_challenge_that_outlasts_the_wait_is_navigated_once_more(self):
        # The clearance cookie belongs to the exchange, so a host that paces it past the wait
        # clears on the next load rather than this one: one more navigation is a second chance
        # at the article, not a second guess.
        self.s.start()
        self.runtime.queue.extend([(403, "<html><title>Just a moment...</title></html>"),
                                    (200, "<html><title>APS Journals</title></html>")])
        with mock.patch.object(browser_nav, "_CHALLENGE_WAIT", 0):
            answer = self.s.page("https://link.aps.org/")
        self.assertEqual((answer.status, "Just a moment" in answer.text), (200, False))

    def test_a_page_caught_mid_reload_is_read_again(self):
        # While the challenge swaps the document out, `content()` raises "the page is
        # navigating and changing the content"; that is the challenge in progress, not a dead
        # page, and it must not escape the wait.
        self.s.start()
        page = mock.MagicMock()
        page.goto.return_value = mock.Mock(status=403, headers={}, url="https://x/")
        page.content.side_effect = [
            browser.PlaywrightError("Page.content: Unable to retrieve content"),
            "<html><title>Just a moment...</title></html>",
            "<html><title>APS Journals</title></html>",
        ]
        with mock.patch.object(self.s, "_page", return_value=page), \
                mock.patch.object(browser_nav, "_CHALLENGE_WAIT", 5), \
                mock.patch.object(browser_nav, "_CHALLENGE_POLL", 0):
            answer = self.s.page("https://link.aps.org/")
        self.assertEqual((answer.status, "APS Journals" in answer.text), (200, True))

    def test_a_navigation_that_times_out_still_hands_back_the_page(self):
        # A managed challenge holds a subresource open past the navigation timeout, so `load`
        # never fires while the document is already usable: the timeout is no answer only if
        # nothing readable turns up afterwards.
        self.s.start()
        page = mock.MagicMock()
        page.goto.side_effect = [
            browser.PlaywrightTimeoutError("Page.goto: Timeout 30000ms exceeded."),
            mock.Mock(status=403, headers={}, url="https://x/"),
        ]
        page.content.side_effect = ["<html><title>Just a moment...</title></html>",
                                    "<html><title>AIAA</title></html>"]
        with mock.patch.object(self.s, "_page", return_value=page), \
                mock.patch.object(browser_nav, "_CHALLENGE_WAIT", 0):
            answer = self.s.page("https://arc.aiaa.org/")
        self.assertEqual((answer.status, "AIAA" in answer.text), (200, True))

    def test_a_navigation_aborted_outright_still_hands_back_the_page(self):
        # doi.org answers some links with the file itself and Chrome aborts the navigation
        # (net::ERR_ABORTED); that is not a dead host, the page is the answer.
        self.s.start()
        page = mock.MagicMock()
        page.goto.side_effect = browser.PlaywrightError(
            "Page.goto: net::ERR_ABORTED at https://doi.org/10.1063/1.870872")
        page.content.return_value = "<html><title>AIP</title></html>"
        with mock.patch.object(self.s, "_page", return_value=page):
            answer = self.s.page("https://doi.org/10.1063/1.870872")
        self.assertEqual((answer.status, "AIP" in answer.text), (200, True))

    def test_a_page_navigation_that_never_answers_reports_the_requested_address(self):
        # Same shared tab as in ``download``: a navigation that dies silently leaves the
        # previous item's address in the tab, and reporting it makes the caller believe the
        # document in hand came from somewhere else.
        self.s.start()
        page = mock.MagicMock()
        page.url = "https://x/previous"
        page.goto.side_effect = browser.PlaywrightTimeoutError("Page.goto: Timeout")
        page.content.return_value = "<html><title>Previous</title></html>"
        with mock.patch.object(self.s, "_page", return_value=page), \
                mock.patch.object(browser_nav, "_CHALLENGE_WAIT", 0):
            answer = self.s.page("https://x/current.pdf")
        self.assertEqual(answer.url, "https://x/current.pdf")

    def test_a_signed_in_profile_warms_site_root_before_giving_up(self):
        # The challenge follows the signed-in chain, not the IP: the root loads clean, the
        # clearance it sets belongs to the next load, and the article then renders.
        self.s._profile_source = "default"
        self.s.start()
        url = "https://www.sciencedirect.com/science/article/pii/S1"
        challenge = (403, "<html><title>Just a moment...</title></html>")
        self.runtime.queue.extend([challenge, challenge, (200, "<title>Journal</title>")])
        with mock.patch.object(browser_nav, "_CHALLENGE_WAIT", 0):
            answer = self.s.page(url)
        self.assertEqual(answer.status, 200)
        self.assertEqual(self.s._page().gotos,
                         [url] * 2 + ["https://www.sciencedirect.com/", url])

    def test_a_warm_up_that_is_interrupted_still_tries_the_address(self):
        # The challenge reloads its own document, so the root navigation can die under it with
        # "interrupted by another navigation". That is the warm-up failing, not the session:
        # the address still gets its turn rather than the whole read raising.
        self.s._profile_source = "default"
        self.s.start()
        url = "https://www.sciencedirect.com/science/article/pii/S1"
        challenge = mock.Mock(status=403, headers={}, url=url)
        good = mock.Mock(status=200, headers={}, url=url)
        answers = iter([challenge, challenge, browser.PlaywrightError("interrupted"), good])

        page = mock.MagicMock()
        page.url = url
        page.content.return_value = "<html><title>Just a moment...</title></html>"

        def goto(address, **kw):
            answer = next(answers)
            if isinstance(answer, Exception):
                raise answer
            page.content.return_value = ("<html><title>Just a moment...</title></html>"
                                         if answer is challenge else "<title>Journal</title>")
            return answer

        page.goto.side_effect = goto
        with mock.patch.object(self.s, "_page", return_value=page), \
                mock.patch.object(browser_nav, "_CHALLENGE_WAIT", 0):
            answer = self.s.page(url)
        self.assertEqual(answer.status, 200)

    def test_a_challenge_still_up_after_one_warm_cycle_gets_a_second(self):
        # The root's clearance is set asynchronously and belongs to the load after it, so a
        # first warm cycle can come back challenged too. One more cycle is what a bare
        # second command would have given it, without the caller having to know.
        self.s._profile_source = "default"
        self.s.start()
        url = "https://www.sciencedirect.com/science/article/pii/S1"
        challenge = (403, "<html><title>Just a moment...</title></html>")
        root = "https://www.sciencedirect.com/"
        self.runtime.queue.extend([challenge, challenge, (200, "<title>Journal</title>"),
                                   challenge, challenge, (200, "<title>Journal</title>"),
                                   (200, "<title>Article</title>")])
        with mock.patch.object(browser_nav, "_CHALLENGE_WAIT", 0):
            answer = self.s.page(url)
        self.assertEqual(answer.status, 200)
        gotos = self.s._page().gotos
        self.assertEqual(gotos.count(root), 2, gotos)

    def test_a_dedicated_profile_does_not_warm(self):
        self.s = Session(profile="dedicated", profile_source="config",
                         lease_factory=self.factory)
        self.s.start()
        challenge = (403, "<html>Just a moment...</html>")
        self.runtime.queue.extend([challenge, challenge, challenge])
        with mock.patch.object(browser_nav, "_CHALLENGE_WAIT", 0):
            self.s.page("https://www.sciencedirect.com/x")
        # address, then the one challenge retry — no root in between
        self.assertEqual(len(self.s._page().gotos), 2)

    def test_a_user_profile_spelled_another_way_still_warms(self):
        # The setting may name their directory through `..`; that is still the signed-in
        # profile the challenge follows, and a string compare would skip the warm-up.
        own = paths.user_browser_profile_dir()
        self.s = Session(profile=str(own / ".." / own.name), profile_source="config",
                         lease_factory=self.factory)
        self.s.start()
        url = "https://www.sciencedirect.com/science/article/pii/S1"
        self.runtime.queue.extend([(403, "<html><title>Just a moment...</title></html>"),
                                   (403, "<html><title>Just a moment...</title></html>"),
                                   (200, "<title>Journal</title>"),
                                   (200, "<title>Article</title>")])
        with mock.patch.object(browser_nav, "_CHALLENGE_WAIT", 0):
            self.s.page(url)
        self.assertIn("https://www.sciencedirect.com/", self.s._page().gotos)

    def test_cookies_are_asked_of_the_context_for_that_url(self):
        # A cookie is per-URL evidence; asking the jar for everything would count a
        # signed-in marker set for another host.
        self.s.start()
        self.runtime.jar = [{"name": "SD_REMOTEACCESS"}]
        self.assertEqual(self.s.cookies("https://www.sciencedirect.com/"),
                         [{"name": "SD_REMOTEACCESS"}])
        self.assertEqual(self.runtime.cookie_asks, [["https://www.sciencedirect.com/"]])

    def test_a_navigation_interrupted_by_the_challenges_own_reload_is_not_an_error(self):
        # A challenge replaces the document under the pending navigation and Playwright says
        # "interrupted by another navigation". That is the exchange in progress, not a dead
        # site; the document in hand is what the caller asked to judge.
        self.s.start()
        page = mock.MagicMock()
        page.url = "https://x/a"
        page.content.return_value = "<html><title>Just a moment...</title></html>"
        page.goto.side_effect = browser.PlaywrightError(
            'Page.goto: Navigation to "https://x/a" is interrupted by another navigation '
            'to "https://x/b"')
        with mock.patch.object(self.s, "_page", return_value=page), \
                mock.patch.object(browser_nav, "_CHALLENGE_WAIT", 0):
            answer = self.s.page("https://x/a")
        self.assertEqual(answer.status, 403)
        self.assertIn("Just a moment", answer.text)

    def test_a_gate_page_is_returned_not_raised(self):
        self.s.start()
        self.runtime.queue.append((403, "<html>__cf_chl</html>"))
        with mock.patch.object(browser_nav, "_CHALLENGE_WAIT", 0):
            self.assertEqual(self.s.page("https://x/a").status, 403)
