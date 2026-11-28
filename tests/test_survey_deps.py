"""`deps_from_config`: the sources, sessions and caps a single run is wired with."""
import contextlib
import io
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from litcli import browser_broker as broker
from litcli.commands import survey
from litcli.errors import BadInput
from tests.survey_fakes import FakeDiscovery, FakeLiveSession


class DepsFromConfigTest(unittest.TestCase):
    def build(self, cfg, backends):
        from litcli.models import AcademicItem  # noqa: F401  (import side effect only)

        class Discovery:
            name = "openalex"

        with mock.patch.object(survey.walk, "get_all_backends", lambda c, corpora=False: backends):
            return survey.deps_from_config(cfg, mock.Mock(root=Path("/tmp")))

    def test_an_enabled_browser_is_the_survey_session(self):
        # The browser is what gets past a gated OA link, and that has nothing to do with a
        # publisher subscription: with `[browser] enabled` a survey has to carry one even when
        # no publisher is configured at all.
        session = FakeLiveSession()
        with mock.patch.object(survey.walk, "session_from_config", lambda cfg: session):
            deps = self.build({"browser": {"enabled": True}}, {"openalex": mock.Mock()})
        self.assertIsNotNone(deps.browser_fetch)
        self.assertTrue(deps.session_alive())  # and starting it is the first check's job
        self.assertEqual(session.starts, 1)
        self.assertEqual(deps.browser_fetch("https://e.test/x.pdf"), b"%PDF-1.4\nbrowser\n")

    def test_a_browser_that_cannot_start_is_just_no_browser_for_the_copy(self):
        # Starting the session is the first check's job, and Playwright can refuse it for
        # reasons of its own (its Error is neither LitcliError nor OSError, and it escaped the
        # hop loop when it came out of here): the copy takes the cookie path, the walk goes on.
        class Broken(FakeLiveSession):
            def start(self):
                raise broker.BrokerUnavailable("the browser broker did not come up")

        session = Broken()
        with mock.patch.object(survey.walk, "session_from_config", lambda cfg: session):
            deps = self.build({"browser": {"enabled": True}}, {"openalex": mock.Mock()})
            self.assertFalse(deps.session_alive())  # inside the patch: the clause is read now

    def test_the_graph_sources_follow_a_fixed_preference(self):
        # OpenAlex first (it has the richest graph), then the services that can stand in when
        # its shared budget is gone: S2's graph, then the CC0 link service, then the deposits.
        seen: list[str] = []

        def optional(name, cfg):
            seen.append(name)
            made = mock.Mock()
            made.name = name
            return made

        with mock.patch("litcli.commands.keys.optional_backend", optional), \
                mock.patch.object(survey.walk, "session_from_config", lambda cfg: None):
            graph = {}
            for label in ("openalex", "crossref"):
                graph[label] = mock.Mock()
                graph[label].name = label
            deps = self.build({}, graph)
        self.assertEqual([b.name for b in deps.sources()],
                         ["openalex", "semanticscholar", "opencitations", "crossref",
                          "europepmc"])
        self.assertEqual(seen, ["semanticscholar", "opencitations", "europepmc"])

    def test_a_source_claiming_an_axis_it_never_implemented_is_dropped(self):
        # Otherwise the first hop dies on an AttributeError, which used to escape the run.
        class Broken:
            name = "semanticscholar"
            capabilities = frozenset({"read", "refs"})

        with mock.patch("litcli.commands.keys.optional_backend", lambda name, cfg: None), \
                mock.patch.object(survey.walk, "session_from_config", lambda cfg: None):
            deps = self.build({}, {"openalex": FakeDiscovery(), "semanticscholar": Broken()})
        self.assertEqual([b.name for b in deps.sources()], ["openalex"])

    def test_an_openalex_only_the_fallback_built_is_still_the_deps_backend(self):
        # `keys` adds an unconfigured openalex as a keyless fallback; the OA-location lookup
        # and the fulltext chain hang off `deps.backend`, which stayed None here — so the
        # walk's own OA links silently vanished although the instance was right there.
        oa = mock.Mock()
        oa.name = "openalex"

        def optional(name, cfg):
            return oa if name == "openalex" else None

        cross = mock.Mock()
        cross.name = "crossref"
        with mock.patch("litcli.commands.keys.optional_backend", optional), \
                mock.patch.object(survey.walk, "session_from_config", lambda cfg: None):
            deps = self.build({}, {"crossref": cross})
        self.assertIs(deps.backend, oa)

    def test_a_keyless_graph_source_participates_unconfigured(self):
        # Nothing configured but crossref: S2 and OpenCitations are keyless, so the walk still
        # has a graph instead of dying on the 429 of a source nobody can now reach.
        def optional(name, cfg):
            if name != "semanticscholar":
                return None
            made = mock.Mock()
            made.name = name
            return made

        with mock.patch("litcli.commands.keys.optional_backend", optional), \
                mock.patch.object(survey.walk, "session_from_config", lambda cfg: None):
            only = mock.Mock()
            only.name = "crossref"
            deps = self.build({}, {"crossref": only})
        self.assertIsNone(deps.backend)
        self.assertEqual([b.name for b in deps.sources()], ["semanticscholar", "crossref"])

    def test_no_graph_source_at_all_is_an_error_that_names_them(self):
        with mock.patch("litcli.commands.keys.optional_backend", lambda name, cfg: None), \
                mock.patch.object(survey.walk, "session_from_config", lambda cfg: None), \
                self.assertRaises(BadInput) as caught:
            self.build({}, {})
        self.assertIn("semanticscholar", str(caught.exception))

    def test_the_run_stops_the_browser_it_started(self):
        # A survey run is one of many, and `close` only detaches: left at that, every run
        # leaves a browser behind, forever. `terminate` stops what this process started and
        # leaves one it merely attached to alone — which is what keeps a signed-in browser
        # the user opened up by hand.
        session = FakeLiveSession()
        with mock.patch.object(survey.walk, "session_from_config", lambda cfg: session):
            deps = self.build({"browser": {"enabled": True}}, {"openalex": mock.Mock()})
        deps.session_alive()
        deps.close()
        self.assertEqual(session.terminations, 1)

    def test_the_run_ends_with_a_gentle_stop(self):
        # A gentle stop leaves a browser alone when somebody else is still using it: a fetch
        # running in another process keeps its lease, and a lone run still leaves nothing
        # behind (the broker exits on its own once the lease is let go).
        session = FakeLiveSession()
        with mock.patch.object(survey.walk, "session_from_config", lambda cfg: session):
            deps = self.build({"browser": {"enabled": True}}, {"openalex": mock.Mock()})
        deps.close()
        self.assertIs(session.forced, False)

    def test_a_profile_held_elsewhere_is_noted_once_for_the_whole_run(self):
        # The check runs at every hop, so a note per check would bury the walk in the same
        # line; a person needs to read it once and know every copy went cookie-only.
        class Busy(FakeLiveSession):
            def start(self):
                raise broker.ProfileBusy("the browser profile is in use by a visible browser")

        session = Busy()
        with mock.patch.object(survey.walk, "session_from_config", lambda cfg: session), \
                contextlib.redirect_stderr(io.StringIO()) as err:
            deps = self.build({"browser": {"enabled": True}}, {"openalex": mock.Mock()})
            for _ in range(3):
                self.assertFalse(deps.session_alive())
        lines = [line for line in err.getvalue().splitlines() if "[browser]" in line]
        self.assertEqual(len(lines), 1)
        self.assertIn("in use", lines[0])

    def test_a_reused_publisher_session_is_stopped_by_the_run_too(self):
        from litcli.backends._entitled import EntitledBackend

        class Publisher(EntitledBackend):
            def get(self, key):
                raise NotImplementedError

        shared = FakeLiveSession()
        publisher = object.__new__(Publisher)
        publisher.session = shared
        with mock.patch.object(survey.walk, "session_from_config",
                               mock.Mock(side_effect=AssertionError("built a second one"))):
            deps = self.build({"browser": {"enabled": True}},
                              {"openalex": mock.Mock(), "wiley": publisher})
        deps.close()
        self.assertEqual(shared.terminations, 1)

    def test_without_the_browser_section_nothing_starts(self):
        deps = self.build({}, {"openalex": mock.Mock()})
        self.assertIsNone(deps.browser_fetch)
        self.assertTrue(deps.session_alive())

    def test_a_publisher_session_is_reused_rather_than_replaced(self):
        from litcli.backends._entitled import EntitledBackend

        class Publisher(EntitledBackend):
            def get(self, key):
                raise NotImplementedError

        shared = FakeLiveSession()
        publisher = object.__new__(Publisher)
        publisher.session = shared
        with mock.patch.object(survey.walk, "session_from_config",
                               mock.Mock(side_effect=AssertionError("built a second one"))):
            deps = self.build({"browser": {"enabled": True}},
                              {"openalex": mock.Mock(), "wiley": publisher})
        self.assertIs(deps.browser_fetch.__self__, shared)
