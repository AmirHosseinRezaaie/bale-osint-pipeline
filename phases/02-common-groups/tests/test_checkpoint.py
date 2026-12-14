import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from common_groups.checkpoint import Checkpoint, CheckpointError, CheckpointLock
from common_groups.input_loader import load_input_file


class CheckpointTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.source_file = self.root / "users.txt"
        self.source_file.write_text("sample_a\nsample_b\n", encoding="utf-8")
        self.source = load_input_file(self.source_file)
        self.path = self.root / "state" / "checkpoint.json"

    def tearDown(self):
        self.temp.cleanup()

    def test_checkpoint_persists_each_update_and_resumes_pending_only(self):
        checkpoint = Checkpoint.open(self.path, self.source)
        checkpoint.update_record(0, status="success", result={"count": 0, "groups": []})
        resumed = Checkpoint.open(self.path, self.source, resume=True)
        self.assertEqual(resumed.pending_indices(), [1])
        self.assertEqual(resumed.summary()["success"], 1)

    def test_in_progress_record_is_retried_after_interruption(self):
        checkpoint = Checkpoint.open(self.path, self.source)
        checkpoint.update_record(0, status="in_progress", attempts=1)
        resumed = Checkpoint.open(self.path, self.source, resume=True)
        self.assertIn(0, resumed.pending_indices())

    def test_changed_input_is_rejected(self):
        Checkpoint.open(self.path, self.source)
        self.source_file.write_text("sample_c\nsample_b\n", encoding="utf-8")
        changed = load_input_file(self.source_file)
        with self.assertRaisesRegex(CheckpointError, "differs"):
            Checkpoint.open(self.path, changed)

    def test_corrupt_checkpoint_is_rejected(self):
        self.path.parent.mkdir(parents=True)
        self.path.write_text("{broken", encoding="utf-8")
        with self.assertRaises(CheckpointError):
            Checkpoint.open(self.path, self.source)

    def test_valid_json_with_wrong_root_type_is_rejected(self):
        self.path.parent.mkdir(parents=True)
        self.path.write_text("[]", encoding="utf-8")
        with self.assertRaises(CheckpointError):
            Checkpoint.open(self.path, self.source)

    def test_lock_prevents_second_writer(self):
        with CheckpointLock(self.path):
            with self.assertRaises(CheckpointError):
                with CheckpointLock(self.path):
                    pass

    def test_lock_recognizes_current_process_as_alive(self):
        self.assertTrue(CheckpointLock._pid_is_running(os.getpid()))

    def test_checkpoint_is_valid_json_and_records_rows(self):
        Checkpoint.open(self.path, self.source)
        payload = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(payload["total"], 2)
        self.assertEqual(payload["records"][0]["row_number"], 1)

    def test_invalid_raw_input_is_preserved_locally_for_correction(self):
        self.source_file.write_text("https://ble.ir/not_a_username\n", encoding="utf-8")
        source = load_input_file(self.source_file)
        Checkpoint.open(self.path, source)
        payload = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(payload["records"][0]["input_value"], "https://ble.ir/not_a_username")
        self.assertEqual(payload["records"][0]["reason_code"], "profile_url_not_supported")


if __name__ == "__main__":
    unittest.main()
