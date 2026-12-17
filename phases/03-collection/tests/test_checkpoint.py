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
USER = "sample_user_01"
NUMERIC = "09121234567"


class CheckpointTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.path = self.root / "output" / "collection_checkpoint.json"
        self.source = load_phase2_json(SAMPLE)

    def tearDown(self):
        self.temp.cleanup()

    def _open(self, usernames=None, **kwargs):
        return Checkpoint.open(self.path, self.source, usernames or [USER], **kwargs)

    def test_creation_queues_every_requested_target(self):
        checkpoint = self._open([USER, NUMERIC])
        self.assertTrue(self.path.is_file())
        self.assertEqual(checkpoint.payload["schema_version"], 2)
        self.assertEqual(checkpoint.payload["input_file"], SAMPLE.name)
        self.assertEqual(len(checkpoint.targets()), 2)
        self.assertEqual(checkpoint.target(USER)["status"], "pending")
        self.assertEqual([group["group_id"] for group in checkpoint.groups(USER)], [123456])
        self.assertEqual(len(checkpoint.groups(NUMERIC)), 2)
        self.assertEqual(len(checkpoint.pending_groups(USER)), 1)
        self.assertEqual(len(checkpoint.pending_targets()), 2)

    def test_progress_is_persisted_and_resumed(self):
        checkpoint = self._open()
        checkpoint.update_target(USER, uid=1001, access_hash=55,
                                 identifier_type="username", match_method="exact_nick")
        checkpoint.update_group(USER, 123456, status="success", collected=312,
                                reported_total=313, pages=17, method_used="search")
        checkpoint.update_target(USER, status="success")
        reopened = self._open()
        self.assertEqual(reopened.pending_groups(USER), [])
        self.assertEqual(reopened.target(USER)["uid"], 1001)
        self.assertEqual(reopened.target(USER)["access_hash"], 55)
        self.assertEqual(reopened.group(USER, 123456)["collected"], 312)
        self.assertEqual(reopened.global_summary(), {"success": 1})

    def test_reset_starts_over(self):
        checkpoint = self._open()
        checkpoint.update_group(USER, 123456, status="success", collected=5)
        reset = self._open(resume=False)
        self.assertEqual(reset.group(USER, 123456)["status"], "pending")
        self.assertEqual(reset.group(USER, 123456)["collected"], 0)

    def test_refresh_reopens_successful_work_for_incremental_update(self):
        checkpoint = self._open()
        checkpoint.update_group(USER, 123456, status="success", collected=312, pages=17,
                                newest_date=1000, method_used="search")
        checkpoint.update_target(USER, status="success")
        refreshed = self._open(refresh=True)
        group = refreshed.group(USER, 123456)
        self.assertEqual((group["status"], group["pages"], group["collected"]), ("pending", 0, 312))
        self.assertEqual(group["newest_date"], 1000)
        self.assertEqual(refreshed.target(USER)["status"], "pending")

    def test_changed_input_fingerprint_is_rejected_or_adopted(self):
        checkpoint = self._open()
        checkpoint.payload["input_sha256"] = "0" * 64
        checkpoint.save()
        with self.assertRaisesRegex(CheckpointError, "differs"):
            self._open()
        adopted = self._open(allow_input_change=True)
        self.assertEqual(adopted.payload["input_sha256"], self.source.sha256)

    def test_unknown_target_is_queued_as_skipped(self):
        checkpoint = self._open(["someone_not_in_phase2"])
        target = checkpoint.target("someone_not_in_phase2")
        self.assertEqual((target["status"], target["reason_code"]), ("skipped", "not_in_phase2"))
        self.assertEqual(checkpoint.pending_targets(), [])

    def test_new_targets_can_be_appended_on_resume(self):
        self._open([USER])
        extended = self._open([USER, NUMERIC])
        self.assertEqual(len(extended.targets()), 2)
        self.assertEqual(extended.target(NUMERIC)["status"], "pending")

    def test_changed_group_set_is_rejected_or_merged(self):
        checkpoint = self._open([USER])
        checkpoint.payload["targets"][0]["groups"].append({"group_id": 999999, "status": "pending"})
        checkpoint.save()
        with self.assertRaisesRegex(CheckpointError, "groups"):
            self._open([USER])
        merged = self._open([USER], allow_input_change=True)
        ids = {group["group_id"] for group in merged.groups(USER)}
        self.assertTrue({123456, 999999} <= ids)

    def test_corrupt_checkpoint_is_rejected(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text("{broken", encoding="utf-8")
        with self.assertRaises(CheckpointError):
            self._open()

    def test_version_one_checkpoint_is_migrated(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        legacy = {
            "schema_version": 1,
            "created_at": "2026-01-01T00:00:00+00:00",
            "updated_at": "2026-01-01T00:00:00+00:00",
            "input_file": SAMPLE.name,
            "input_sha256": self.source.sha256,
            "targets": [{
                "username": USER,
                "uid": 1001,
                "identifier_type": "username",
                "match_method": "exact_nick",
                "groups": [{
                    "group_id": 123456,
                    "title": "Sample",
                    "access_hash": 0,
                    "status": "success",
                    "collected": 10,
                }],
            }],
        }
        self.path.write_text(json.dumps(legacy), encoding="utf-8")
        migrated = self._open()
        self.assertEqual(migrated.payload["schema_version"], 2)
        self.assertEqual(migrated.target(USER)["status"], "success")
        group = migrated.group(USER, 123456)
        self.assertEqual(group["methods_tried"], [])
        self.assertIsNone(group["newest_date"])
        self.assertEqual(len(group["methods_tried"]), 0)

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
