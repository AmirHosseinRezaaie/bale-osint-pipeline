import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from collection.checkpoint import (
    Checkpoint,
    CheckpointError,
    CheckpointLock,
    decode_state,
    encode_state,
)
from collection.config import BASE_DIR
from collection.input_loader import load_phase2_json

SAMPLE = BASE_DIR / "input" / "common_groups.sample.json"


class CheckpointTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.path = self.root / "output" / "collection_checkpoint.json"
        self.source = load_phase2_json(SAMPLE)

    def tearDown(self):
        self.temp.cleanup()

    def test_creation_starts_every_group_pending(self):
        checkpoint = Checkpoint.open(self.path, self.source, "sample_user_01")
        self.assertTrue(self.path.is_file())
        self.assertEqual(checkpoint.payload["schema_version"], 1)
        self.assertEqual(checkpoint.payload["input_file"], SAMPLE.name)
        target = checkpoint.target("sample_user_01")
        self.assertIsNone(target["uid"])
        self.assertEqual([group["group_id"] for group in checkpoint.groups("sample_user_01")], [123456])
        self.assertEqual(checkpoint.summary("sample_user_01"), {"pending": 1})
        self.assertEqual(len(checkpoint.pending_groups("sample_user_01")), 1)

    def test_progress_is_persisted_and_resumed(self):
        checkpoint = Checkpoint.open(self.path, self.source, "sample_user_01")
        checkpoint.update_target("sample_user_01", uid=1001, identifier_type="username",
                                 match_method="exact_nick", method="search")
        checkpoint.update_group("sample_user_01", 123456, status="success", collected=310,
                                reported_total=310, pages=7)
        reopened = Checkpoint.open(self.path, self.source, "sample_user_01")
        self.assertEqual(reopened.pending_groups("sample_user_01"), [])
        self.assertEqual(reopened.summary("sample_user_01"), {"success": 1})
        self.assertEqual(reopened.target("sample_user_01")["uid"], 1001)
        self.assertEqual(reopened.group("sample_user_01", 123456)["collected"], 310)

    def test_reset_starts_over(self):
        checkpoint = Checkpoint.open(self.path, self.source, "sample_user_01")
        checkpoint.update_group("sample_user_01", 123456, status="success", collected=5)
        reset = Checkpoint.open(self.path, self.source, "sample_user_01", resume=False)
        self.assertEqual(reset.group("sample_user_01", 123456)["status"], "pending")
        self.assertEqual(reset.group("sample_user_01", 123456)["collected"], 0)

    def test_failed_and_interrupted_groups_are_retryable(self):
        checkpoint = Checkpoint.open(self.path, self.source, "sample_user_01")
        checkpoint.update_group("sample_user_01", 123456, status="failed", reason_code="rpc_error")
        self.assertEqual(len(checkpoint.pending_groups("sample_user_01")), 1)
        checkpoint.update_group("sample_user_01", 123456, status="in_progress")
        self.assertEqual(len(checkpoint.pending_groups("sample_user_01")), 1)

    def test_changed_input_fingerprint_is_rejected(self):
        checkpoint = Checkpoint.open(self.path, self.source, "sample_user_01")
        checkpoint.payload["input_sha256"] = "0" * 64
        checkpoint.save()
        with self.assertRaisesRegex(CheckpointError, "differs"):
            Checkpoint.open(self.path, self.source, "sample_user_01")

    def test_unknown_target_is_rejected(self):
        open_checkpoint = Checkpoint.open(self.path, self.source, "sample_user_01")
        open_checkpoint.save()
        with self.assertRaisesRegex(CheckpointError, "target"):
            Checkpoint.open(self.path, self.source, "09121234567")

    def test_changed_group_set_is_rejected(self):
        checkpoint = Checkpoint.open(self.path, self.source, "sample_user_01")
        checkpoint.payload["targets"][0]["groups"].append({"group_id": 999999})
        checkpoint.save()
        with self.assertRaisesRegex(CheckpointError, "groups"):
            Checkpoint.open(self.path, self.source, "sample_user_01")

    def test_corrupt_checkpoint_is_rejected(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text("{broken", encoding="utf-8")
        with self.assertRaises(CheckpointError):
            Checkpoint.open(self.path, self.source, "sample_user_01")

    def test_state_cursor_roundtrip(self):
        self.assertEqual(decode_state(encode_state(b"cursor-value")), b"cursor-value")
        self.assertIsNone(encode_state(None))
        self.assertIsNone(decode_state(None))
        self.assertIsNone(decode_state("not base64!!"))
        self.assertIsNone(decode_state(""))


class LockTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / "checkpoint.json"

    def tearDown(self):
        self.temp.cleanup()

    def test_second_writer_is_refused(self):
        with CheckpointLock(self.path):
            with self.assertRaises(CheckpointError):
                with CheckpointLock(self.path):
                    pass

    def test_dead_process_lock_is_reclaimed(self):
        lock_path = self.path.with_name(self.path.name + ".lock")
        lock_path.write_text(json.dumps({"pid": 999999, "created_at": "x"}), encoding="utf-8")
        with CheckpointLock(self.path):
            self.assertTrue(lock_path.is_file())
        self.assertFalse(lock_path.exists())

    def test_lock_is_released_after_use(self):
        lock_path = self.path.with_name(self.path.name + ".lock")
        with CheckpointLock(self.path):
            self.assertTrue(lock_path.is_file())
        self.assertFalse(lock_path.exists())


if __name__ == "__main__":
    unittest.main()
