"""The ten guarded publisher readers, driven from one site table.

They share :mod:`litcli.backends._gated`; each test asserts the facts a subclass supplies (key
shapes, PDF path, gate wording) over the shared behaviour. IEEE is no table row (its identity is
an arnumber in the URL), so its cases live in :class:`IeeeTest`, below.
"""
import os
import sys
import unittest
from typing import ClassVar
from urllib.parse import urlparse

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from litcli.backends import _parse, acm, aiaa, aip, aps, cambridge, ieee, iop, sciencedirect, springer, tandf, wiley
from litcli.backends._cf_gate import is_waf_page
from litcli.errors import AuthRequired, BadInput, BotWall, NotFound, Paywalled, Unavailable
from litcli.transport import HttpError
from tests.http_stub import speed_up, stub

#: The licence block an open-access page carries.
LICENCE = ('<div class="creative-commons__description">This is an Open Access article.</div>')


class Site:
    """One publisher's facts: module, backend class, keys and pages."""

    #: The id the anchor names where no regex reads it off the URL (AIP/Cambridge read theirs
    #: off the modern path: the article id, not the PDF-file number).
    _ITEM_ID: ClassVar[dict] = {"sciencedirect": "S0263822319309574"}
    _NO_SESSION: ClassVar[dict] = {"springer": "no institution token"}
    #: The phrase it uses when a session is configured but the site is not entitled.
    _NOT_ENTITLED: ClassVar[dict] = {"springer": "was not accepted",
                                     "sciencedirect": "second ScienceDirect acceptance gate"}
    _SESSION_COOKIE: ClassVar[dict] = {"springer": "sim-inst-token=abc"}
    #: The literal form each "bare prefix is not a key" message must spell out; the empty key
    #: lives in ``test_gated_keys``.
    _PREFIX_FORM: ClassVar[dict] = {n: f"{n}:<DOI>" for n in (
        "acm", "aiaa", "aip", "aps", "cambridge", "iop", "springer", "tandf", "wiley")} \
        | {"sciencedirect": "PII"}
    #: The page's own open-access badge (SpringerLink uses a data attribute instead).
    _BADGE: ClassVar[dict] = {"springer": '<span data-test="open-access">OA</span>'}

    def __init__(self, name, module, backend, doi, page_url, pdf_url, modern_url=None):
        self.name = name
        self.module = module
        self.backend = backend
        self.doi = doi
        self.page_url = page_url
        self.pdf_url = pdf_url
        self.gate = "cf"  # every arm's gate kind
        self.modern_url = modern_url

    # -- per-site facts the generic cases read ---------------------------------

    @property
    def item_id(self):
        """The id the anchor carries ("" when it is the DOI); a regex site reads it like production."""
        if self.name in ("aip", "cambridge"):
            return self.backend().item_id(self.modern_url or self.page_url)
        return self._ITEM_ID.get(self.name, "")

    @property
    def key_arg(self):
        return self.item_id or self.doi

    @property
    def url_key(self):
        if self.doi in self.page_url:
            return f"doi:{self.doi}"
        return f"pii:{self.item_id}" if self.name == "sciencedirect" else f"url:{self.page_url}"

    def anchor(self, url):
        """A page's own href form: the path (and query) an on-site anchor carries."""
        parsed = urlparse(url)
        return parsed.path + (f"?{parsed.query}" if parsed.query else "")

    @property
    def suffix_url(self):
        """A related-item card's URL: the same PDF shape naming another item."""
        if self.name == "aip":
            return self.pdf_url.replace(self.item_id, "99999999")
        if self.name == "cambridge":
            return self.pdf_url.replace(self.item_id, "f" * 32)
        if self.name == "sciencedirect":
            return ("https://www.sciencedirect.com/science/article/pii/S0045782599002005"
                    "/pdfft?md5=" + "b" * 32 + "&pid=1-s2.0-S0045782599002005-main.pdf")
        return self.pdf_url.replace(self.doi, self.doi.rsplit("/", 1)[0] + "/other.1")

    @property
    def badge(self):
        return self._BADGE.get(self.name, '<span class="badge open-access">OA</span>')

    @property
    def refusal_no_session(self):
        return self._NO_SESSION.get(self.name, "no clearance cookie")

    @property
    def refusal_not_entitled(self):
        return self._NOT_ENTITLED.get(self.name, "not entitled")

    @property
    def session_cookie(self):
        return self._SESSION_COOKIE.get(self.name, "cf_clearance=abc")

    def not_in(self, *names):
        """True unless this site is one of ``names`` (a per-site exception at a use site)."""
        return self.name not in names

    # -- page and parser adapters ----------------------------------------------

    def page(self, pdf=True, oa=False, dc=False):
        if dc:
            return (f'<html><head><meta name="dc.title" content="{self.name} dc title">'
                    f'<meta name="dc.identifier" content="{self.doi}"></head>'
                    "<body></body></html>")
        meta = [f'<meta name="citation_title" content="{self.name} title">',
                f'<meta name="citation_doi" content="{self.doi}">']
        if pdf:
            meta.append(f'<meta name="citation_pdf_url" content="{self.pdf_url}">')
        if oa:
            meta.append(self.badge if self.name == "springer" else LICENCE)
        return "<html><head>" + "".join(meta) + "</head><body></body></html>"

    def to_item(self, page, key, url=""):
        """``page_to_item`` with the site's own arity (three sites take no landed URL)."""
        if self.name in ("sciencedirect", "springer", "wiley"):
            return self.module.page_to_item(page, key)
        return self.module.page_to_item(page, key, url)

    def pdf(self, page, want=True):
        """``extract_pdf_url`` with the site's own identity argument (none when ``want``)."""
        if not want:
            return self.module.extract_pdf_url(page)
        if self.name in ("aip", "cambridge"):
            return self.module.extract_pdf_url(page, self.doi, self.item_id)
        return self.module.extract_pdf_url(page, self.key_arg)

    def is_oa(self, page):
        return self.backend().is_open_access(page)


