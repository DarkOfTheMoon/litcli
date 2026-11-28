"""Fixtures shared by the ``litcli survey run`` tests.

The fake sources answer the graph without a network, and `SurveyRunBase` holds the project a
test walks plus the helpers its assertions read.
"""

import argparse
import os
import sys
import tempfile
import unittest
from pathlib import Path
from typing import ClassVar
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from litcli import effort, project
from litcli.backends.base import NotSupportedError
from litcli.commands import survey
from litcli.errors import BotWall, Unavailable
from litcli.models import AcademicItem
from tests.fake_browser import FakeSession


def raising(exc):
    def fail(*_args, **_kw):
        raise exc
    return fail


class FakeDiscovery:
    """An OpenAlex-shaped source: one candidate, answered for every expansion."""

    name = "openalex"
    capabilities: ClassVar[set[str]] = {"read", "refs", "citing", "related"}

    def __init__(self, name=None):
        # Default to the class's own name, or a subclass's `name = "..."` would be clobbered.
        self.name = name or type(self).name
        self.references_calls = 0
        self.citing_calls = 0
        self.related_calls = 0

    def _candidate(self):
        return AcademicItem(source=self.name, key="W1", doi="10.1002/x", title="A candidate on wick boiling",
                            year="2020", cited_by_count=40,
                            extra={"openalex_type": "article", "referenced_works": []})

    def references(self, key, limit=5):
        self.references_calls += 1
        return [self._candidate()]

    def citing(self, key, limit=5):
        self.citing_calls += 1
        return []

    def related(self, key, limit=5):
        self.related_calls += 1
        return []


class WalledDiscovery(FakeDiscovery):
    """The preferred source while its budget is spent: every axis answers 429."""

    def references(self, key, limit=5):
        raise Unavailable("[openalex] HTTP 429: Too Many Requests")

    citing = related = references


class RankedDiscovery(FakeDiscovery):
    """Three candidates from one row, in an order that is not their score order.

    ``A`` answers the question least, ``B`` and ``C`` both answer it whole; the low envelope
    allows two, so a hop that admits as they arrive keeps ``A`` and a hop that ranks keeps the
    two that answer the question.
    """

    def references(self, key, limit=5):
        self.references_calls += 1
        return [self.candidate("A", "A note on flame stretch", 40),
                self.candidate("B", "Wick boiling in porous media", 0),
                self.candidate("C", "Wick boiling transition in a channel", 0)]

    def candidate(self, key, title, cited):
        return AcademicItem(source=self.name, key=key, doi=f"10.1002/{key}", title=title,
                            year="2020", cited_by_count=cited,
                            extra={"openalex_type": "article", "referenced_works": []})


class SharedReferenceDiscovery(FakeDiscovery):
    """Two candidates that share one reference with each other and nothing else."""

    def references(self, key, limit=5):
        self.references_calls += 1
        return [self.candidate("P", "Wick boiling one", ["W9"]),
                self.candidate("Q", "Wick boiling two", ["W9"])]

    def candidate(self, key, title, refs):
        return AcademicItem(source=self.name, key=key, doi=f"10.1002/{key}", title=title,
                            year="2020", cited_by_count=0,
                            extra={"openalex_type": "article", "referenced_works": refs})


class FanDiscovery(FakeDiscovery):
    """The seed fans out to a fixed list of works; nothing else expands."""

    def __init__(self, titles=None, cited=0):
        super().__init__()
        self.titles = titles if titles is not None else [f"Wick boiling in case {letter}"
                                                         for letter in "ABCD"]
        self.cited = cited

    @staticmethod
    def bare(key):
        # OpenAlex is asked with `doi:<DOI>` for a DOI-keyed row and with the bare DOI for a row
        # whose key is one: the fake has to accept both spellings.
        return key[len("doi:"):] if str(key).startswith("doi:") else str(key)

    def references(self, key, limit=5):
        self.references_calls += 1
        if self.bare(key) != "10.1002/seed":
            return []
        return [AcademicItem(source=self.name, key=f"W{place}", doi=f"10.1002/{place}",
                             title=title, year="2020", cited_by_count=self.cited,
                             extra={"openalex_type": "article", "referenced_works": []})
                for place, title in zip("ABCDEF", self.titles, strict=False)]


class ChainDiscovery(FakeDiscovery):
    """The seed points at one work, which points at one more, which points at nothing."""

    NEXT: ClassVar[dict] = {"10.1002/seed": ("A", 40), "10.1002/A": ("B", 0)}

    def references(self, key, limit=5):
        self.references_calls += 1
        nxt = self.NEXT.get(FanDiscovery.bare(key))
        if nxt is None:
            return []
        letter, cited = nxt
        return [AcademicItem(source=self.name, key=letter, doi=f"10.1002/{letter}",
                             title=f"Wick boiling in case {letter}", year="2020",
                             cited_by_count=cited,
                             extra={"openalex_type": "article", "referenced_works": []})]


class NullDiscovery(FakeDiscovery):
    """Every axis answers, empty: the walk can look anywhere and finds nothing."""

    def references(self, key, limit=5):
        self.references_calls += 1
        return []

    def citing(self, key, limit=5):
        self.citing_calls += 1
        return []

    def related(self, key, limit=5):
        self.related_calls += 1
        return []


