import io
import json
import logging
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from dispatcher.cli import _apply_overrides, build_parser, main
from dispatcher.config import BASE_DIR, Settings
from dispatcher.planner import PlanError

GROUPS_SAMPLE = BASE_DIR / "input" / "groups.sample.csv"
SESSIONS_SAMPLE = BASE_DIR / "input" / "sessions.sample.json"


class OverrideTests(unittest.TestCase):
    def test_cli_values_override_settings(self):
        args = build_parser().parse_args([
            "--limit", "250", "--reserved", "10", "--strategy", "round_robin",
            "--allow-overflow", "--out", "out2", "--plan", "out2/plan.json",
        ])
        settings = _apply_overrides(Settings(), args)
        self.assertEqual(settings.max_groups_per_session, 250)
        self.assertEqual(settings.reserved_slots, 10)
        self.assertEqual(settings.strategy, "round_robin")
        self.assertTrue(settings.allow_overflow)
        self.assertEqual(settings.output_dir, (Path("out2")).resolve())
        self.assertEqual(settings.plan_file, (Path("out2/plan.json")).resolve())

    def test_invalid_values_are_rejected(self):
        for flags in (["--limit", "0"], ["--reserved", "-1"],
                      ["--limit", "10", "--reserved", "10"]):
            with self.subTest(flags=flags):
                args = build_parser().parse_args(flags)
                with self.assertRaises(PlanError):
                    _apply_overrides(Settings(), args)


class CliTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.settings = Settings(
            groups_file=GROUPS_SAMPLE,
            sessions_file=SESSIONS_SAMPLE,
            plan_file=self.root / "dispatch_plan.json",
            output_dir=self.root,
            log_file=self.root / "dispatcher.log",
        )

    def tearDown(self):
        logger = logging.getLogger("bale_dispatcher")
        for handler in list(logger.handlers):
            handler.close()
            logger.removeHandler(handler)
        self.temp.cleanup()

    def _run(self, argv):
        out, err = io.StringIO(), io.StringIO()
        with patch.object(Settings, "from_environment", return_value=self.settings), \
                redirect_stdout(out), redirect_stderr(err):
            code = main(argv)
        return code, out.getvalue(), err.getvalue()

    def _base(self, *extra):
        return ["--groups", str(GROUPS_SAMPLE), "--sessions", str(SESSIONS_SAMPLE),
                "--out", str(self.root), *extra]

    def test_validate_only_prints_counts(self):
        code, out, _ = self._run(self._base("--validate"))
        self.assertEqual(code, 0)
        self.assertIn("Groups: 10 usable", out)
        self.assertIn("Sessions: 4 usable, 3 enabled", out)

    def test_plan_is_generated_and_exports_are_written(self):
        code, out, err = self._run(self._base("--limit", "4"))
        self.assertEqual(code, 0, err)
        self.assertIn("status=ok", out)
        self.assertTrue((self.root / "dispatch_plan.json").is_file())
        self.assertTrue((self.root / "assignments.csv").is_file())
        self.assertEqual(len(list((self.root / "queues").glob("*.jsonl"))), 3)

    def test_json_summary_is_emitted(self):
        code, out, err = self._run(self._base("--limit", "4", "--json"))
        self.assertEqual(code, 0, err)
        payload = json.loads(out[out.index("{"):])
        self.assertEqual(payload["assigned"], 10)
        self.assertEqual(payload["status"], "ok")

    def test_insufficient_capacity_exits_two(self):
        code, out, err = self._run(self._base("--limit", "1"))
        self.assertEqual(code, 2)
        self.assertIn("status=insufficient_capacity", out)
        self.assertIn("no free session slot", err)

    def test_overflow_flag_assigns_everything(self):
        code, out, err = self._run(self._base("--limit", "1", "--allow-overflow"))
        self.assertEqual(code, 0, err)
        self.assertIn("status=ok", out)
        self.assertIn("overflow", out.lower())

    def test_check_detects_current_and_stale_plan(self):
        self._run(self._base("--limit", "4"))
        code, out, _ = self._run(self._base("--limit", "4", "--check"))
        self.assertEqual(code, 0)
        self.assertIn("Plan is current", out)
        code, _, err = self._run(self._base("--limit", "5", "--check"))
        self.assertEqual(code, 2)
        self.assertIn("stale", err)

    def test_bad_arguments_and_missing_files(self):
        code, _, err = self._run(self._base("--limit", "0"))
        self.assertEqual(code, 1)
        self.assertIn("--limit", err)
        code, _, err = self._run(["--groups", str(self.root / "nope.csv"),
                                  "--sessions", str(SESSIONS_SAMPLE)])
        self.assertEqual(code, 1)
        self.assertIn("Groups file", err)

    def test_plan_must_not_overwrite_an_input(self):
        code, _, err = self._run(self._base("--plan", str(GROUPS_SAMPLE)))
        self.assertEqual(code, 1)
        self.assertIn("must not overwrite", err)


if __name__ == "__main__":
    unittest.main()