SITES = (
    Site("acm", acm, acm.AcmBackend, "10.1145/3290605.3300233",
         "https://dl.acm.org/doi/10.1145/3290605.3300233",
         "https://dl.acm.org/doi/pdf/10.1145/3290605.3300233"),
    Site("aps", aps, aps.ApsBackend, "10.1103/PhysRevLett.116.061102",
         "https://link.aps.org/doi/10.1103/PhysRevLett.116.061102",
         "https://link.aps.org/doi/pdf/10.1103/PhysRevLett.116.061102"),
    Site("iop", iop, iop.IopBackend, "10.1088/1674-1137/aea10c",
         "https://iopscience.iop.org/article/10.1088/1674-1137/aea10c",
         "https://iopscience.iop.org/article/10.1088/1674-1137/aea10c/pdf"),
    Site("tandf", tandf, tandf.TandfBackend, "10.1080/17460441.2026.2762809",
         "https://www.tandfonline.com/doi/full/10.1080/17460441.2026.2762809",
         "https://www.tandfonline.com/doi/pdf/10.1080/17460441.2026.2762809"),
    Site("aiaa", aiaa, aiaa.AiaaBackend, "10.2514/6.2018-1756",
         "https://arc.aiaa.org/doi/10.2514/6.2018-1756",
         "https://arc.aiaa.org/doi/pdf/10.2514/6.2018-1756"),
    Site("aip", aip, aip.AipBackend, "10.1063/1.5037640",
         "https://pubs.aip.org/doi/10.1063/1.5037640",
         "https://pubs.aip.org/pop/article-pdf/1/12/4022/260756/12345678/4022_1_online.pdf",
         modern_url=("https://pubs.aip.org/pop/article/1/12/4022/260756/"
                     "Local-modes-of-field-reversed-configurations")),
    Site("cambridge", cambridge, cambridge.CambridgeBackend, "10.1017/S0022112021000871",
         "https://www.cambridge.org/core/journals/journal-of-fluid-mechanics/article/slug/"
         "0f1e2d3c4b5a69788796a5b4c3d2e1f0",
         "https://www.cambridge.org/core/services/aop-cambridge-core/content/view/"
         "0f1e2d3c4b5a69788796a5b4c3d2e1f0/S0022112021000871.pdf"),
    Site("sciencedirect", sciencedirect, sciencedirect.ScienceDirectBackend,
         "10.1016/j.compstruct.2019.111063",
         "https://www.sciencedirect.com/science/article/pii/S0263822319309574",
         "https://www.sciencedirect.com/science/article/pii/S0263822319309574"
         "/pdfft?md5=" + "a" * 32 + "&pid=1-s2.0-S0263822319309574-main.pdf"),
    Site("springer", springer, springer.SpringerBackend, "10.1007/s00158-019-02321-1",
         "https://link.springer.com/article/10.1007/s00158-019-02321-1",
         "https://link.springer.com/content/pdf/10.1007/s00158-019-02321-1.pdf"),
    Site("wiley", wiley, wiley.WileyBackend, "10.1002/nme.6217",
         "https://onlinelibrary.wiley.com/doi/10.1002/nme.6217",
         "https://onlinelibrary.wiley.com/doi/pdfdirect/10.1002/nme.6217"),
)

#: The WAF page the site answers a JS-less client (empty body, 202 in the real response).
WAF_PAGE = '<html><head><script>window.gokuProps = {"key":"x"};</script></head></html>'
#: The same gate from F5's shield, served instead of the page with a 200 (Xplore).
TSPD_PAGE = ("<html><APM_DO_NOT_TOUCH>\n<script src=\"/TSPD/0807dc11?type=9\"></script>"
             "<head><title>Ieee title | IEEE Journals</title></head><body></body></html>")
BLOCK_PAGE = "<html><head><title>Just a moment...</title></head></html>"


