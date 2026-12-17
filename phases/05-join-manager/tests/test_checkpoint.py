import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from join_manager.checkpoint import Checkpoint, CheckpointError, CheckpointLock
from join_manager.input_loader import load_plan


def plan_payload(extra_group=False) -> dict:
    groups = [
        {"group_id": 1, "username": "sample_one", "title": "One", "access_hash": 11, "key": "id:1"},
        {"group_id": 2, "username": None, "title": "Two", "access_hash": 0, "key": "id:2"},
    ]
    if extra_group:
        groups.append({"group_id": 9, "username": "sample_nine", "title": "Nine",
                       "access_hash": 99, "key": "id:9"})
    return {
        "schema_version": 1,
        "plan_id": "plan-1" if not extra_group else "plan-2",
        "status": "ok",
        "totals": {"groups": len(groups), "assigned": len(groups), "unassigned": 0, "sessions": 1},
        "sessions": [{"name": "s1", "enabled": True, "groups": groups}],
    }


class CheckpointTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.path = self.root / "output" / "join_checkpoint.json"
        self.plan = load_plan(self._write_plan(plan_payload()))

    def tearDown(self):
        self.temp.cleanup()

    def _write_plan(self, payload) -> Path:
        path = self.root / "dispatch_plan.json"
        path.write_text(json.dumps(payload), encoding="utf-8")
        return path

    def test_creation_is_bound_to_the_plan(self):
        checkpoint = Checkpoint.open(self.path, self.plan)
        self.assertEqual(checkpoint.payload["schema_version"], 1)
        self.assertEqual(checkpoint.payload["plan_id"], "plan-1")
        self.assertEqual(len(checkpoint.groups()), 2)
        self.assertEqual(len(checkpoint.pending()), 2)
        self.assertEqual(checkpoint.summary(), {"pending": 2})

    def test_progress_is_persisted_and_resumed(self):
        checkpoint = Checkpoint.open(self.path, self.plan)
        checkpoint.update("s1", "id:1", status="success", result="JOINED")
        checkpoint.update("s1", "id:2", status="rejected", result="INVITE_REQUIRED")
        reopened = Checkpoint.open(self.path, self.plan)
        self.assertEqual(reopened.pending(), [])
        self.assertEqual(reopened.summary(), {"success": 1, "rejected": 1})
        self.assertEqual(reopened.result_counts(), {"JOINED": 1, "INVITE_REQUIRED": 1})
        self.assertEqual(reopened.session_summary("s1")["JOINED"], 1)

    def test_reset_starts_over(self):
        checkpoint = Checkpoint.open(self.path, self.plan)
        checkpoint.update("s1", "id:1", status="success", result="JOINED")
        reset = Checkpoint.open(self.path, self.plan, reset=True)
        self.assertEqual(reset.summary(), {"pending": 2})

    def test_changed_plan_is_rejected_or_merged(self):
        Checkpoint.open(self.path, self.plan)
        changed = load_plan(self._write_plan(plan_payload(extra_group=True)))
        with self.assertRaises(CheckpointError):
            Checkpoint.open(self.path, changed)
        merged = Checkpoint.open(self.path, changed, allow_plan_change=True)
        self.assertEqual(len(merged.groups()), 3)
        self.assertEqual(merged.payload["plan_id"], "plan-2")
        self.assertEqual(len(merged.pending()), 3)

    def test_corrupt_checkpoint_is_rejected(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text("{broken", encoding="utf-8")
        with self.assertRaises(CheckpointError):
            Checkpoint.open(self.path, self.plan)

    def test_lock_prevents_a_second_writer(self):
        with CheckpointLock(self.path):
            with self.assertRaises(CheckpointError):
                with CheckpointLock(self.path):
                    pass
        self.assertFalse((self.root / "output" / "join_checkpoint.json.lock").exists())


if __name__ == "__main__":
    unittest.main()
