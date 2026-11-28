"""``litcli survey run`` itself: the lock, the floor migration and the exit codes.

"""
import contextlib
import io
import os
import sys
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from litcli import project, survey_events
from litcli.commands import survey
from litcli.errors import BadInput, BotWall
from tests.survey_fakes import SurveyRunBase, raising


class CmdRunTest(SurveyRunBase):
    def test_an_old_threshold_project_says_the_rule_changed(self):
        # 2.5 in score units read as an evidence floor would admit everything; the walk must
        # not just quietly replace it.
        self.make_legacy()
        err = io.StringIO()
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(survey.cmd_survey_run(self.cfg, self.args()), 0)
        self.assertIn("threshold", err.getvalue())
        self.assertIn("evidence floor", err.getvalue())
        self.assertIn("floor = ", (self.project.root / "project.toml").read_text(encoding="utf-8"))

    def test_second_run_while_locked_exits_2(self):
        (self.project.root / "$.lock").write_text("1")
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(survey.cmd_survey_run(self.cfg, self.args()), 2)

    def test_the_run_disconnects_the_browser_it_used(self):
        # The session is built per run; an engine left attached keeps a Playwright driver busy
        # in the process and the next run's fresh one cannot start.
        closed = []
        self.deps.close = lambda: closed.append(True)
        with contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()):
            survey.cmd_survey_run(self.cfg, self.args())
        self.assertEqual(closed, [True])

    def test_a_run_that_only_got_metadata_exits_1(self):
        # Every admitted candidate gets a JSON sidecar in corpus/ before its download is even
        # tried, so "corpus/ is not empty" is true after any admission: the exit code has to
        # answer for landed copies, which is what "no copy at all" means.
        self.deps.resolve = raising(BotWall("gate"))
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(survey.cmd_survey_run(self.cfg, self.args()), 1)
        self.assertTrue(list((self.project.root / "corpus").glob("*.json")))

    def test_the_migration_is_said_once(self):
        self.make_legacy()
        first = io.StringIO()
        with contextlib.redirect_stderr(first), contextlib.redirect_stdout(io.StringIO()):
            survey.cmd_survey_run(self.cfg, self.args())
        self.assertIn("threshold", first.getvalue())
        err = io.StringIO()
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
            survey.cmd_survey_run(self.cfg, self.args())
        self.assertNotIn("threshold", err.getvalue())

    def test_a_run_that_does_not_get_the_lock_leaves_the_file_alone(self):
        # The migration used to run before the lock was asked for, so a run that then refused
        # (exit 2) had already warned and rewritten the file under the process that owns it.
        self.make_legacy()
        (self.project.root / "$.lock").write_text("1", encoding="utf-8")
        err = io.StringIO()
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(survey.cmd_survey_run(self.cfg, self.args()), 2)
        text = (self.project.root / "project.toml").read_text(encoding="utf-8")
        self.assertIn("threshold = 2.5", text)
        self.assertNotIn("threshold", err.getvalue())
        self.assertIn("already being walked", err.getvalue())

    def test_the_trace_renders_as_markdown(self):
        survey.run_loop(self.project, self.deps)
        rendered = survey_events.render_md(project.read_trace(self.project))
        self.assertIn("| score |", rendered)

    def test_a_run_that_landed_a_copy_exits_0(self):
        with contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(survey.cmd_survey_run(self.cfg, self.args()), 0)

    def test_a_config_without_a_graph_still_gives_its_own_reason(self):
        # `deps` is bound inside the try; the finally closed it unconditionally, so this path
        # turned the clear "[error] no graph" into an UnboundLocalError.
        err = io.StringIO()
        with mock.patch.object(survey.cmd, "deps_from_config",
                               side_effect=BadInput("no graph source is configured")), \
                contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
            code = survey.cmd_survey_run(self.cfg, self.args())
        self.assertEqual(code, 2)
        self.assertIn("no graph source", err.getvalue())
        self.assertNotIn("UnboundLocal", err.getvalue())