class NeighbourOnly(FakeDiscovery):
    """A source that answers the neighbour axis alone: one charge per row, not three."""

    name = "neighbour"
    capabilities: ClassVar[set[str]] = {"read", "related"}

    def references(self, key, limit=5):
        raise NotSupportedError("references", self)

    citing = references


class FakePublisher:
    """A publisher backend whose attachment needs the live session, like the real ones."""

    name = "wiley"

    def __init__(self, session):
        self.session = session

    def matches_url(self, url):
        return True

    def get_attachment(self, doi):
        if self.session is not None and not self.session.alive():
            raise BotWall("the session is gone")
        return b"%PDF-1.4\n%fake\n"


class FakeLiveSession:
    """A session that is not running until started, like the real one on a cold machine."""

    def __init__(self):
        self.starts = 0
        self.terminations = 0
        self._up = False

    def alive(self):
        return self._up

    def start(self):
        self.starts += 1
        self._up = True

    def download(self, url):
        return b"%PDF-1.4\nbrowser\n"

    def close(self):
        self._up = False

    def terminate(self, force=True):
        self.terminations += 1
        self.forced = force
        self.close()




class SurveyRunBase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.project = project.create(Path(self._tmp.name), "wick boiling",
                                      seeds=["10.1002/seed"], floor=0.0, effort="low")
        project.append_seen(self.project, {"identity": "doi:10.1002/seed", "admit": True,
                                           "reason": "seed", "seed": "flag",
                                           "key": "10.1002/seed", "score": 0.0, "parts": {}})
        self.backend = FakeDiscovery()
        self.session = FakeSession()
        self.publisher = FakePublisher(self.session)
        self.deps = survey.Deps(
            backend=self.backend,
            resolve=lambda doi: {"has_fulltext": True, "kind": "wiley", "format": "pdf",
                                 "access": "entitled",
                                 "url": f"https://example.test/{doi}.pdf"},
            publishers={"wiley": self.publisher},
            session_alive=self.session_still_alive,
        )
        self.cfg = {}
        patcher = mock.patch.object(survey.cmd, "deps_from_config", lambda cfg, p: self.deps)
        patcher.start()
        self.addCleanup(patcher.stop)

    def session_still_alive(self):
        """A finite iterator in a test stands for "dies then stays dead"."""
        try:
            return self.session.alive()
        except StopIteration:
            return False

    def args(self, *extra):
        parser = argparse.ArgumentParser()
        sub = parser.add_subparsers(dest="survey_cmd")
        survey.add_run_parser(sub.add_parser("run"))
        parsed = parser.parse_args(["run", str(self.project.root), *extra])
        return parsed

    def seen_for(self, doi):
        rows = [r for r in project.read_seen(self.project)
                if r.get("identity") == f"doi:{doi}" and r.get("admit")]
        self.assertTrue(rows, f"no admitted seen row for {doi}")
        return rows[-1]

    def seed_trace_with_one_expanded_hop(self):
        """A checkpoint where the seed was already expanded and the candidate admitted."""
        project.append_seen(self.project, {"identity": "doi:10.1002/x", "admit": True,
                                           "reason": "score 2.00 >= 1.00", "hop": 1,
                                           "key": "W1", "doi": "10.1002/x", "score": 2.0,
                                           "parts": {}, "download": "ok"})
        project.append_trace(self.project, {"event": "start", "hop": 0})
        project.append_trace(self.project, {"event": "hop_end", "hop": 1, "new": 1,
                                            "expanded": ["doi:10.1002/seed"]})

    def hop_rows(self, hop):
        return {r["identity"]: r for r in project.read_seen(self.project)
                if r.get("hop") == hop and r.get("identity") != "doi:10.1002/seed"}

    def _reset_trace(self):
        """Drop the checkpoint and the trace a subTest wants to run again from scratch."""
        for stray in list(self.project.root.glob("seen.jsonl")):
            stray.unlink()
        trace = self.project.root / "trace.jsonl"
        if trace.exists():
            trace.unlink()

    def _envelope(self, **overrides):
        """Narrow one envelope cell for a test, on top of whatever level the project asks for."""
        real = effort.resolve

        def resolve(level, extra=None):
            row = real(level, extra)
            row.update(overrides)
            return row

        patcher = mock.patch.object(survey.effort, "resolve", resolve)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _expanded(self):
        return [identity for end in self._hop_ends() for identity in end["expanded"]]

    def _seed_trace_without_the_expansion(self, row):
        project.append_seen(self.project, row)
        project.append_trace(self.project, {"event": "start", "hop": 0})
        project.append_trace(self.project, {"event": "hop_end", "hop": 1, "new": 1,
                                            "expanded": ["doi:10.1002/seed"]})

    def make_legacy(self):
        path = self.project.root / "project.toml"
        path.write_text(path.read_text(encoding="utf-8").replace("floor = 0.0", "threshold = 2.5"),
                        encoding="utf-8")

    def _graph(self, *sources):
        self.deps.graph = list(sources)
        self.deps.by_name = {b.name: b for b in sources}

    def _hop_ends(self):
        return [e for e in project.read_trace(self.project) if e["event"] == "hop_end"]

    def _small_graph_budget(self, cap=2):
        """Shrink the per-source allowance so a test can spend it inside one hop."""
        real = effort.resolve

        def resolve(level, overrides=None):
            row = real(level, overrides)
            row["graph_cap"] = cap
            return row

        patcher = mock.patch.object(survey.effort, "resolve", resolve)
        patcher.start()
        self.addCleanup(patcher.stop)
