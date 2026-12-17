import io
import json
import logging
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from join_manager.cli import build_parser, main
from join_manager.config import Settings
from join_manager.models import JoinResult


def plan_payload() -> dict:
    return {
        "schema_version": 1,
        "plan_id": "plan-1",
        "status": "ok",
        "totals": {"groups": 3, "assigned": 3, "unassigned": 0, "sessions": 2},
        "sessions": [
            {"name": "s1", "enabled": True, "groups": [
                {"group_id": 1, "title": "One", "key": "id:1"},
                {"group_id": 2, "title": "Two", "key": "id:2"},
            ]},
            {"name": "s2", "enabled": True, "groups": [
                {"group_id": 3, "title": "Three", "key": "id:3"},
            ]},
        ],
    }


class FakeBaleClient:
    def __init__(self, token):
        self.token = token

    async def connect(self):
        pass

    async def close(self):
        pass


class CliTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.plan_file = self.root / "dispatch_plan.json"
        self.plan_file.write_text(json.dumps(plan_payload()), encoding="utf-8")
        self.manifest_file = self.root / "sessions.json"
        self.manifest_file.write_text(json.dumps({"sessions": [
            {"name": "s1", "enabled": True},
            {"name": "s2", "enabled": True},
        ]}), encoding="utf-8")
        self.tokens = self.root / "sessions"
        self.tokens.mkdir()
        (self.tokens / "s1.token").write_text("token-1", encoding="utf-8")
        (self.tokens / "s2.token").write_text("token-2", encoding="utf-8")
        self.settings = Settings(
            plan_file=self.plan_file,
            sessions_file=self.manifest_file,
            tokens_dir=self.tokens,
            checkpoint_file=self.root / "out" / "cp.json",
            progress_file=self.root / "out" / "progress.json",
            results_file=self.root / "out" / "results.jsonl",
            failed_csv=self.root / "out" / "failed.csv",
            output_dir=self.root / "out",
            log_file=self.root / "logs" / "join.log",
            request_delay=0,
            max_retries=0,
            retry_backoff=0,
            rpc_timeout=5,
        )

    def tearDown(self):
        logger = logging.getLogger("bale_join_manager")
        for handler in list(logger.handlers):
            handler.close()
            logger.removeHandler(handler)
        self.temp.cleanup()

    def _base(self):
        return [
            "--plan", str(self.plan_file),
            "--sessions", str(self.manifest_file),
            "--tokens-dir", str(self.tokens),
            "--checkpoint", str(self.settings.checkpoint_file),
            "--progress", str(self.settings.progress_file),
            "--results", str(self.settings.results_file),
            "--failed-csv", str(self.settings.failed_csv),
        ]

    def _run(self, argv):
        out, err = io.StringIO(), io.StringIO()
        with patch.object(Settings, "from_environment", return_value=self.settings), \
                redirect_stdout(out), redirect_stderr(err):
            code = main(argv)
        return code, out.getvalue(), err.getvalue()

    def _fake_join(self, results):
        async def fake(client, task, *, timeout=0, dry_run=False):
            value = results(task) if callable(results) else results
            if isinstance(value, JoinResult):
                return value
            return JoinResult(value, group_id=task.group_id, title=task.title)
        return fake

    def test_validate_lists_accounts_without_joining(self):
        code, out, _ = self._run([*self._base(), "--validate"])
        self.assertEqual(code, 0)
        self.assertIn("Accounts: 2 usable", out)

    def test_validate_reports_missing_tokens(self):
        (self.tokens / "s2.token").unlink()
        code, out, _ = self._run([*self._base(), "--validate"])
        self.assertEqual(code, 0)
        self.assertIn("missing_token", out)

    def test_end_to_end_joins_and_writes_progress(self):
        with patch.dict(sys.modules, {"bale": SimpleNamespace(BaleClient=FakeBaleClient)}), \
                patch("join_manager.manager.join_group", side_effect=self._fake_join("JOINED")):
            code, out, err = self._run(self._base())
        self.assertEqual(code, 0, err)
        self.assertIn("joined=3", out)
        checkpoint = json.loads(self.settings.checkpoint_file.read_text(encoding="utf-8"))
        self.assertEqual({item["status"] for item in checkpoint["groups"]}, {"success"})
        progress = json.loads(self.settings.progress_file.read_text(encoding="utf-8"))
        self.assertTrue(progress["finished"])
        self.assertEqual(progress["totals"]["joined"], 3)
        self.assertEqual(len(self.settings.results_file.read_text(encoding="utf-8").strip().splitlines()), 3)
        self.assertTrue(self.settings.failed_csv.is_file())

    def test_dry_run_is_forwarded(self):
        seen = []

        async def fake(client, task, *, timeout=0, dry_run=False):
            seen.append(dry_run)
            return JoinResult("DRY_RUN", group_id=task.group_id)

        with patch.dict(sys.modules, {"bale": SimpleNamespace(BaleClient=FakeBaleClient)}), \
                patch("join_manager.manager.join_group", side_effect=fake):
            code, out, err = self._run([*self._base(), "--dry-run"])
        self.assertEqual(code, 0, err)
        self.assertTrue(all(seen))
        self.assertIn("dry_run=3", out)

    def test_watch_retries_failed_groups_in_the_next_cycle(self):
        calls = {"count": 0}

        async def fake(client, task, *, timeout=0, dry_run=False):
            calls["count"] += 1
            if calls["count"] <= 3:
                return JoinResult("RATE_LIMITED", retryable=True, retry_after=0)
            return JoinResult("JOINED", group_id=task.group_id)

        with patch.dict(sys.modules, {"bale": SimpleNamespace(BaleClient=FakeBaleClient)}), \
                patch("join_manager.manager.join_group", side_effect=fake):
            code, out, err = self._run([
                *self._base(), "--watch", "--cycles", "2", "--cycle-delay", "0",
            ])
        self.assertEqual(code, 0, err)
        self.assertIn("pending=0", out)
        self.assertEqual(calls["count"], 6)

    def test_status_prints_checkpoint_counts(self):
        with patch.dict(sys.modules, {"bale": SimpleNamespace(BaleClient=FakeBaleClient)}), \
                patch("join_manager.manager.join_group", side_effect=self._fake_join("JOINED")):
            self._run(self._base())
        code, out, _ = self._run(["--status", "--checkpoint", str(self.settings.checkpoint_file)])
        self.assertEqual(code, 0)
        self.assertIn('"success": 3', out)


if __name__ == "__main__":
    unittest.main()