class KeyShapeTest(unittest.TestCase):
    def test_the_doi_forms_normalize(self):
        for s in SITES:
            with self.subTest(s.name):
                self.assertEqual(s.module.normalize_key(s.doi), f"doi:{s.doi}")
                self.assertEqual(s.module.normalize_key(f"{s.name}:{s.doi}"), f"doi:{s.doi}")
                self.assertEqual(s.module.normalize_key(f"{s.name}/{s.doi}"), f"doi:{s.doi}")
        self.assertEqual(acm.normalize_key("https://dl.acm.org/doi/fullHtml/10.1145/3290605.3300233"),
                         "doi:10.1145/3290605.3300233")

    def test_an_item_url_yields_its_identifier(self):
        # Most URLs embed the DOI; Cambridge/ScienceDirect name an id or a PII instead.
        for s in SITES:
            with self.subTest(s.name):
                self.assertEqual(s.module.normalize_key(s.page_url), s.url_key)
                with self.assertRaises(BadInput):
                    s.module.normalize_key("https://example.org/x")
        (s,) = [s for s in SITES if s.modern_url]  # AIP's id is not the DOI: it stays a URL
        self.assertEqual(s.module.normalize_key(s.modern_url), f"url:{s.modern_url}")

    def test_a_bare_prefix_reports_the_documented_forms(self):
        # AIP's own wording is spelled out; the other rows would just echo constants.
        self.assertEqual((aip.AipBackend.SITE_NAME, aip.AipBackend.KEY_FORMS),
                         ("AIP Publishing", "a DOI, aip:<DOI> or AIP article URL"))
        for s in SITES:
            with self.subTest(s.name):
                with self.assertRaises(BadInput) as ctx:
                    s.module.normalize_key(f"{s.name}:")
                self.assertIn(f"[{s.name}]", str(ctx.exception))
                self.assertIn(s._PREFIX_FORM[s.name], str(ctx.exception))

    def test_a_pasted_tail_is_not_part_of_the_key(self):
        # A pasted tail must not reach the key: a ``url:`` key keeps separator and query, every
        # row drops the fragment.
        for s in SITES:
            with self.subTest(s.name):
                kept = f"url:{s.page_url}/" if s.url_key.startswith("url:") else s.url_key
                self.assertEqual(s.module.normalize_key(s.page_url + "/"), kept)
                kept = f"url:{s.page_url}?download=true" if s.url_key.startswith("url:") else s.url_key
                self.assertEqual(s.module.normalize_key(s.page_url + "?download=true"), kept)
                self.assertEqual(s.module.normalize_key(s.page_url + "#sec2"), s.url_key)
                for tail in (",", "?download=true", "#sec2", "}"):
                    self.assertEqual(s.module.normalize_key(s.doi + tail), f"doi:{s.doi}")
                self.assertEqual(s.module.normalize_key("(" + s.doi + ")"), f"doi:{s.doi}")

    def test_a_percent_encoded_doi_in_the_path_is_decoded(self):
        # Some links write the DOI slash as ``%2F``: it must not stay encoded.
        for s in SITES:
            with self.subTest(s.name):
                encoded = s.doi.replace("/", "%2F", 1)
                if s.doi in s.page_url:  # cambridge/sciencedirect paths carry no DOI
                    self.assertEqual(s.module.normalize_key(s.page_url.replace(s.doi, encoded)),
                                     s.url_key)
                self.assertEqual(s.module.normalize_key(encoded), f"doi:{s.doi}")


