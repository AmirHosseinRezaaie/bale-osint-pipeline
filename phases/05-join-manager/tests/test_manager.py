import asyncio
import json
import logging
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from join_manager.checkpoint import Checkpoint
from join_manager.config import Settings
from join_manager.input_loader import load_plan
from join_manager.manager import JoinManager
from join_manager.models import JoinResult, SessionAccount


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


class FakeClient:
    def __init__(self, token):
        self.token = token

    async def connect(self):
        pass

    async def close(self):
        pass


class ManagerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        plan_file = self.root / "dispatch_plan.json"
        plan_file.write_text(json.dumps(plan_payload()), encoding="utf-8")
        self.plan = load_plan(plan_file)
        self.settings = Settings(
            plan_file=plan_file,
            checkpoint_file=self.root / "out" / "cp.json",
            progress_file=self.root / "out" / "progress.json",
            results_file=self.root / "out" / "results.jsonl",
            failed_csv=self.root / "out" / "failed.csv",
            output_dir=self.root / "out",
            max_workers=4,
            request_delay=0,
            max_retries=0,
            retry_backoff=0,
            rpc_timeout=5,
        )
        self.logger = logging.getLogger(f"manager-test-{id(self)}")
        self.logger.addHandler(logging.NullHandler())
        self.calls = []

    def tearDown(self):
        self.temp.cleanup()

    def _manager(self, settings=None, accounts=None, fake_join=None):
        settings = settings or self.settings
        checkpoint = Checkpoint.open(settings.checkpoint_file, self.plan)
        accounts = accounts or [
            SessionAccount("s1", "token-1"), SessionAccount("s2", "token-2"),
        ]
        manager = JoinManager(
            client_factory=FakeClient, plan=self.plan, checkpoint=checkpoint,
            accounts=accounts, settings=settings, logger=self.logger,
        )
        return manager, checkpoint, settings

    def _run(self, manager, fake_join):
        with patch("join_manager.manager.join_group", side_effect=fake_join):
            return asyncio.run(manager.run_cycle())

    def test_every_session_worker_joins_its_groups(self):
        async def fake_join(client, task, *, timeout=0, dry_run=False):
            self.calls.append((task.session, task.key, dry_run))
            return JoinResult("JOINED", group_id=task.group_id, title=task.title)

        manager, checkpoint, settings = self._manager()
        summary = self._run(manager, fake_join)

        self.assertEqual(summary["joined"], 3)
        self.assertEqual(summary["pending"], 0)
        self.assertEqual(checkpoint.summary(), {"success": 3})
        results = (settings.results_file).read_text(encoding="utf-8").strip().splitlines()
        self.assertEqual(len(results), 3)
        progress = json.loads(settings.progress_file.read_text(encoding="utf-8"))
        self.assertEqual(progress["totals"]["joined"], 3)
        self.assertFalse(progress["finished"])

    def test_already_member_and_dry_run_are_successes(self):
        async def fake_join(client, task, *, timeout=0, dry_run=False):
            if task.key == "id:1":
                return JoinResult("ALREADY_MEMBER")
            if task.key == "id:2":
                return JoinResult("DRY_RUN")
            return JoinResult("JOINED")

        manager, checkpoint, _ = self._manager()
        summary = self._run(manager, fake_join)
        self.assertEqual(summary["already_member"], 1)
        self.assertEqual(summary["dry_run"], 1)
        self.assertEqual(summary["joined"], 1)
        self.assertEqual(checkpoint.summary(), {"success": 3})

    def test_rate_limit_is_retried_then_joined(self):
        attempts = {"called": 0, "id:1": 0}

        async def fake_join(client, task, *, timeout=0, dry_run=False):
            attempts["called"] += 1
            if task.key == "id:1":
                attempts["id:1"] += 1
                if attempts["id:1"] == 1:
                    return JoinResult("RATE_LIMITED", retryable=True, retry_after=0)
            return JoinResult("JOINED")

        settings = replace(self.settings, max_retries=1)
        manager, checkpoint, settings = self._manager(settings=settings)
        summary = self._run(manager, fake_join)

        self.assertEqual(summary["joined"], 3)
        self.assertEqual(attempts["called"], 4)  # three joins + one retry
        self.assertEqual(checkpoint.group("s1", "id:1")["attempts"], 2)

    def test_permanent_result_is_rejected(self):
        async def fake_join(client, task, *, timeout=0, dry_run=False):
            if task.key == "id:2":
                return JoinResult("INVITE_REQUIRED")
            return JoinResult("JOINED")

        manager, checkpoint, _ = self._manager()
        summary = self._run(manager, fake_join)
        self.assertEqual(summary["rejected"], 1)
        record = checkpoint.group("s1", "id:2")
        self.assertEqual((record["status"], record["result"]), ("rejected", "INVITE_REQUIRED"))

    def test_auth_error_stops_only_that_session(self):
        async def fake_join(client, task, *, timeout=0, dry_run=False):
            if task.session == "s1" and task.key == "id:1":
                return JoinResult("AUTH_ERROR")
            return JoinResult("JOINED")

        manager, checkpoint, _ = self._manager()
        summary = self._run(manager, fake_join)

        self.assertEqual(summary["joined"], 1)
        self.assertEqual(summary["pending"], 1)
        self.assertEqual(summary["failed"], 1)
        self.assertEqual(checkpoint.group("s1", "id:1")["status"], "failed")
        self.assertEqual(checkpoint.group("s1", "id:2")["status"], "pending")

    def test_resume_skips_groups_already_joined(self):
        checkpoint = Checkpoint.open(self.settings.checkpoint_file, self.plan)
        checkpoint.update("s1", "id:1", status="success", result="JOINED")
        calls = []

        async def fake_join(client, task, *, timeout=0, dry_run=False):
            calls.append(task.key)
            return JoinResult("JOINED")

        async def run():
            with patch("join_manager.manager.join_group", side_effect=fake_join):
                manager = JoinManager(
                    client_factory=FakeClient, plan=self.plan, checkpoint=checkpoint,
                    accounts=[SessionAccount("s1", "t1"), SessionAccount("s2", "t2")],
                    settings=self.settings, logger=self.logger,
                )
                return await manager.run_cycle()

        summary = asyncio.run(run())
        self.assertEqual(sorted(calls), ["id:2", "id:3"])
        self.assertEqual(summary["joined"], 3)


if __name__ == "__main__":
    unittest.main()
