"""The walk's own rules: what a hop admits, expands, retries and stops on.

The loop is driven hop by hop against fake sources; the copy path and the signals have their
own modules.
"""
import contextlib
import io
import os
import sys
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from litcli import effort, project
from litcli.commands import survey
from litcli.errors import NotFound, Unavailable
from litcli.models import AcademicItem
from litcli.transport import HttpError
from tests.survey_fakes import (
    ChainDiscovery,
    FakeDiscovery,
    FanDiscovery,
    NeighbourOnly,
    NullDiscovery,
    RankedDiscovery,
    SharedReferenceDiscovery,
    SurveyRunBase,
    WalledDiscovery,
    raising,
)


class LoopTest(SurveyRunBase):
    def test_a_hop_keeps_its_best_candidates_not_its_first(self):
        # The cap used to be spent as candidates arrived, so with a threshold that let most of
        # a hop through, "the first two the source happened to return" decided the collection.
        self.deps.graph = [RankedDiscovery()]
        survey.run_loop(self.project, self.deps)
        rows = self.hop_rows(1)
        self.assertTrue(rows["doi:10.1002/b"]["admit"])
        self.assertTrue(rows["doi:10.1002/c"]["admit"])
        self.assertFalse(rows["doi:10.1002/a"]["admit"])
        self.assertIn("rank", rows["doi:10.1002/a"]["reason"])

    def test_a_demoted_candidate_above_the_floor_is_expanded_on_a_later_hop(self):
        # The cap decides who enters the collection, not who the walk can still look at: with
        # `admit` below `frontier` the pool used to drain every hop and the run "saturated"
        # after five works on a question that had plenty more.
        self._envelope(admit=2, frontier=4, streak=2, max_hops=6)
        self.deps.graph = [FanDiscovery()]
        survey.run_loop(self.project, self.deps)
        rows = self.hop_rows(1)
        self.assertEqual(sorted(identity for identity, row in rows.items() if "rank" in
                                row["reason"]), ["doi:10.1002/c", "doi:10.1002/d"])
        expanded = self._expanded()
        self.assertIn("doi:10.1002/c", expanded)
        self.assertIn("doi:10.1002/d", expanded)

    def test_a_refused_below_floor_candidate_is_not_expanded(self):
        # The floor is the opposite call: junk stays out of the collection *and* out of the
        # walk, or every broad question would spend its quota on works about something else.
        self.project.floor = 0.6
        self._envelope(admit=2, frontier=4, streak=2, max_hops=4)
        self.deps.graph = [FanDiscovery(titles=["Wick boiling in a channel",
                                               "Quantum chromodynamics at finite density"])]
        survey.run_loop(self.project, self.deps)
        rows = self.hop_rows(1)
        self.assertFalse(rows["doi:10.1002/b"]["admit"])
        self.assertNotIn("expand", rows["doi:10.1002/b"])
        self.assertNotIn("doi:10.1002/b", self._expanded())

    def test_a_queued_work_keeps_the_walk_alive_through_a_barren_hop(self):
        # A hop whose one expansion found nothing is not the end while demoted work is still
        # queued: the old rule stopped on an empty frontier alone.
        self._envelope(admit=1, frontier=1, streak=2, max_hops=6)
        self.deps.graph = [FanDiscovery(titles=["Wick boiling one", "Wick boiling two",
                                               "Wick boiling three"])]
        survey.run_loop(self.project, self.deps)
        # Hop 2 found nothing, and hop 3 still ran on the queued work instead of stopping.
        self.assertEqual(len(self._hop_ends()), 3)
        self.assertIn("doi:10.1002/b", self._expanded())
        # The other queued row keeps its mark for a resume: the streak (2) was spent before it
        # got a hop, which is the envelope saying "enough", not the pool saying "dry".
        self.assertTrue(self.hop_rows(1)["doi:10.1002/c"]["expand"])

    def test_the_streak_follows_evidence_and_ignores_the_score(self):
        # `B` is on the question exactly as much as `A` but far less cited, so its total score
        # is lower: on the old score rule that hop looked dry and ended the walk.
        self._envelope(admit=1, frontier=1, streak=1, max_hops=6)
        self.deps.graph = [ChainDiscovery()]
        survey.run_loop(self.project, self.deps)
        self.assertEqual(self.seen_for("10.1002/b")["admit"], True)
        self.assertEqual(len(self._hop_ends()), 3)
        stop = next(e for e in project.read_trace(self.project) if e["event"] == "stop")
        self.assertEqual(stop["reason"], "saturated")

    def test_the_stop_event_reports_how_dry_the_pool_was(self):
        self._envelope(admit=1, frontier=1, streak=1, max_hops=6)
        self.deps.graph = [NullDiscovery()]
        survey.run_loop(self.project, self.deps)
        stop = next(e for e in project.read_trace(self.project) if e["event"] == "stop")
        self.assertEqual(stop["frontier"], 0)
        self.assertIn("best_evidence", stop)
        self.assertEqual(stop["floor"], self.project.floor)

    def test_a_hop_scores_against_the_collection_as_it_stood_at_hop_start(self):
        # Otherwise a candidate's score depends on where in the hop it arrived: the second of
        # two candidates sharing a reference would out-score the first for no reason but order.
        self.deps.graph = [SharedReferenceDiscovery()]
        survey.run_loop(self.project, self.deps)
        rows = self.hop_rows(1).values()
        self.assertTrue(rows)
        for row in rows:
            self.assertEqual(row["parts"]["c"], 0.0)

    def test_a_walled_source_hands_the_hop_to_the_next_one(self):
        # The whole point of the chain: a spent budget on the first source is not the hop's end.
        walled, good = WalledDiscovery(), FakeDiscovery("semanticscholar")
        self.deps.graph, self.deps.by_name = [walled, good], {"semanticscholar": good}
        survey.run_loop(self.project, self.deps)
        row = self.seen_for("10.1002/x")
        self.assertEqual(row["source"], "semanticscholar")
        ends = [e for e in project.read_trace(self.project) if e.get("event") == "hop_end"]
        # `citing`/`related` came back empty from the stand-in, so the wall did cost the row
        # two directions; it is retried rather than written down as a whole expansion.
        self.assertEqual(ends[0]["errored"], 1)

    def test_a_row_where_every_source_walled_keeps_its_place(self):
        self.deps.graph = [WalledDiscovery()]
        survey.run_loop(self.project, self.deps)
        ends = [e for e in project.read_trace(self.project) if e.get("event") == "hop_end"]
        self.assertEqual((ends[0]["errored"], ends[0]["expanded"]), (1, []))
        self.assertFalse([r for r in project.read_seen(self.project)
                          if r.get("identity") == "doi:10.1002/x"])

    def test_every_row_gets_the_per_work_edge_allowance(self):
        # `refs`/`citing`/`related` are edges read from EACH work; sharing one counter across
        # the whole run means the first row with a normal bibliography eats the level, and
        # every later row reads no edges at all while the site cap is still untouched.
        asked = []
        real = self.backend.references

        def references(key, limit=5):
            asked.append(key)
            n = len(asked)
            return [AcademicItem(source="openalex", key=f"W{n}{i}", doi=f"10.9/{n}{i}",
                                 title=f"t{n}{i}", year="2020", cited_by_count=40,
                                 extra={"openalex_type": "article", "referenced_works": []})
                    for i in range(min(limit, 10))]

        self.backend.references = references
        survey.run_loop(self.project, self.deps)
        self.assertGreaterEqual(len(asked), 2, "a later row was left with no edge allowance")
        self.assertEqual(real.__name__, "references")

    def test_streak_stop_is_reported_as_saturation(self):
        self.assertEqual(survey.run_loop(self.project, self.deps)["stop"], "saturated")

    def test_a_rate_limited_hop_does_not_spend_the_streak(self):
        # A 429 burst answers the expansion with an error and no candidates. Read as an empty
        # hop, two of them in a row ended the run as `saturated` (rc 0) one hop in, on a topic
        # nothing had actually looked at yet.
        self.backend.references = raising(Unavailable("[openalex] HTTP 429"))
        result = survey.run_loop(self.project, self.deps)
        hops = [e for e in project.read_trace(self.project) if e["event"] == "hop_end"]
        self.assertGreater(len(hops), 2)  # `low` streaks at two empty hops
        self.assertEqual(result["stop"], "max_hops")
        self.assertTrue(all(e.get("errored") for e in hops))

    def test_a_duplicated_seen_row_is_expanded_once(self):
        # The download pass writes the row back as a NEW seen row, so an identity that already
        # landed has several admitted rows after a resume; handed to a hop one per row, the same
        # work was expanded twice in one hop (and its whole bibliography read twice).
        project.append_seen(self.project, {"identity": "doi:10.1002/seed", "admit": True,
                                           "reason": "seed", "key": "10.1002/seed",
                                           "score": 0.0, "parts": {}, "download": "ok"})
        survey.run_loop(self.project, self.deps)
        first = next(e for e in project.read_trace(self.project) if e["event"] == "hop_end")
        self.assertEqual(first["expanded"], ["doi:10.1002/seed"])

    def test_a_hop_that_only_errored_leaves_its_rows_unexpanded(self):
        # An errored row is written back to the frontier in memory; `expanded` is what a
        # resume reads, so it must not claim the row either — otherwise the interruption a 429
        # burst usually causes is exactly what loses the row.
        self.backend.references = raising(Unavailable("[openalex] HTTP 429"))
        survey.run_loop(self.project, self.deps)
        hops = [e for e in project.read_trace(self.project) if e["event"] == "hop_end"]
        self.assertTrue(hops)
        self.assertEqual([e["expanded"] for e in hops], [[] for _ in hops])
        self.assertEqual([e["abandoned"] for e in hops], [[] for _ in hops])

    def test_a_dead_row_gets_one_retry_and_a_throttled_one_keeps_its_place(self):
        # `HttpError` is itself an `Unavailable`, so which of the two a row is has to be read
        # off the status: a 404 is the row's own fault and earns exactly one more hop, a 429 is
        # the source's mood and the row keeps its place while the envelope has hops left.
        for status, stop_reason in ((404, "saturated"), (429, "max_hops")):
            with self.subTest(status=status):
                self._reset_trace()
                project.append_seen(self.project, {"identity": "doi:10.1002/seed", "admit": True,
                                                   "reason": "seed", "seed": "flag",
                                                   "key": "10.1002/seed", "score": 0.0, "parts": {}})
                asked = []

                def boom(key, limit=5, _asked=asked, _status=status):
                    _asked.append(key)
                    raise HttpError("openalex", _status, "nope")

                self.backend.references = boom
                self.assertEqual(survey.run_loop(self.project, self.deps)["stop"], stop_reason)
                if status == 404:
                    self.assertEqual(len(asked), 2)
                else:
                    self.assertGreater(len(asked), 2)

    def test_a_hand_broken_record_stops_the_run_at_its_line(self):
        # A torn seen.jsonl is what a killed `append` (or a hand edit) leaves behind; the run
        # has to name the file and the line instead of looping on half an answer.
        (self.project.root / "seen.jsonl").write_text('{"identity": "doi:x"}\n{"identity":\n',
                                                      encoding="utf-8")
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(survey.cmd_survey_run(self.cfg, self.args()), 2)
        self.assertIn("seen.jsonl:2", err.getvalue())
        self.assertFalse((self.project.root / "$.lock").exists())

    def test_a_seed_the_graph_cannot_resolve_ends_its_row_not_the_run(self):
        # One unexpandable id (an arXiv key sent to an OpenAlex-only walk, a deleted work) must
        # cost that row, not the remaining frontier; the trace has to say which row it was.
        # A 200 without a JSON body arrives as JSONDecodeError (a ValueError): an interstitial
        # is routine in a long walk. A 200 with no body at all arrives as KeyError.
        real = self.backend.references
        for exc in (NotFound("[openalex] HTTP 404: Not Found"), KeyError("not found: 0702012"),
                    ValueError("Expecting value: line 1 column 1 (char 0)")):
            with self.subTest(exc=type(exc).__name__):
                self._reset_trace()
                project.append_seen(self.project, {"identity": "doi:10.1002/seed", "admit": True,
                                                   "reason": "seed", "seed": "flag",
                                                   "key": "10.1002/seed", "score": 0.0, "parts": {}})

                def references(key, limit=5, exc=exc):
                    if key == "10.1002/seed":
                        raise exc
                    return real(key, limit)

                self.backend.references = references
                self.assertEqual(survey.run_loop(self.project, self.deps)["stop"], "saturated")
                trace = project.read_trace(self.project)
                hops = [e for e in trace if e["event"] == "hop_end"]
                self.assertEqual(len(hops), 2)  # the row got its retry and no more
                self.assertEqual(hops[0]["expanded"], [])  # a failed hop claims nothing
                self.assertEqual(hops[1]["abandoned"], ["doi:10.1002/seed"])  # written off
                errors = [e for e in trace if e["event"] == "error"]
                self.assertEqual(errors[0]["identity"], "doi:10.1002/seed")

    def test_every_judged_candidate_gets_a_trace_event(self):
        survey.run_loop(self.project, self.deps)
        trace = project.read_trace(self.project)
        candidates = [e for e in trace if e["event"] == "candidate"]
        self.assertTrue(candidates)
        self.assertTrue(all(e.get("reason") for e in candidates))
        self.assertEqual(trace[-1]["event"], "stop")

    def test_a_work_admitted_in_a_hop_is_expanded_by_the_next(self):
        survey.run_loop(self.project, self.deps)
        self.assertEqual(self.backend.references_calls, 2)

    def test_the_site_budget_is_per_source_so_one_spent_site_does_not_end_the_run(self):
        # Every graph source is its own site with its own allowance. A source that answers one
        # axis and is spent must not stop a walk whose other source still has room.
        self._small_graph_budget()
        self._graph(NeighbourOnly(), FakeDiscovery("semanticscholar"))
        survey.run_loop(self.project, self.deps)
        hops = self._hop_ends()
        self.assertGreaterEqual(len(hops), 2)
        # Three axes, cap 2: the third is skipped rather than overdrawing the site.
        self.assertEqual(hops[0]["remaining"]["semanticscholar"], 0)
        self.assertEqual(hops[0]["remaining"]["neighbour"], 1)

    def test_the_run_stops_on_budget_only_when_every_source_is_spent(self):
        self._small_graph_budget()
        self._graph(NeighbourOnly(), FakeDiscovery("semanticscholar"))
        survey.run_loop(self.project, self.deps)
        stop = next(e for e in project.read_trace(self.project) if e["event"] == "stop")
        last = self._hop_ends()[-1]
        self.assertEqual(stop["reason"], "budget")
        # Every graph site is spent; the unrelated arxiv/publisher allowances are still whole.
        self.assertLessEqual(last["remaining"]["semanticscholar"], 0)
        self.assertLessEqual(last["remaining"]["neighbour"], 0)
        self.assertGreater(last["remaining"]["arxiv"], 0)

    def test_a_cached_answer_refunds_its_charge_and_never_more(self):
        # A cache hit costs the site no request, so it must hand its charge back; capping the
        # refund at `charged` keeps the counter from drifting above the cap on a hot cache.
        from litcli import cache as cache_mod
        stats = {"hits": 99, "misses": 0, "by": {"openalex": {"hits": 99, "misses": 0}}}
        with mock.patch.object(cache_mod, "stats", return_value=stats):
            survey.run_loop(self.project, self.deps)
        hop_end = [e for e in project.read_trace(self.project) if e["event"] == "hop_end"]
        self.assertTrue(hop_end)
        first = hop_end[0]
        self.assertEqual(first["refund"], first["charged"])
        # the low effort allowance, whole again: 3 charged, all refunded
        self.assertEqual(first["remaining"]["openalex"], effort.resolve("low")["graph_cap"])

    def test_the_same_hop_without_a_hit_keeps_the_charge(self):
        # The other half of the bracket: with no hits the counter must fall, or the test above
        # would pass just as well on code that never charges at all.
        survey.run_loop(self.project, self.deps)
        first = next(e for e in project.read_trace(self.project) if e["event"] == "hop_end")
        self.assertEqual(first["refund"], 0)
        self.assertEqual(first["remaining"]["openalex"],
                         effort.resolve("low")["graph_cap"] - first["charged"])

    def test_a_cache_hit_refunds_every_charged_row_of_the_hop(self):
        # The refund used to be settled from the *last* row's charges only: a warm cache over a
        # multi-row hop refunded one row and drained the site budget on answers that cost no
        # request at all, ending the run on `budget`.
        project.append_seen(self.project, {"identity": "doi:10.1002/seed2", "admit": True,
                                           "reason": "seed", "key": "10.1002/seed2",
                                           "score": 0.0, "parts": {}, "download": "ok"})
        from litcli import cache as cache_mod
        stats = {"hits": 999, "misses": 0, "by": {"openalex": {"hits": 999, "misses": 0}}}
        with mock.patch.object(cache_mod, "stats", return_value=stats):
            survey.run_loop(self.project, self.deps)
        first = self._hop_ends()[0]
        self.assertEqual(first["charged"], 6)  # two rows, three axes each
        self.assertEqual(first["refund"], 6)
        self.assertEqual(first["remaining"]["openalex"], effort.resolve("low")["graph_cap"])

    def test_a_row_past_a_mid_batch_budget_stays_unexpanded(self):
        # The budget stop is only read between hops, so the tail of the batch that spent the
        # last unit used to be written down as expanded with nothing asked: a resume skipped it.
        self._small_graph_budget(cap=2)  # the first row's three axes spend both units
        project.append_seen(self.project, {"identity": "doi:10.1002/seed2", "admit": True,
                                           "reason": "seed", "key": "10.1002/seed2",
                                           "score": 0.0, "parts": {}, "download": "ok"})
        survey.run_loop(self.project, self.deps)
        self.assertEqual(self._hop_ends()[0]["expanded"], ["doi:10.1002/seed"])

    def test_a_row_no_source_can_address_is_not_retried_forever(self):
        # A Crossref reference without a DOI keeps its text as the key; no source takes that
        # spelling, so the row can never be expanded and must not be put back every hop.
        project.append_seen(self.project, {"identity": "title:A book, 1999", "admit": True,
                                           "reason": "seed", "key": "A book, 1999",
                                           "score": 0.0, "parts": {}, "download": "ok"})
        survey.run_loop(self.project, self.deps)
        first = self._hop_ends()[0]
        self.assertIn("title:A book, 1999", first["expanded"])

    def test_a_bot_wall_is_retried_like_a_throttle(self):
        # A challenge page is the failure most likely to clear on its own; it used to be
        # treated as "not this row" and written off after one retry.
        from litcli.errors import BotWall

        self.backend.references = raising(BotWall("[openalex] challenge page"))
        survey.run_loop(self.project, self.deps)
        self.assertEqual([e["abandoned"] for e in self._hop_ends()], [[] for _ in self._hop_ends()])

    def test_the_row_is_charged_what_the_expansion_actually_spent(self):
        # One `references` call is a handful of batch requests, not one: charging per axis
        # alone would let a 40-request level walk a hundred works.
        from litcli import cache as cache_mod
        spent = {"misses": 0}
        real = self.backend.references

        def references(key, limit=5):
            spent["misses"] += 12
            return real(key, limit)

        self.backend.references = references
        with mock.patch.object(
                cache_mod, "stats",
                lambda: {"hits": 0, "misses": spent["misses"],
                         "by": {"openalex": {"hits": 0, "misses": spent["misses"]}}}):
            survey.run_loop(self.project, self.deps)
        first = next(e for e in project.read_trace(self.project) if e["event"] == "hop_end")
        self.assertGreaterEqual(first["charged"], 12)
        self.assertEqual(first["remaining"]["openalex"],
                         effort.resolve("low")["graph_cap"] - first["charged"])