class PageParseTest(unittest.TestCase):
    def test_the_page_parses_and_names_its_pdf(self):
        for s in SITES:
            with self.subTest(s.name):
                page = s.page()
                item = s.to_item(page, s.url_key, s.page_url)
                self.assertEqual(item.title, f"{s.name} title")
                self.assertEqual(item.doi, s.doi)
                self.assertEqual(s.pdf(page), s.pdf_url)
                self.assertEqual(s.pdf(s.page(pdf=False), want=False), "")
                # The Dublin Core fallback is shared: a page with no Highwire meta still parses.
                self.assertEqual(s.to_item(s.page(dc=True), s.url_key).title, f"{s.name} dc title")

    def test_a_trailing_separator_on_the_meta_doi_is_dropped(self):
        page = ('<meta name="citation_title" content="t"><meta name="citation_doi" '
                'content="10.1145/3290605.3300233/">')
        self.assertEqual(acm.page_to_item(page, "url:x").doi, "10.1145/3290605.3300233")

    def test_an_off_host_pdf_link_raises(self):
        for s in SITES:
            with self.subTest(s.name):
                page = '<meta name="citation_pdf_url" content="https://evil.example.com/x.pdf">'
                with self.assertRaises(RuntimeError):
                    s.pdf(page)

    def test_a_pdf_landing_without_a_doi_is_an_item(self):
        # No title and no DOI: the URL is the identity, and parses.
        url = "https://dl.acm.org/asset/12345.pdf"
        be = acm.AcmBackend()
        speed_up(be)
        stub(be, (200, "%PDF-1.4 body"))
        item = be.get(url)
        self.assertEqual((item.key, item.doi, item.title), (f"url:{url}", "", ""))

    def test_an_apostrophe_inside_a_meta_value_is_content(self):
        # The value ends at the quote that opened it: an apostrophe is no delimiter.
        page = ('<meta name="citation_title" content="On Schrödinger\'s cat">'
                '<meta name="citation_author" content="O\'Brien, Kate">')
        item = acm.page_to_item(page, "url:x")
        self.assertEqual(item.title, "On Schrödinger's cat")
        self.assertEqual(item.creators, [{"family": "O'Brien", "given": "Kate"}])

    def test_a_padded_volume_and_issue_are_normalized_like_the_json_ld_path(self):
        # The meta value can carry markup or a stray space; ``_ld_fields`` always ran both
        # through the same normaliser, so the meta reader has to as well.
        page = ('<meta name="citation_title" content="t"><meta name="citation_volume" '
                'content="12&nbsp;"><meta name="citation_issue" content=" 3 ">')
        item = acm.page_to_item(page, "url:x")
        self.assertEqual((item.volume, item.issue), ("12", "3"))

    def test_a_title_tag_survives_whole_when_no_suffix_is_given(self):
        # ``title_suffix`` defaults to none: nothing is known to be chrome, so nothing is cut.
        html = "<html><head><title>Some Title | A Journal</title></head></html>"
        item = _parse.page_to_item(html, "url:x", source="s", title_suffix="")
        self.assertEqual(item.title, "Some Title | A Journal")

    def test_the_title_tag_tail_is_stripped_but_a_subtitle_survives(self):
        # The tail strip used to be greedy and ate "| Part II" too; a subtitle is content.
        for page, title in (("Some Title | Physics of Plasmas | AIP Publishing", "Some Title"),
                            ("On the cascade | Part II | Phys. Rev. Lett. | APS",
                             "On the cascade | Part II")):
            with self.subTest(title=title):
                html = f"<html><head><title>{page}</title></head></html>"
                self.assertEqual(aps.page_to_item(html, "url:x").title, title)
        page = ("<html><head><title>A study | Part 2 | J. Fluid Mech. | AIP Publishing"
                "</title></head></html>")
        self.assertEqual(aip.page_to_item(page, "url:x").title, "A study | Part 2")

    def test_every_inherited_get_carries_the_suffix_its_module_strips(self):
        # The inherited ``get`` parses through ``self.page_to_item``, so on such an arm the
        # suffix has to sit on the class too; aiaa was one without it, and its title-tag-only
        # pages kept the site chrome end to end. The three arms with their own ``get`` call
        # their module parser directly and need no attribute.
        for s in SITES:
            if "get" in vars(s.backend):
                continue
            with self.subTest(s.name):
                suffix = s.backend.TITLE_SUFFIX
                self.assertTrue(suffix, s.name)
                page = f"<html><head><title>Some Title | {suffix}</title></head></html>"
                self.assertEqual(s.module.page_to_item(page, "url:x").title, "Some Title")
                self.assertEqual(s.backend().page_to_item(page, "url:x").title, "Some Title")

    def test_the_platform_year_and_journal_beat_the_shared_tables_earlier_names(self):
        # The shared name table reads ``citation_online_date`` and ``dc.source`` ahead of the
        # names these two print, so an online-first article would be filed under its posting
        # year and a card's source as its journal. Their own names have to stay in front.
        page = ('<meta name="citation_title" content="t"><meta name="citation_author" content="A">'
                '<meta name="citation_date" content="2020/01/01">'
                '<meta name="citation_online_date" content="2021/02/02">'
                '<meta name="citation_container_title" content="Real Journal">'
                '<meta name="dc.source" content="DC Journal">')
        for mod in (springer, wiley):
            with self.subTest(mod.__name__):
                item = mod.page_to_item(page, "10.1000/x")
                self.assertEqual((item.year, item.container_title), ("2020", "Real Journal"))

    def test_a_card_whose_doi_extends_this_one_does_not_win(self):
        # A dot and more digits mean "inside a longer DOI", not "this item".
        page = ('<a href="/doi/pdf/10.1145/3290605.3300233">card</a>'
                '<a href="/doi/pdf/10.1145/3290605">this</a>')
        self.assertEqual(acm.extract_pdf_url(page, "10.1145/3290605"),
                         "https://dl.acm.org/doi/pdf/10.1145/3290605")

    def test_a_sibling_cards_pdf_anchor_is_not_taken(self):
        # Only this item's id may win; weak readers fall back to the card's anchor.
        for s in SITES:
            with self.subTest(s.name):
                card = f'<a href="{s.anchor(s.suffix_url)}">other</a>'
                own = f'<a href="{s.anchor(s.pdf_url)}">own</a>'
                alone = s.pdf(card)
                self.assertEqual(alone, s.suffix_url if s.not_in("sciencedirect", "springer",
                                                                 "wiley") else "")
                self.assertEqual(s.pdf(card + own), s.pdf_url)

    def test_the_article_id_not_the_pdf_file_number_names_the_item(self):
        # The card keeps the PDF-file number and differs in the id: a file-number needle loses.

        file_no = {"aip": "12345678", "cambridge": "S0022112021000871"}
        picked = [s for s in SITES if s.name in file_no]
        self.assertEqual([s.name for s in picked], ["aip", "cambridge"])
        for s in picked:
            with self.subTest(s.name):
                card = s.pdf_url.replace(s.item_id, "9" * 8)
                self.assertTrue(file_no[s.name] in card and s.item_id not in card)
                links = f'<a href="{card}">other</a><a href="{s.pdf_url}">own</a>'
                self.assertEqual(s.pdf(links), s.pdf_url)


class OpenAccessMarkerTest(unittest.TestCase):
    """The licence block is the marker — its class alone is carried by related cards too."""

    def test_the_licence_block_and_each_sites_badge_are_open_access(self):
        for s in SITES:
            with self.subTest(s.name):
                self.assertTrue(s.is_oa(s.page(oa=True)))
                self.assertTrue(s.is_oa(s.badge))

    def test_what_is_not_open_access_stays_unmarked(self):
        for s in SITES:
            with self.subTest(s.name):
                card = s.page() + '<div class="creative-commons__description">CC BY</div>'
                self.assertFalse(s.is_oa(card))
                # The nav says "Open Access" on every page, paywalled ones included.
                self.assertFalse(s.is_oa("<nav><a href=/oa>Open Access</a></nav>"))


