"""Ending a run: the signals, the stop sentinel, the lock and the checkpoint a resume reads.

A strike ends the hop and leaves the state resumable; the second one unwinds the stuck call.
"""
import contextlib
import io
import os
import signal
import sys
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from litcli import project
from litcli.commands import survey
from litcli.models import AcademicItem
from tests.survey_fakes import NullDiscovery, RankedDiscovery, SurveyRunBase


class StopTest(SurveyRunBase):
    def test_a_double_ctrl_c_settles_the_status_before_the_process_leaves(self):
        # The raised strike skips the loop; the command has to settle the status on the way
        # out, or the project keeps reading as one still being walked with the lock already
        # gone — the exact state a reader would take for alive.
        def resolve(doi):
            signal.raise_signal(signal.SIGINT)
            signal.raise_signal(signal.SIGINT)
            return {"has_fulltext": False}

        self.deps.resolve = resolve
        with self.assertRaises(SystemExit) as caught, \
                contextlib.redirect_stderr(io.StringIO()), \
                contextlib.redirect_stdout(io.StringIO()):
            survey.cmd_survey_run(self.cfg, self.args())
        self.assertEqual(caught.exception.code, 130)
        self.assertEqual(project.load(self.project.root).status, "stopped")
        self.assertFalse((self.project.root / "$.lock").exists())

    def test_a_second_strike_mid_expansion_returns_the_row_to_the_frontier(self):
        # A raise inside the expansion is the row not being read, not the row failing: it goes
        # back on the frontier so the resume expands it rather than skipping it as done.
        def struck(*_args, **_kw):
            raise SystemExit(128 + signal.SIGTERM)

        with mock.patch.object(survey.expansion, "expand", struck), \
                self.assertRaises(SystemExit):
            survey.run_loop(self.project, self.deps)
        self.assertEqual(project.read_trace(self.project)[-1]["reason"], "interrupted")
        survey.run_loop(self.project, self.deps)
        expanded = [work for e in project.read_trace(self.project)
                    if e["event"] == "hop_end" for work in e["expanded"]]
        self.assertIn("doi:10.1002/seed", expanded)

    def test_rows_after_a_struck_copy_are_admitted_without_another_wait(self):
        # The strike raised out of one copy; the hop's remaining admitted rows are not tried,
        # or each would sit in another browser wait before the process could leave. They are
        # recorded with no status, which is what the pre-expansion pass lands on a resume.
        self.backend = RankedDiscovery()
        self.deps.backend = self.backend
        calls = []

        def download(item, *_args):
            calls.append(item.key)
            if len(calls) == 2:
                raise SystemExit(128 + signal.SIGTERM)
            return "ok"

        with mock.patch.object(survey.loop, "_download_kept", download), \
                self.assertRaises(SystemExit):
            survey.run_loop(self.project, self.deps)
        self.assertEqual(len(calls), 2, "a row was tried after the strike")
        rows = [r for r in project.read_seen(self.project)
                if r.get("admit") and r.get("reason") != "seed"]
        self.assertEqual(sorted(r.get("download", "-") for r in rows),
                         ["", "error:interrupted"])

    def test_a_second_sigterm_can_still_raise(self):
        # Restoring SIG_DFL after the first strike would make the second one kill the process
        # exactly as the first would have, so the stack could never be unwound.
        seen = []

        def resolve(doi):
            signal.raise_signal(signal.SIGTERM)
            seen.append(signal.getsignal(signal.SIGTERM))
            return {"has_fulltext": False}

        self.deps.resolve = resolve
        with (contextlib.redirect_stderr(io.StringIO()),
              contextlib.redirect_stdout(io.StringIO()),
              self.assertRaises(SystemExit) as caught):
            survey.cmd_survey_run(self.cfg, self.args())
        self.assertEqual(caught.exception.code, 128 + signal.SIGTERM)
        self.assertTrue(seen)
        self.assertNotEqual(seen[0], signal.SIG_DFL)
        self.assertFalse((self.project.root / "$.lock").exists())
        # A raised strike skips the code after the walk, so the status has to be settled on
        # the way out: left as it was, the project reads as still being walked.
        self.assertEqual(project.load(self.project.root).status, "stopped")

    def test_a_sigterm_ends_the_hop_and_leaves_no_lock(self):
        # A job sent SIGTERM has no terminal to press Ctrl-C at: unhandled, its default action
        # kills the process without running the `finally`, and the lock is left behind — the
        # next run then refuses with exit 2 until someone removes it by hand.
        strikes = []

        def resolve(doi):
            if not strikes:
                strikes.append(True)
                signal.raise_signal(signal.SIGTERM)
            return {"has_fulltext": False}

        self.deps.resolve = resolve
        with contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()):
            code = survey.cmd_survey_run(self.cfg, self.args())
        self.assertEqual(code, 1)
        self.assertEqual(project.read_trace(self.project)[-1]["reason"], "interrupted")
        self.assertFalse((self.project.root / "$.lock").exists())

    def test_a_second_strike_records_the_stuck_copy_and_ends_the_run(self):
        # A wait the browser is sitting in cannot always be unwound before the second strike
        # raises. The copy in flight must not be left unrecorded (a resume would pay for it
        # again), and the run still has to end as `interrupted` with a stop in the trace.
        def stuck(*_args, **_kw):
            raise SystemExit(128 + signal.SIGTERM)

        with mock.patch.object(survey.loop, "_download_kept", stuck), \
                self.assertRaises(SystemExit):
            survey.run_loop(self.project, self.deps)
        self.assertEqual(self.seen_for("10.1002/seed")["download"], "error:interrupted")
        self.assertEqual(project.read_trace(self.project)[-1]["reason"], "interrupted")

    def test_an_interrupted_hop_is_checkpointed_so_resume_does_not_redo_it(self):
        # Ctrl-C ends the hop at the next boundary, and the rows that hop already took are in
        # the checkpoint: the resumed run must neither re-expand nor re-download them.
        # The signal is sent with `signal.raise_signal`, not `os.kill(getpid(), ...)`: on
        # Windows the latter reaches `TerminateProcess` for SIGINT/SIGTERM and ends the
        # interpreter on the spot, so the handler under test never runs.
        asked = []
        real = self.backend.references

        def interrupt_once(key, limit=5):
            asked.append(key)
            out = real(key, limit)
            if len(asked) == 1:
                signal.raise_signal(signal.SIGINT)
            return out

        self.backend.references = interrupt_once
        self.assertEqual(survey.run_loop(self.project, self.deps)["stop"], "interrupted")
        hop_end = [e for e in project.read_trace(self.project) if e["event"] == "hop_end"]
        self.assertEqual(hop_end[0]["expanded"], ["doi:10.1002/seed"])

        survey.run_loop(self.project, self.deps)
        self.assertNotIn("10.1002/seed", asked[1:], "the interrupted expansion was re-expanded")
        copies = [r for r in project.read_seen(self.project)
                  if r.get("doi") == "10.1002/x" and r.get("download") == "ok"]
        self.assertEqual(len(copies), 1, "the interrupted hop's download was paid for twice")

    def test_a_partly_read_row_after_a_strike_is_expanded_again(self):
        # The `break` leaves the batch loop before the half-read row's pairs are judged, so
        # nothing of that row is recorded and the resume expands it again.
        def half_then_struck(*_args, **_kw):
            yield AcademicItem(source="openalex", key="W1", doi="10.1002/x",
                               title="Wick boiling in a channel", year="2020",
                               extra={"openalex_type": "article",
                                      "referenced_works": []}), "references"
            raise SystemExit(128 + signal.SIGTERM)

        with mock.patch.object(survey.expansion, "expand", half_then_struck), \
                self.assertRaises(SystemExit):
            survey.run_loop(self.project, self.deps)
        rows = [r for r in project.read_seen(self.project) if r.get("identity") == "doi:10.1002/x"]
        self.assertEqual(rows, [], "the half-read row's pairs were recorded")
        self.assertEqual(project.read_trace(self.project)[-1]["reason"], "interrupted")

    def test_a_resume_rebuilds_a_demoted_row_marked_expandable(self):
        self._seed_trace_without_the_expansion(
            {"identity": "doi:10.1002/q", "admit": False, "expand": True, "hop": 1,
             "key": "Q", "doi": "10.1002/q", "title": "Wick boiling in a gap",
             "reason": "rank 2 of 2 for cap 1", "score": 0.0, "evidence": 1.0})
        self.deps.graph = [NullDiscovery()]
        survey.run_loop(self.project, self.deps)
        self.assertEqual(self.deps.graph[0].references_calls, 1)

    def test_a_second_sigint_still_reaches_the_callers_handler_and_then_unwinds(self):
        # The first Ctrl-C must end the hop cleanly; the second must be able to abort a hung
        # call, so one strike is not allowed to swallow every later one — and a handler the
        # caller installed still gets its signal instead of being dropped.
        seen, hits = [], []

        def sentinel(*_args):
            hits.append(1)

        before = signal.getsignal(signal.SIGINT)
        signal.signal(signal.SIGINT, sentinel)
        self.addCleanup(signal.signal, signal.SIGINT, before)

        def resolve(doi):
            signal.raise_signal(signal.SIGINT)
            seen.append(signal.getsignal(signal.SIGINT) is not sentinel)
            return {"has_fulltext": False}

        self.deps.resolve = resolve
        with self.assertRaises(SystemExit) as caught:
            survey.run_loop(self.project, self.deps)
        self.assertEqual(caught.exception.code, 130)
        self.assertEqual(seen, [True])  # one strike ends the hop, the second unwinds
        self.assertEqual(hits, [1])  # the caller's handler still ran before the unwind

    def test_a_strike_inside_the_seed_bookkeeping_still_ends_the_run(self):
        # The stuck wait is not the only place a second strike can land: the row is written
        # (sidecar, checkpoint, event) right after it, on a disk that may be slow. Caught by
        # nothing, that strike unwound mid-hop with no stop in the trace and no mark on the
        # row, and a resume paid for the copy again.
        with mock.patch.object(survey.loop, "_write_meta", side_effect=SystemExit(130)), \
                self.assertRaises(SystemExit):
            survey.run_loop(self.project, self.deps)
        # The checkpoint line goes first: the row keeps what really happened (the bytes landed;
        # it is the sidecar that never got written) and the trace still says why the walk ended.
        self.assertEqual(self.seen_for("10.1002/seed")["download"], "ok")
        self.assertEqual(project.read_trace(self.project)[-1]["reason"], "interrupted")

    def test_a_strike_inside_a_candidates_record_still_ends_the_run(self):
        real = project.append_seen

        def append(survey_project, row):
            if not str(row.get("reason") or "").startswith("seed"):
                raise SystemExit(130)
            real(survey_project, row)

        with mock.patch.object(project, "append_seen", append), self.assertRaises(SystemExit):
            survey.run_loop(self.project, self.deps)
        self.assertEqual(project.read_trace(self.project)[-1]["reason"], "interrupted")

    def test_a_resume_does_not_rebuild_an_old_demoted_row_without_the_mark(self):
        # Traces written before the mark carry demoted rows too; they must not be expanded on
        # a resume, or the same row would be read again every run.
        self._seed_trace_without_the_expansion(
            {"identity": "doi:10.1002/q", "admit": False, "hop": 1, "key": "Q",
             "doi": "10.1002/Q", "title": "Wick boiling in a gap",
             "reason": "rank 2 of 2 for cap 1", "score": 0.0, "evidence": 1.0})
        self.deps.graph = [NullDiscovery()]
        survey.run_loop(self.project, self.deps)
        self.assertEqual(self.deps.graph[0].references_calls, 0)

    def test_a_real_second_ctrl_c_ends_the_run_like_a_sigterm(self):
        # After the first strike the installed handler used to be SIGINT's own default, so the
        # second Ctrl-C raised KeyboardInterrupt — a type none of the checkpoint saves catch —
        # and the project kept reading as running while the copy went unrecorded.
        calls = []

        def stuck(*_args, **_kw):
            calls.append(1)
            if len(calls) == 1:
                signal.raise_signal(signal.SIGINT)  # first: ends the hop
                signal.raise_signal(signal.SIGINT)  # second: must unwind
            return "ok"

        with mock.patch.object(survey.loop, "_download_kept", stuck), \
                self.assertRaises(SystemExit) as caught:
            survey.run_loop(self.project, self.deps)
        self.assertEqual(caught.exception.code, 130)
        self.assertEqual(self.seen_for("10.1002/seed")["download"], "error:interrupted")
        self.assertEqual(project.read_trace(self.project)[-1]["reason"], "interrupted")

    def test_a_row_judged_before_a_struck_expansion_keeps_its_copy_for_the_resume(self):
        # The strike lands in the SECOND row of the hop, after the first handed a pair back.
        # The pair is already judged, so it is still recorded — but its copy waits, or the
        # exiting process would sit in another browser wait. The empty status is what the
        # pre-expansion pass lands on a resume.
        def expand_then_struck(item, *_args, **_kw):
            name = "c1" if item.key == "W1" else "c2"
            yield AcademicItem(source="openalex", key=name, doi=f"10.1002/{name}",
                               title="Wick boiling in a channel", year="2020",
                               extra={"openalex_type": "article",
                                      "referenced_works": []}), "references"
            if item.key == "WY":
                raise SystemExit(128 + signal.SIGTERM)

        calls = []

        def download(item, *_args):
            calls.append(item.key)
            return "ok"

        self.seed_trace_with_one_expanded_hop()
        # A second row, admitted and unlanded: the pre-expansion pass gives it the only copy
        # this run makes, so the assertion below also shows the struck row was never copied.
        project.append_seen(self.project, {"identity": "doi:10.1002/y", "admit": True,
                                           "reason": "score 2.00 >= 1.00", "hop": 1,
                                           "key": "WY", "doi": "10.1002/y", "score": 2.0,
                                           "parts": {}})
        with mock.patch.object(survey.expansion, "expand", expand_then_struck), \
                mock.patch.object(survey.loop, "_download_kept", download), \
                self.assertRaises(SystemExit):
            survey.run_loop(self.project, self.deps)
        self.assertEqual(calls, ["WY"], "a row was copied after the strike")
        # W1 is the row read before the strike: judged and recorded, copy left to the resume.
        self.assertEqual(self.seen_for("10.1002/c1").get("download"), "")
        self.assertEqual([r for r in project.read_seen(self.project)
                          if r.get("identity") == "doi:10.1002/c2"], [])
        survey.run_loop(self.project, self.deps)
        expanded = [work for e in project.read_trace(self.project)
                    if e["event"] == "hop_end" for work in e["expanded"]]
        self.assertIn("doi:10.1002/y", expanded)

    def test_a_trace_from_before_the_fix_still_resumes(self):
        # The broken accounting wrote 429-killed rows into `expanded`, so those projects stop on
        # `saturated` at hop 0 with zero requests. The `error` event of the same hop is the
        # signal that the write was a lie, and it is already in the old traces.
        project.append_trace(self.project, {"event": "start", "hop": 0})
        project.append_trace(self.project, {"event": "error", "hop": 1,
                                            "identity": "doi:10.1002/seed", "reason": "429"})
        project.append_trace(self.project, {"event": "hop_end", "hop": 1, "new": 0,
                                            "expanded": ["doi:10.1002/seed"], "errored": 1})
        survey.run_loop(self.project, self.deps)
        self.assertGreater(self.backend.references_calls, 0)

    def test_an_interrupted_md_run_still_renders_the_trace(self):
        # The render sits after the loop returns; a raised strike skipped it, so `--format md`
        # printed nothing at all on the run it matters most for.
        real = self.backend.references

        def references(key, limit=5):
            if key == "W1":  # the second hop: strike twice inside its expansion
                signal.raise_signal(signal.SIGINT)
                signal.raise_signal(signal.SIGINT)
            return real(key, limit)

        self.backend.references = references
        out = io.StringIO()
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()), \
                contextlib.redirect_stdout(out):
            survey.cmd_survey_run(self.cfg, self.args("--format", "md"))
        self.assertIn("| score |", out.getvalue())

    def test_resume_does_not_expand_a_hop_twice(self):
        self.seed_trace_with_one_expanded_hop()
        survey.run_loop(self.project, self.deps)
        self.assertEqual(self.backend.references_calls, 1)

    def test_a_stop_sentinel_ends_the_loop_before_a_hop(self):
        (self.project.root / "$.stop").write_text("1")
        self.assertEqual(survey.run_loop(self.project, self.deps)["stop"], "stopped")
        self.assertEqual(self.backend.references_calls, 0)
        self.assertFalse((self.project.root / "$.stop").exists())
