"""`litcli survey new`: the question, its filters and its seeds, written to a project.

``survey new`` is the only place a survey's constraints are set, so it is where they must land
in the file verbatim. Without ``--seed`` it runs one opening search and takes the first
candidates as the initial cluster; an opening search that finds nothing is an error, not an
empty survey.
"""
import argparse
import contextlib
import io
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from litcli import project
from litcli.commands import survey
from litcli.errors import BadInput, BotWall, NotFound
from litcli.models import AcademicItem


class FakeBackend:
    name = "openalex"

    def __init__(self):
        self.search_calls = 0
        self.hits = [AcademicItem(source="openalex", key=f"W{i}", title=f"hit {i}",
                                  doi=f"10.1/{i}", year="2020") for i in range(5)]
        self.resolved: list[AcademicItem] = []  # what a title lookup answers instead
        self.work_ids: dict[str, str] = {}  # doi -> its W id, what `get` answers

    def search(self, query, limit=10, filters=None):
        self.search_calls += 1
        if filters and filters.get("title"):  # a resolution, not the opening search
            return self.resolved
        return self.hits[:limit]

    def get(self, key):
        work_id = self.work_ids.get(str(key))
        if work_id is None:
            raise NotFound(str(key))
        return AcademicItem(source="openalex", key=work_id, title="t",
                            doi=str(key) if str(key).startswith("10.") else "",
                            extra={"openalex_id": f"https://openalex.org/{work_id}"})


class SurveyNewTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.backend = FakeBackend()
        self.cfg = {}
        patcher = mock.patch.object(survey.cmd, "get_all_backends",
                                    lambda cfg, corpora=False: {"openalex": self.backend})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(self._tmp.cleanup)

    def args(self, *argv):
        parser = argparse.ArgumentParser()
        sub = parser.add_subparsers(dest="survey_cmd")
        survey.add_new_parser(sub.add_parser("new"))
        parsed = parser.parse_args(["new", "wick", "boiling", *argv])
        parsed.root = str(self.root)
        return parsed

    def run_cmd(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = survey.cmd_survey_new(self.cfg, self.args(*argv))
        return code, out.getvalue()

    def run_cmd_err(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = survey.cmd_survey_new(self.cfg, self.args(*argv))
        return code, out.getvalue(), err.getvalue()

    def on_question(self):
        """Opening hits that carry the question, for the tests not about a weak opening."""
        self.backend.hits = [AcademicItem(source="openalex", key=f"W{i}",
                                          title=f"hit {i} of wick boiling",
                                          doi=f"10.1/{i}", year="2020") for i in range(5)]

    def only_project(self):
        dirs = [d for d in self.root.iterdir() if d.is_dir()]
        self.assertEqual(len(dirs), 1)
        return dirs[0]

    def test_only_the_slug_goes_to_stdout(self):
        code, out = self.run_cmd("--seed", "10.1002/x")
        self.assertEqual(code, 0)
        self.assertEqual(out.strip(), self.only_project().name)
        self.assertTrue(out.strip().startswith("wick_boiling"))

    def test_filters_reach_the_project_file(self):
        self.run_cmd("--seed", "10.1002/x", "--year", "2019-2024", "--type", "review",
                     "--container", "Nature")
        p = project.load(self.only_project())
        self.assertEqual((p.year_from, p.year_to), ("2019", "2024"))
        self.assertEqual(p.type_weight, {"review": 2.0})
        self.assertEqual(p.container, "Nature")
        self.assertEqual(p.floor, project.DEFAULT_FLOOR)
        self.assertEqual(p.effort, "medium")

    def test_an_open_ended_year_is_recognised(self):
        _code, out = self.run_cmd("--seed", "10.1002/x", "--year", "2019-")
        p = project.load(self.root / out.strip())
        self.assertEqual((p.year_from, p.year_to), ("2019", ""))
        _code, out = self.run_cmd("--seed", "10.1002/x", "--year", "-2024")
        p = project.load(self.root / out.strip())
        self.assertEqual((p.year_from, p.year_to), ("", "2024"))

    def test_a_seed_is_recorded_as_a_seed(self):
        self.run_cmd("--seed", "10.1002/x")
        p = project.load(self.only_project())
        self.assertEqual(p.seeds, ["10.1002/x"])
        rows = project.read_seen(p)
        self.assertEqual(rows[0]["identity"], "doi:10.1002/x")
        self.assertTrue(rows[0]["admit"])
        self.assertEqual(rows[0]["reason"], "seed")

    def test_seeds_skip_the_search(self):
        self.run_cmd("--seed", "10.1002/x")
        self.assertEqual(self.backend.search_calls, 0)

    def test_without_seeds_the_opening_search_supplies_three(self):
        self.on_question()
        self.run_cmd()
        self.assertEqual(self.backend.search_calls, 1)  # on the question: no deeper pass
        p = project.load(self.only_project())
        self.assertEqual(len(p.seeds), 3)
        self.assertEqual(len(project.read_seen(p)), 3)
        self.assertTrue(all(r["seed"] == "search" for r in project.read_seen(p)))

    def test_seeds_that_share_nothing_with_the_question_are_refused(self):
        # The seeds decide the whole walk and bypass the year and evidence filters; three
        # unrelated ones send it into a neighbouring field. A second, deeper pass on the same
        # question cannot rescue these, so the project is not created at all.
        code, _out, err = self.run_cmd_err()
        self.assertEqual(code, 2)
        self.assertIn("neighbouring", err)
        self.assertIn("hit 0", err)
        self.assertEqual([d for d in self.root.iterdir() if d.is_dir()], [])

    def test_the_refusal_lists_the_candidates_with_their_dois(self):
        # The rows are what a caller can pass back as --seed; without the identifier the
        # refusal only says "no".
        _code, _out, err = self.run_cmd_err()
        self.assertIn("10.1/0", err)

    def test_a_weak_opening_is_retried_deeper_and_the_on_question_row_wins(self):
        # The top of an opening list can be off the question while rows further down answer
        # it. Settling on the top three without reading deeper is what walked into a
        # neighbouring field.
        self.backend.hits = [AcademicItem(source="openalex", key=f"W{i}", title=f"hit {i}",
                                          doi=f"10.1/{i}", year="2020") for i in range(8)]
        self.backend.hits[5] = AcademicItem(source="openalex", key="W5",
                                            title="wick boiling in a grooved tube",
                                            doi="10.1/5", year="2020")
        code, out = self.run_cmd()
        self.assertEqual(code, 0)
        seeds = project.load(self.root / out.strip()).seeds
        self.assertEqual(seeds, ["W5"])

    def test_a_typed_seed_off_the_question_is_only_warned_about(self):
        # The caller chose it, so it stands and the project is made.
        code, _out = self.run_cmd("--seed", "10.1002/x")
        self.assertEqual(code, 0)
        self.assertEqual(project.load(self.only_project()).seeds, ["10.1002/x"])

    def test_the_floor_decides_what_counts_as_weak(self):
        # With --floor 0 nothing is below the floor, so an off-question opening is not refused.
        code, _out = self.run_cmd("--floor", "0")
        self.assertEqual(code, 0)
        self.assertEqual(len(project.load(self.only_project()).seeds), 3)

    def test_the_weak_warning_says_how_many_seeds_it_did_not_list(self):
        # The list stops at three; without the count the reader cannot tell a fourth seed
        # from none.
        self.backend.work_ids = {doi: "W" + doi[-1] for doi in ("10.9/a", "10.9/b",
                                                                "10.9/c", "10.9/d")}
        _code, _out, err = self.run_cmd_err("--seed", "10.9/a", "--seed", "10.9/b",
                                            "--seed", "10.9/c", "--seed", "10.9/d")
        self.assertIn("and 1 more", err)

    def test_seeds_on_the_question_are_not_flagged(self):
        self.backend.hits = [AcademicItem(source="openalex", key=f"W{i}",
                                          title=f"hit {i} of wick boiling", doi=f"10.1/{i}")
                             for i in range(3)]
        _code, _out, err = self.run_cmd_err()
        self.assertNotIn("neighbouring", err)

    def test_a_typed_seed_is_judged_against_the_given_floor(self):
        # The audit view flags `weak` by the project's floor; the new-time warning used to
        # compare against the default 0.2 whatever --floor said, so the two could disagree.
        def get(_key):
            return AcademicItem(source="openalex", key="W7", doi="10.7/z", title="wick x",
                                extra={"openalex_id": "https://openalex.org/W7"})

        self.backend.get = get
        _code, _out, err = self.run_cmd_err("--seed", "W7", "--floor", "0.3")
        self.assertIn("neighbouring", err)

    def test_the_opening_asks_every_source_and_takes_the_closest_titles(self):
        # The opening used to stop at the first source that returned three hits and keep them
        # unranked: whatever that one source's own order was decided the whole walk, and the
        # other sources were never asked (a live run followed the wrong field this way).
        other = FakeBackend()
        other.name = "crossref"
        other.hits = [AcademicItem(source="crossref", key="10.5/rom", title="wick boiling review",
                                   doi="10.5/rom", year="2020")]
        with mock.patch.object(survey.cmd, "get_all_backends",
                               lambda cfg, corpora=False: {"openalex": self.backend,
                                                           "crossref": other}):
            self.run_cmd()
        self.assertEqual(other.search_calls, 1)
        seeds = project.load(self.only_project()).seeds
        self.assertIn("10.5/rom", seeds)
        self.assertEqual(seeds[0], "10.5/rom")

    def test_a_search_seed_is_stored_as_its_work_id(self):
        # The seed-citer bonus compares against graph references, which are work ids: a DOI
        # here could never match, and the bonus would be dead for every search seed.
        self.on_question()
        self.run_cmd()
        self.assertEqual(project.load(self.only_project()).seeds, ["W0", "W1", "W2"])

    def test_a_seed_only_another_source_can_address_is_kept(self):
        # The opening search fans out over every source, and the walk asks each source in its
        # own spelling. A Semantic Scholar paperId with no title to look up by is walkable as
        # it stands; dropping it with a "no title" note loses a seed for no reason.
        s2_id = "a" * 40
        self.backend.hits = [AcademicItem(source="semanticscholar", key=s2_id, title=""),
                             AcademicItem(source="openalex", key="W1", title="wick boiling",
                                          doi="10.1/1")]
        code, _out = self.run_cmd()
        self.assertEqual(code, 0)
        self.assertIn(s2_id, project.load(self.only_project()).seeds)

    def test_a_seed_no_source_can_address_is_still_dropped(self):
        # The other half: an arXiv id the walk has no spelling for and no title to look up by
        # cannot be expanded by anything, so it stays a note rather than a seed that 404s.
        self.backend.hits = [AcademicItem(source="arxiv", key="hep-th/9901001", title="")]
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            code, _out = self.run_cmd()
        self.assertEqual(code, 2)
        self.assertIn("no title", err.getvalue())

    def test_a_resolved_seed_is_stored_under_its_work_id(self):
        # Resolution hands back an openalex item whose key is its DOI (`doi or oid`), but the
        # seed-citer bonus compares against bare W-ids: storing the DOI keeps the bonus dead.
        self.backend.hits = [AcademicItem(source="arxiv", key="0702012",
                                          title="Saturated pool boiling", year="2007")]
        self.backend.resolved = [AcademicItem(source="openalex", key="10.1/77",
                                              title="Saturated pool boiling", year="2007",
                                              extra={"openalex_id": "https://openalex.org/W77"})]
        self.run_cmd()
        p = project.load(self.only_project())
        self.assertEqual(p.seeds, ["W77"])
        self.assertEqual([r["key"] for r in project.read_seen(p)], ["W77"])

    def test_an_explicit_doi_seed_is_stored_under_its_work_id(self):
        self.backend.work_ids = {"10.1002/xhoff": "W9"}
        self.run_cmd("--seed", "10.1002/xhoff")
        p = project.load(self.only_project())
        self.assertEqual(p.seeds, ["W9"])
        row = project.read_seen(p)[0]
        self.assertEqual(row["key"], "W9")
        self.assertEqual(row["identity"], "doi:10.1002/xhoff")  # what the user typed stays

    def test_an_explicit_seed_the_graph_does_not_know_keeps_its_spelling(self):
        self.backend.work_ids = {}
        self.run_cmd("--seed", "10.1002/xhoff")
        self.assertEqual(project.load(self.only_project()).seeds, ["10.1002/xhoff"])

    def test_a_title_seed_is_looked_up_and_stored_as_the_work_it_names(self):
        # A title is a spelling only a search can place. Left as typed it has no DOI and no
        # work id, so the walk can never expand it and the audit reads its coverage as 0
        # whatever the title says.
        self.backend.resolved = [AcademicItem(source="openalex", key="10.1/77",
                                              doi="10.1/77", title="Saturated pool boiling",
                                              year="2007",
                                              extra={"openalex_id": "https://openalex.org/W77"})]
        code, _out = self.run_cmd("--seed", "Saturated pool boiling")
        self.assertEqual(code, 0)
        row = project.read_seen(project.load(self.only_project()))[0]
        self.assertEqual((row["key"], row["title"], row["doi"]),
                         ("W77", "Saturated pool boiling", "10.1/77"))
        self.assertEqual(row["identity"], "title:Saturated pool boiling")  # what was typed

    def test_a_title_seed_nothing_is_found_under_keeps_its_title(self):
        # The row still has to say what the seed is: an empty title reads as off the question.
        _code, _out, err = self.run_cmd_err("--seed", "Some unmapped paper")
        row = project.read_seen(project.load(self.only_project()))[0]
        self.assertEqual((row["key"], row["title"]), ("Some unmapped paper", "Some unmapped paper"))
        self.assertIn("Some unmapped paper", err)

    def test_a_prefix_typed_seed_loses_its_prefix(self):
        # `doi:` is not expandable as typed (`/works/doi:doi:10.x`), and the prefix would end
        # up inside the identity as well.
        self.backend.work_ids = {"10.9/y": "W8"}
        self.run_cmd("--seed", "doi:10.9/y")
        p = project.load(self.only_project())
        self.assertEqual(p.seeds, ["W8"])
        self.assertEqual(project.read_seen(p)[0]["identity"], "doi:10.9/y")

    def test_a_flag_seed_carries_the_doi_its_download_needs(self):
        # The seed is downloaded like any admitted work, so its row must carry a DOI even when
        # the user typed a work id.
        self.backend.work_ids = {"W7": "W7"}

        def get(key):
            return AcademicItem(source="openalex", key="W7", doi="10.7/z", title="Seeded",
                                extra={"openalex_id": "https://openalex.org/W7"})
        self.backend.get = get
        self.run_cmd("--seed", "W7")
        row = project.read_seen(project.load(self.only_project()))[0]
        self.assertEqual((row["key"], row["doi"], row["title"]), ("W7", "10.7/z", "Seeded"))

    def test_a_seed_from_another_source_is_resolved_to_an_openalex_work(self):
        # The walk expands OpenAlex ids only (`/works/<id>`); a seed straight from arXiv keeps
        # an arXiv id and 404s the very first hop, which is the default path, not an edge.
        self.backend.hits = [AcademicItem(source="arxiv", key="0702012",
                                          title="Saturated pool boiling", year="2007")]
        self.backend.resolved = [AcademicItem(source="openalex", key="W77", doi="10.1/77",
                                              title="Saturated pool boiling", year="2007")]
        self.run_cmd()
        p = project.load(self.only_project())
        self.assertEqual(p.seeds, ["W77"])
        self.assertEqual([r["key"] for r in project.read_seen(p)], ["W77"])

    def test_a_seed_that_cannot_be_resolved_is_dropped_with_a_note(self):
        # An arXiv id is a spelling no graph source takes, and the lookup finds nothing.
        self.backend.hits = [AcademicItem(source="arxiv", key="hep-th/9901001", title="gone",
                                          year="2007"),
                             AcademicItem(source="openalex", key="W5", doi="10.1/5",
                                          title="wick boiling kept", year="2020")]
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.run_cmd()
        self.assertEqual(project.load(self.only_project()).seeds, ["W5"])
        self.assertIn("hep-th/9901001", err.getvalue())

    def test_a_doi_seed_from_another_source_is_kept_without_a_lookup(self):
        # ``/works/doi:…`` is as expandable as a W-id, so a DOI seed needs no conversion.
        self.backend.hits = [AcademicItem(source="crossref", key="10.1002/x",
                                          title="wick boiling", year="2020")]
        self.run_cmd()
        self.assertEqual(project.load(self.only_project()).seeds, ["10.1002/x"])
        self.assertEqual(self.backend.search_calls, 1)  # the opening search, no title lookup

    def test_a_seed_lookup_that_fails_once_is_retried(self):
        # This lookup is the entry point of the whole run and OpenAlex answers 429 on a burst;
        # the backend already retried what it counts as transport failure, so one more try here
        # costs a second and keeps the seed from silently losing its work id.
        self.backend.work_ids = {"10.9/y": "W8"}
        real, calls = self.backend.get, []

        def flaky(key):
            calls.append(key)
            if len(calls) == 1:
                raise BotWall("429 Too Many Requests")
            return real(key)

        self.backend.get = flaky
        self.run_cmd("--seed", "10.9/y")
        self.assertEqual(project.load(self.only_project()).seeds, ["W8"])

    def test_an_empty_opening_search_is_an_error(self):
        self.backend.hits = []
        code, out = self.run_cmd()
        self.assertEqual(code, 2)
        self.assertEqual(out, "")

    def test_an_explicit_floor_and_effort_are_kept(self):
        self.run_cmd("--seed", "10.1002/x", "--floor", "0.4", "--effort", "max")
        p = project.load(self.only_project())
        self.assertEqual(p.floor, 0.4)
        self.assertEqual(p.effort, "max")

    def test_a_floor_outside_the_evidence_scale_is_refused(self):
        # The knob changed units from a score total to 0..1 evidence; `--floor 2.5` from old
        # habit would silently admit nothing.
        with self.assertRaises(BadInput) as caught:
            self.run_cmd("--seed", "10.1002/x", "--floor", "2.5")
        self.assertIn("0..1", str(caught.exception))

    def test_a_bad_effort_is_refused_by_the_parser(self):
        with self.assertRaises(SystemExit):
            self.run_cmd("--seed", "10.1002/x", "--effort", "insane")
    def test_a_seed_without_a_title_or_expandable_key_is_dropped(self):
        self.backend.hits = [AcademicItem(source="arxiv", key="hep-th/9901001", title="",
                                          year="2007"),
                             AcademicItem(source="openalex", key="W5",
                                          title="wick boiling kept", year="2020")]
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.run_cmd()
        self.assertEqual(project.load(self.only_project()).seeds, ["W5"])
        self.assertIn("no title", err.getvalue())