class BackendTest(unittest.TestCase):
    def make(self, s):
        be = s.backend()
        speed_up(be)
        return be

    def land(self, s, *rest, page=None):
        """The backend with the DOI hop and its page stubbed, then whatever answers after."""
        be = self.make(s)
        return be, stub(be, (302, "", {"location": s.page_url}),
                        (200, s.page() if page is None else page), *rest)

    def test_capabilities_access_and_gate_kind(self):
        for s in SITES:
            with self.subTest(s.name):
                be = self.make(s)
                self.assertEqual(be.capabilities, {"read"})
                self.assertEqual(be.access, "entitled")
                self.assertEqual(s.backend.GATE_KIND, s.gate)

    def test_the_cookie_helpers_pass_the_sites_own_rows_and_name(self):
        # The wrapper passes hosts and name on; a cookie also needs a user agent.
        for s in SITES:
            with self.subTest(s.name):
                raw = (f"{s.backend.COOKIE_HOSTS[0]}\tTRUE\t/\tTRUE\t0\tcf_clearance\tabc\n"
                       ".example\tTRUE\t/\tTRUE\t0\tforeign\t1")
                self.assertEqual(s.module.load_cookie(raw), "cf_clearance=abc")
                with self.assertRaisesRegex(RuntimeError, rf"\[{s.name}\]"):
                    s.module.load_cookie("", "/nonexistent/x")
                with self.assertRaisesRegex(RuntimeError, "user_agent"):
                    s.backend(cookie="a=1")

    def test_a_doi_read_lands_on_the_site(self):
        # SpringerLink/Wiley build the article URL themselves; the rest start at doi.org.
        for s in SITES:
            with self.subTest(s.name):
                be, rec = self.land(s)
                item = be.get(s.doi)
                self.assertEqual(item.title, f"{s.name} title")
                self.assertEqual(item.attachments, [s.pdf_url])
                expected_first = (f"https://doi.org/{s.doi}" if s.not_in("springer", "wiley")
                                  else s.page_url)
                self.assertEqual(rec.urls[0], expected_first)
                self.assertEqual(rec.urls[-1], s.page_url)

    def test_get_attachment_returns_the_bytes(self):
        for s in SITES:
            with self.subTest(s.name):
                be, _ = self.land(s, (200, b"%PDF-1.7 bytes"))
                self.assertTrue(be.get_attachment(s.doi).startswith(b"%PDF"))

    def test_an_item_url_is_normalized_to_its_identifier(self):
        for s in SITES:
            with self.subTest(s.name):
                be, rec = self.land(s)
                self.assertEqual(be.get(s.page_url).key,
                                 f"doi:{s.doi}" if s.not_in("sciencedirect") else s.url_key)
                # A URL naming the DOI is re-resolved through doi.org; anything else is not.
                resolved = s.not_in("springer", "wiley") and s.doi in s.page_url
                expected_first = f"https://doi.org/{s.doi}" if resolved else s.page_url
                self.assertEqual(rec.urls[0], expected_first)

    def test_an_open_access_page_is_marked(self):
        for s in SITES:
            with self.subTest(s.name):
                be, _ = self.land(s, page=s.page(oa=True))
                item = be.get(s.doi)
                if s.not_in("sciencedirect", "wiley"):
                    self.assertTrue(item.extra.get("open_access"))
                    self.assertEqual(item.access, "oa")
                else:
                    self.assertFalse(item.extra.get("open_access"))
                    self.assertNotEqual(item.access, "oa")

    def test_a_page_without_a_licence_block_is_not_marked_open_access(self):
        for s in SITES:
            with self.subTest(s.name):
                be, _ = self.land(s)
                item = be.get(s.doi)
                self.assertFalse(item.extra.get("open_access"))
                self.assertNotEqual(item.access, "oa")

    def test_404_is_not_found(self):
        for s in SITES:
            with self.subTest(s.name):
                be = self.make(s)
                stub(be, (404, "<html>not found</html>"))
                with self.assertRaises(NotFound):
                    be.get(s.doi)

    def test_a_non_404_status_is_not_masked_as_not_found(self):
        for s in SITES:
            with self.subTest(s.name):
                be = self.make(s)
                stub(be, (401, "nope"))
                with self.assertRaises((AuthRequired, HttpError)):
                    be.get(s.doi)

    def test_a_sign_in_page_is_not_accepted_as_the_item(self):
        # A sign-in wall answered with a 200 must not become an item titled "Sign in to …".
        # ScienceDirect's ``get`` override is covered in ``test_sciencedirect``.
        page = ('<html><head><title>Sign in</title></head>'
                '<body><a href="/signin">Sign in</a></body></html>')
        for s in (s for s in SITES if s.not_in("sciencedirect")):
            with self.subTest(s.name):
                be, _ = self.land(s, page=page)
                with self.assertRaisesRegex(BotWall, "sign-in page"):
                    be.get(s.doi)

    def test_a_normal_page_linking_sign_in_is_still_an_item(self):
        for s in SITES:
            with self.subTest(s.name):
                page = s.page().replace("</head>", '<a href="/signin">Sign in</a></head>')
                be, _ = self.land(s, page=page)
                self.assertEqual(be.get(s.doi).title, f"{s.name} title")

    def test_a_doi_landing_elsewhere_is_not_found(self):
        # Landing-checking readers refuse it; SpringerLink/Wiley still parse the page.
        for s in SITES:
            with self.subTest(s.name):
                be = self.make(s)
                stub(be, (302, "", {"location": "https://example.org/x"}), (200, s.page()))
                if s.not_in("springer", "wiley"):
                    with self.assertRaises(NotFound):
                        be.get(s.doi)
                else:
                    self.assertEqual(be.get(s.doi).title, f"{s.name} title")

    def test_a_challenge_becomes_the_gate_message(self):
        # The whole-page gate names the wall by the site's own name.
        for s in SITES:
            with self.subTest(s.name):
                be = self.make(s)
                stub(be, (403, BLOCK_PAGE))
                with self.assertRaisesRegex(BotWall, rf"{s.backend.SITE_NAME}.*cookie_file"):
                    be.get(s.doi)

    def test_search_resolves_a_doi_and_ignores_a_word(self):
        for s in SITES:
            with self.subTest(s.name):
                be, _ = self.land(s)
                self.assertEqual(len(be.search(s.doi)), 1)
                self.assertEqual(be.search("a word"), [])

    def test_an_html_answer_without_a_session_names_the_missing_cookie(self):
        for s in SITES:
            with self.subTest(s.name):
                be, _ = self.land(s, (200, "<html>the page again</html>"))
                regex = rf"\[{s.name}\].*{s.refusal_no_session}"
                with self.assertRaisesRegex(Paywalled, regex):
                    be.get_attachment(s.doi)

    def test_an_html_answer_with_a_session_names_the_entitlement(self):
        # Cambridge's own wording is covered verbatim in ``test_cambridge``.
        for s in (s for s in SITES if s.not_in("cambridge")):
            with self.subTest(s.name):
                be = s.backend(cookie=s.session_cookie, user_agent="UA/1")
                speed_up(be)
                stub(be, (302, "", {"location": s.page_url}), (200, s.page()),
                     (200, "<html>the page again</html>"))
                with self.assertRaisesRegex(Paywalled, s.refusal_not_entitled):
                    be.get_attachment(s.doi)

    def test_a_whole_page_answer_to_the_download_names_the_wall(self):
        # The PDF endpoint answering the item page again is the wall, not a PDF.
        for s in SITES:
            with self.subTest(s.name):
                be, _ = self.land(s, (200, s.page()))
                with self.assertRaisesRegex(Paywalled, rf"\[{s.name}\].*no PDF bytes"):
                    be.get_attachment(s.doi)

    def test_an_answer_that_is_no_pdf_names_the_gate(self):
        # A gate is served as a 403 or a 200; the refused download is the wall.
        for s in SITES:
            for status in (403, 200):
                with self.subTest(s.name, status=status):
                    be, _ = self.land(s, (status, BLOCK_PAGE))
                    with self.assertRaisesRegex(Unavailable, "gated"):
                        be.get_attachment(s.doi)

    def test_the_cookie_reaches_the_hop_after_the_doi_org_redirect(self):
        # httpx rebuilds the cookie on a redirect: only the publisher hop carries it.
        for s in SITES:
            with self.subTest(s.name):
                be = s.backend(cookie="cf_clearance=abc", user_agent="Mozilla/5.0 Mine")
                rec = stub(be, (302, "", {"location": s.page_url}), (200, s.page()))
                be.get(s.doi)
                anonymous = [None, "cf_clearance=abc"]
                self.assertEqual(rec.cookies,
                                 anonymous if s.not_in("springer", "wiley")
                                 else ["cf_clearance=abc"] * 2)

    def test_the_seed_hosts_are_the_exact_site_hosts(self):
        # One host each: a parent zone would send the cookie twice. Multi-host sites follow.
        exact = {"aip": ["pubs.aip.org", "scitation.org"],
                 "sciencedirect": ["www.sciencedirect.com", "linkinghub.elsevier.com"],
                 "springer": ["link.springer.com", "www.nature.com", "biomedcentral.com"]}
        for s in SITES:
            with self.subTest(s.name):
                site_host = urlparse(s.backend.SITE or s.page_url).hostname
                be = s.backend(cookie="cf_clearance=abc", user_agent="Mozilla/5.0 Mine")
                self.assertIn(site_host, s.backend.COOKIE_HOSTS)
                self.assertEqual(sorted(be.seed_hosts), sorted(exact.get(s.name, [site_host])))

    def test_only_the_sites_own_cookie_rows_are_kept(self):
        # The foreign row is well-formed (a malformed one would be dropped for shape).
        for s in SITES:
            with self.subTest(s.name):
                raw = (f"{s.backend.COOKIE_HOSTS[0]}\tTRUE\t/\tTRUE\t0\tcf_clearance\tabc\n"
                       ".example\tTRUE\t/\tTRUE\t0\tforeign\t1")
                self.assertEqual(s.module.parse_cookie(raw), {"cf_clearance": "abc"})

    def test_the_host_is_matched_on_a_label_boundary(self):
        # ``evilacm.org`` contains ``acm.org`` as a substring, not as a label.
        self.assertEqual(acm.parse_cookie("evilacm.org\tTRUE\t/\tTRUE\t0\tcf_clearance\tx"), {})

    def test_a_httponly_marker_row_is_a_cookie_not_a_comment(self):
        # A browser export marks HttpOnly cookies with the prefix; a bare ``k=v`` after it.
        raw = ("# Netscape HTTP Cookie File\n"
               "#HttpOnly_.acm.org\tTRUE\t/\tTRUE\t0\tcf_clearance\tabc")
        for text, cookie in ((raw, {"cf_clearance": "abc"}),
                             ("#HttpOnly_cf=wrong", {"cf": "wrong"}),
                             ("#HttpOnly_.dl.acm.org TRUE / TRUE 0 cf_clearance abc",
                              {"cf_clearance": "abc"})):
            with self.subTest(text=text[-12:]):
                self.assertEqual(acm.parse_cookie(text), cookie)

    def test_the_most_specific_host_row_wins(self):
        # The clearance cookie is per exact hostname: order and parent zone must not decide.
        for rows, kept in ((("journals.aps.org", "link.aps.org"), "RIGHT"),
                           (("aps.org", "link.aps.org"), "RIGHT"),
                           (("aps.org", "journals.aps.org"), "DEEPER")):
            with self.subTest(rows=rows):
                raw = "\n".join(f"{h}\tTRUE\t/\tTRUE\t0\tcf_clearance\t{v}"
                                for h, v in zip(rows, ("PARENT_WRONG", kept), strict=True))
                self.assertEqual(aps.parse_cookie(raw), {"cf_clearance": kept})


