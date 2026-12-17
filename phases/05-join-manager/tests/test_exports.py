import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from join_manager.checkpoint import Checkpoint
from join_manager.exports import (
    append_result,
    build_progress,
    write_failed_csv,
    write_progress,
)
from join_manager.input_loader import load_plan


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


class ExportTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        plan_file = self.root / "dispatch_plan.json"
        plan_file.write_text(json.dumps(plan_payload()), encoding="utf-8")
        self.plan = load_plan(plan_file)
        self.checkpoint = Checkpoint.open(self.root / "output" / "cp.json", self.plan)

    def tearDown(self):
        self.temp.cleanup()

    def test_progress_counts_every_status(self):
        self.checkpoint.update("s1", "id:1", status="success", result="JOINED")
        self.checkpoint.update("s1", "id:2", status="rejected", result="INVITE_REQUIRED")
        self.checkpoint.update("s2", "id:3", status="failed", result="TRANSIENT",
                               reason_code="transient")
        self.checkpoint.update("s2", "id:3", status="success", result="ALREADY_MEMBER")
        progress = build_progress(self.plan, self.checkpoint, started_at="then",
                                  dry_run=False, finished=False)
        self.assertEqual(progress["totals"]["assigned"], 3)
        self.assertEqual(progress["totals"]["joined"], 1)
        self.assertEqual(progress["totals"]["already_member"], 1)
        self.assertEqual(progress["totals"]["rejected"], 1)
        self.assertEqual(progress["totals"]["pending"], 0)
        self.assertEqual(progress["plan"]["plan_id"], "plan-1")

    def test_progress_file_is_atomic_json(self):
        path = write_progress(self.root / "out" / "progress.json",
                              build_progress(self.plan, self.checkpoint,
                                             started_at="then", dry_run=True, finished=True))
        payload = json.loads(path.read_text(encoding="utf-8"))
        self.assertTrue(payload["finished"])
        self.assertTrue(payload["dry_run"])
        self.assertEqual(list(path.parent.glob("*.tmp")), [])

    def test_failed_csv_lists_only_unresolved_assignments(self):
        self.checkpoint.update("s1", "id:1", status="success", result="JOINED")
        self.checkpoint.update("s1", "id:2", status="rejected", result="NOT_FOUND")
        self.checkpoint.update("s2", "id:3", status="failed", result="RATE_LIMITED",
                               reason_code="rate_limited")
        path = write_failed_csv(self.root / "out" / "failed.csv", self.checkpoint, self.plan)
        lines = path.read_text(encoding="utf-8").strip().splitlines()
        self.assertEqual(lines[0], "session,group_key,group_id,username,title,status,result,reason_code,attempts")
        self.assertEqual(sum(1 for line in lines if line.startswith("s1,")), 1)
        self.assertEqual(sum(1 for line in lines if line.startswith("s2,")), 1)

    def test_result_jsonl_never_contains_a_token(self):
        path = self.root / "out" / "results.jsonl"
        append_result(path, {"session": "s1", "status": "JOINED", "group_id": 1})
        append_result(path, {"session": "s2", "status": "JOINED", "group_id": 2})
        content = path.read_text(encoding="utf-8")
        self.assertEqual(len(content.strip().splitlines()), 2)
        self.assertNotIn("token", content.lower())


if __name__ == "__main__":
    unittest.main()
