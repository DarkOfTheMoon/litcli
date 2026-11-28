"""The shared guarded-reader base (:class:`GatedBackend`) on its own.

The site table in ``test_gated_sites`` covers every arm; this file covers the base's own
branches, ones an arm reaches only by override or by luck: the token-route hooks, the refusal
fallbacks, and the 404 shapes. The subclass below is a site with nothing of its own.
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from litcli.backends._gated import GatedBackend
from litcli.errors import BotWall, NotFound, Paywalled, Unavailable
from litcli.transport import HttpError
from tests.http_stub import speed_up, stub

DOI = "10.1000/x"
LANDED = f"https://fake.test/article/{DOI}"
PAGE = ("<html><head><meta name='citation_title' content='A title'>"
        "<meta name='citation_doi' content='10.1000/x'></head><body></body></html>")
LINKED = ("<html><head><meta name='citation_title' content='A title'>"
          f"<meta name='citation_pdf_url' content='https://fake.test/doi/pdf/{DOI}.pdf'>"
          "</head><body></body></html>")
GATE = (403, "<html>Just a moment...</html>")


class FakeBackend(GatedBackend):
    """A site with no facts of its own: one host, one DOI, no PDF path."""

    DEFAULT_NAME = "fake"
    SITE_NAME = "Fake"
    SITE = "https://fake.test"
    KEY_PREFIX = "fake"
    GATE_KIND = "cf"
    KEY_FORMS = "a DOI, fake:<DOI> or a Fake URL"
    ALLOWED_HOSTS = ("fake.test",)


def backend(*, why="", data=None, link_missing=False, cls=FakeBackend):
    """A stubbed backend; ``why``/``data`` stand in for the token route's answer."""
    be = cls()
    speed_up(be)
    be._tdm_pdf = lambda _target: (data, why)
    if link_missing:
        def boom(*_a, **_k):
            raise RuntimeError("the link is on somebody else's host")
        be.extract_pdf_url = boom
    return be


def on_site(be, body, *more):
    """Queue the doi.org hop to this site, then ``body``, then any further answers."""
    stub(be, (302, "", {"location": LANDED}), (200, body), *more)


class NotFoundTest(unittest.TestCase):
    def test_a_404_on_the_read_is_no_such_item(self):
        be = backend()
        stub(be, (404, "gone"))
        with self.assertRaises(NotFound) as ctx:
            be.get(DOI)
        self.assertIn("no such item", str(ctx.exception))

    def test_a_404_on_the_download_is_no_such_item(self):
        be = backend()
        stub(be, (404, "gone"))
        with self.assertRaises(NotFound):
            be.get_attachment(DOI)

    def test_a_500_on_the_read_is_not_a_notfound(self):
        be = backend()
        stub(be, (500, "boom"))
        with self.assertRaises(HttpError):
            be.get(DOI)


class TokenRouteTest(unittest.TestCase):
    def test_bytes_from_the_token_route_never_touch_the_page(self):
        be = backend(data=b"%PDF-1.7 from the token API")
        rec = stub(be, (200, PAGE))
        self.assertTrue(be.get_attachment(DOI).startswith(b"%PDF"))
        self.assertEqual(rec.urls, [])

    def test_a_gated_page_reports_the_token_refusal(self):
        # The page route is walled off, but the token route said *why* it has nothing: that
        # sentence is the useful one, and the gate's own is not.
        be = backend(why="[fake] the token says not entitled")
        stub(be, GATE)
        with self.assertRaises(Unavailable) as ctx:
            be.get_attachment(DOI)
        self.assertIn("token says not entitled", str(ctx.exception))

    def test_a_gated_page_without_a_token_stays_a_gate(self):
        be = backend()
        stub(be, GATE)
        with self.assertRaises(BotWall):
            be.get_attachment(DOI)

    def test_a_link_on_another_host_reports_the_token_refusal(self):
        be = backend(why="[fake] the token says not entitled", link_missing=True)
        on_site(be, PAGE)
        with self.assertRaises(Unavailable) as ctx:
            be.get_attachment(DOI)
        self.assertIn("token says not entitled", str(ctx.exception))

    def test_a_link_on_another_host_without_a_token_stays_an_error(self):
        be = backend(link_missing=True)
        on_site(be, PAGE)
        with self.assertRaises(RuntimeError):
            be.get_attachment(DOI)

    def test_a_gated_download_with_a_token_reports_the_token_refusal(self):
        # The page came back even so, but the endpoint is walled: the token's sentence is what
        # tells the reader the session is the problem, not the item.
        be = backend(why="[fake] the token says not entitled")
        on_site(be, LINKED, GATE)
        with self.assertRaises(Unavailable) as ctx:
            be.get_attachment(DOI)
        self.assertIn("token says not entitled", str(ctx.exception))

    def test_a_gated_download_without_a_token_stays_a_gate(self):
        be = backend()
        on_site(be, LINKED, GATE)
        with self.assertRaises(Unavailable) as ctx:
            be.get_attachment(DOI)
        self.assertIn("gated", str(ctx.exception))

    def test_an_html_answer_from_the_endpoint_is_a_refusal(self):
        be = backend()
        on_site(be, LINKED, (200, "<html>login</html>"))
        with self.assertRaises(Paywalled) as ctx:
            be.get_attachment(DOI)
        self.assertIn("clearance cookie", str(ctx.exception))


class RefusalTest(unittest.TestCase):
    def test_a_page_with_no_link_refuses_with_the_base_wording(self):
        be = backend()
        on_site(be, PAGE)
        with self.assertRaises(Paywalled) as ctx:
            be.get_attachment(DOI)
        self.assertIn("carries no PDF link", str(ctx.exception))

    def test_a_token_refusal_wins_over_the_no_link_wording(self):
        be = backend(why="[fake] the token says not entitled")
        on_site(be, PAGE)
        with self.assertRaises(Paywalled) as ctx:
            be.get_attachment(DOI)
        self.assertIn("token says not entitled", str(ctx.exception))


class UntitledPageTest(unittest.TestCase):
    def test_a_page_with_no_title_is_a_parse_failure(self):
        be = backend()
        on_site(be, "<html><body></body></html>")
        with self.assertRaises(RuntimeError) as ctx:
            be.get(DOI)
        self.assertIn("could not parse", str(ctx.exception))


class DoiDroppingBackend(FakeBackend):
    """A parser that names no DOI of its own (ScienceDirect resolves one to its PII)."""

    def page_to_item(self, *args, **kw):
        item = super().page_to_item(*args, **kw)
        item.doi = ""
        return item


class PdfLandingTest(unittest.TestCase):
    def test_a_file_landing_needs_no_link(self):
        # The route served the file, so there is no page to read and the no-title rule is off.
        be = backend()
        stub(be, (302, "", {"location": "https://fake.test/download/x.pdf"}),
             (200, b"%PDF-1.7"))
        self.assertEqual(be.get(DOI).title, "")

    def test_a_file_landing_takes_the_key_doi_when_the_page_names_none(self):
        be = backend(cls=DoiDroppingBackend)
        stub(be, (302, "", {"location": "https://fake.test/download/x.pdf"}),
             (200, b"%PDF-1.7"))
        self.assertEqual(be.get(DOI).doi, DOI)


class PdfLinkTest(unittest.TestCase):
    def test_an_unexpected_host_costs_the_link_not_the_metadata(self):
        be = backend(link_missing=True)
        on_site(be, PAGE)
        self.assertEqual(be.get(DOI).attachments, [])