class IopPathTest(unittest.TestCase):
    """An IOP DOI suffix carries slashes: the PDF anchor must be read whole, not cut short."""

    def test_a_slashed_doi_suffix_still_finds_the_pdf_path(self):
        href = '<a href="/article/10.1088/1674-1137/aea10c/pdf">PDF</a>'
        self.assertEqual(iop.extract_pdf_url(href),
                         "https://iopscience.iop.org/article/10.1088/1674-1137/aea10c/pdf")

    def test_a_meta_subpage_anchor_falls_back_to_the_template(self):
        page = '<a href="/article/10.1088/1742-6596/1382/1/012030/meta">meta</a>'
        self.assertEqual(iop.extract_pdf_url(page, "10.1088/1742-6596/1382/1/012030"),
                         "https://iopscience.iop.org/article/10.1088/1742-6596/1382/1/012030/pdf")

    def test_a_related_card_anchor_does_not_win(self):
        # Related-item cards carry the same path shape; only the anchor naming this DOI counts.
        page = ('<a href="/article/10.1088/1742-6596/1/1/011001/pdf">other</a>'
                '<a href="/article/10.1088/1742-6596/1382/1/012030/pdf">this</a>')
        self.assertEqual(iop.extract_pdf_url(page, "10.1088/1742-6596/1382/1/012030"),
                         "https://iopscience.iop.org/article/10.1088/1742-6596/1382/1/012030/pdf")


class IeeeTest(unittest.TestCase):
    URL = "https://ieeexplore.ieee.org/document/11682754/"

    def page(self, pdf=True):
        meta = ['<meta name="citation_title" content="Ieee title">',
                '<meta name="citation_doi" content="10.1109/JSTQE.2026.3731457">']
        if pdf:
            meta.append('<meta name="citation_pdf_url" '
                        'content="https://ieeexplore.ieee.org/stampPDF/getPDF.jsp'
                        '?tp=&arnumber=11682754">')
        return "<html><head>" + "".join(meta) + "</head><body></body></html>"

    def make(self):
        be = ieee.IeeeBackend()
        speed_up(be)
        return be

    def test_a_waf_page_is_a_gate(self):
        self.assertTrue(is_waf_page(WAF_PAGE, 202))
        self.assertTrue(is_waf_page("", 202))
        self.assertFalse(is_waf_page("<html>article</html>", 200))

    def test_the_traffic_shield_interstitial_is_a_gate(self):
        # F5 serves it with a 200 and the item title; AWS's challenge is a 202 naming a token.
        self.assertTrue(is_waf_page(TSPD_PAGE, 200))
        for status, page in ((200, TSPD_PAGE), (202, WAF_PAGE)):
            with self.subTest(status=status):
                be = self.make()
                stub(be, (status, page))
                with self.assertRaisesRegex(BotWall, "WAF.*aws-waf-token"):
                    be.get(self.URL)

    def test_a_sign_in_page_is_not_accepted_as_the_item(self):
        # Xplore redirects an unentitled session to /Xplore/login.jsp with a 200.
        be = self.make()
        stub(be, (302, "", {"location": "https://ieeexplore.ieee.org/Xplore/login.jsp"}),
             (200, "<html><head><title>Sign In to IEEE Xplore</title></head>"
                  "<body>Sign in</body></html>"))
        with self.assertRaisesRegex(BotWall, "sign-in page"):
            be.get(self.URL)

    def is_open_access(self, page):
        return ieee.IeeeBackend().is_open_access(page)

    def test_the_module_wrappers_pass_the_ieee_hosts_and_name(self):
        # The wrappers stand in for the re-exports; the name lands in the read failure.
        raw = "ieeexplore.ieee.org\tTRUE\t/\tTRUE\t0\tcf_clearance\tabc"
        self.assertEqual(ieee.parse_cookie(raw), {"cf_clearance": "abc"})
        self.assertEqual(ieee.load_cookie("cf_clearance=abc"), "cf_clearance=abc")
        with self.assertRaisesRegex(RuntimeError, r"\[ieee\]"):
            ieee.load_cookie("", "/nonexistent/x")
        self.assertEqual(ieee.page_to_item(self.page(), f"url:{self.URL}", self.URL).title,
                         "Ieee title")

    def test_the_nav_wording_alone_is_not_open_access_but_the_badge_is(self):
        # Xplore's nav and footer say "Open Access" on every page, paywalled ones included.
        self.assertFalse(self.is_open_access('<nav><a href="/xplore/access">Open Access</a></nav>'))
        self.assertTrue(self.is_open_access('<span class="document-badge open-access">OA</span>'))
        self.assertTrue(self.is_open_access("<span class='open-access'>OA</span>"))

    def test_the_meta_query_tail_survives(self):
        # stampPDF wants ``tag``/``isnumber`` beside ``arnumber``; the meta value is authoritative.
        page = ('<meta name="citation_pdf_url" content="https://ieeexplore.ieee.org/'
                'stampPDF/getPDF.jsp?tp=&arnumber=11682754&tag=1">')
        self.assertEqual(ieee.extract_pdf_url(page, "", "11682754"),
                         "https://ieeexplore.ieee.org/stampPDF/getPDF.jsp"
                         "?tp=&arnumber=11682754&tag=1")

    def test_an_arnumber_url_stays_a_url_then_becomes_the_page_doi(self):
        be = self.make()
        self.assertEqual(ieee.normalize_key(self.URL), f"url:{self.URL}")
        stub(be, (200, self.page()))
        self.assertEqual(be.get(self.URL).key, "doi:10.1109/JSTQE.2026.3731457")

    def test_the_pdf_endpoint_is_taken_from_the_page(self):
        be = self.make()
        stub(be, (200, self.page()))
        self.assertEqual(be.get(self.URL).attachments,
                         ["https://ieeexplore.ieee.org/stampPDF/getPDF.jsp?tp=&arnumber=11682754"])

    def test_the_template_needs_the_arnumber(self):
        # No link on the page: the rewrite must use the landed id, not an empty arnumber.
        be = self.make()
        stub(be, (200, self.page(pdf=False)))
        self.assertIn("arnumber=11682754", be.get(self.URL).attachments[0])

    def test_the_arnumber_is_read_out_of_either_url_shape(self):
        be = self.make()
        self.assertEqual(be.item_id(self.URL), "11682754")
        self.assertEqual(
            be.item_id("https://ieeexplore.ieee.org/stamp/stamp.jsp?tp=&arnumber=11682754"),
            "11682754")

    def test_a_login_redirect_is_reported_as_the_entitlement(self):
        be = ieee.IeeeBackend(cookie="aws-waf-token=abc", user_agent="UA/1")
        speed_up(be)
        stub(be, (200, self.page()),
             (302, "", {"location":
                        "https://ieeexplore.ieee.org/Xplore/login.jsp?authDecision=-203"}),
             (200, "<html>login</html>"))
        with self.assertRaisesRegex(Paywalled, "login page"):
            be.get_attachment(self.URL)

    def test_a_promoted_url_key_shares_the_memo(self):
        be = self.make()
        pdf = "https://ieeexplore.ieee.org/stampPDF/getPDF.jsp?tp=&arnumber=11682754"
        rec = stub(be, (200, self.page()), (200, b"%PDF-1.7"))
        be.get(self.URL)
        be.get_attachment("doi:10.1109/JSTQE.2026.3731457")
        self.assertEqual(rec.urls, [self.URL, pdf])


class SiteHostTest(unittest.TestCase):
    """Every entitled reader recognises its own host (an OA link found elsewhere may need it)."""

    def test_each_backend_claims_its_own_hosts_only(self):
        for s in SITES:
            with self.subTest(s.name):
                backend = s.backend()
                self.assertTrue(backend.matches_url(s.page_url))
                self.assertFalse(backend.matches_url("https://evil.example.org/a"))


class WordingTest(unittest.TestCase):
    """A refusal names its own cause: the site's config section, or the doi.org hop behind it."""

    def test_tandf_points_at_its_own_config_section(self):
        be = tandf.TandfBackend()
        speed_up(be)
        stub(be, (403, BLOCK_PAGE))
        with self.assertRaisesRegex(BotWall, r"Taylor & Francis.*\[backends\.tandf\]"):
            be.get("10.1080/17460441.2026.2762809")

    def test_a_403_on_the_doi_org_hop_names_the_hop(self):
        be = sciencedirect.ScienceDirectBackend()
        speed_up(be)
        stub(be, (403, BLOCK_PAGE))
        with self.assertRaisesRegex(BotWall, "doi.org"):
            be.get("10.1016/j.compstruct.2019.111063")


class NotFoundShapeTest(unittest.TestCase):
    """A gone article or PDF answers ``NotFound`` on all three requests, not a bare status."""

    PAGE = ('<meta name="citation_pdf_url" '
            'content="https://onlinelibrary.wiley.com/doi/pdfdirect/10.1002/nme.6217">')

    def test_a_missing_item_is_not_found_on_every_path(self):
        # The article request and the PDF's own request (the page answers, the file does not) map.
        for status in (404, 410):
            for read in ("get", "get_attachment"):
                with self.subTest(status=status, read=read):
                    be = wiley.WileyBackend()
                    speed_up(be)
                    stub(be, (status, ""))
                    with self.assertRaises(NotFound):
                        getattr(be, read)("10.1002/nme.6217")
            with self.subTest(status=status, page="answers"):
                be = wiley.WileyBackend()
                speed_up(be)
                stub(be, (200, self.PAGE), (status, ""))
                with self.assertRaises(NotFound):
                    be.get_attachment("10.1002/nme.6217")


if __name__ == "__main__":
    unittest.main()
