import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from collection.storage import (
    append_messages,
    build_target_payload,
    raw_messages_path,
    read_messages,
    sanitize_name,
    target_json_path,
    write_target_json,
)


class StorageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def test_sanitize_name_is_file_safe(self):
        self.assertEqual(sanitize_name("sample_user_01"), "sample_user_01")
        self.assertEqual(sanitize_name("@sample_user_01"), "sample_user_01")
        self.assertEqual(sanitize_name("a/b\\c:d"), "a_b_c_d")
        self.assertNotIn("/", sanitize_name("..\\..\\etc"))
        self.assertTrue(sanitize_name("").startswith("target_"))
        self.assertTrue(sanitize_name("..").startswith("target_"))
        self.assertLessEqual(len(sanitize_name("x" * 300)), 80)

    def test_paths_live_under_the_private_directories(self):
        raw = raw_messages_path(self.root / "raw", "@sample_user_01", 123)
        self.assertEqual(raw.parent, self.root / "raw" / "sample_user_01")
        self.assertEqual(raw.name, "123.jsonl")
        export = target_json_path(self.root / "output", "@sample_user_01")
        self.assertEqual(export, self.root / "output" / "messages" / "sample_user_01.json")

    def test_append_and_read_roundtrip(self):
        path = self.root / "raw" / "sample_user_01" / "1.jsonl"
        self.assertEqual(append_messages(path, []), 0)
        self.assertEqual(append_messages(path, [{"rid": 1, "text": "سلام", "date": 10}]), 1)
        append_messages(path, [{"rid": 2, "text": "second", "date": 20}])
        messages = read_messages(path)
        self.assertEqual([message["rid"] for message in messages], [1, 2])
        self.assertEqual(messages[0]["text"], "سلام")

    def test_torn_trailing_line_is_ignored(self):
        path = self.root / "raw" / "t" / "1.jsonl"
        append_messages(path, [{"rid": 1}])
        with path.open("a", encoding="utf-8") as handle:
            handle.write('{"rid": 2, "text": "cut')
        self.assertEqual([message["rid"] for message in read_messages(path)], [1])

    def test_missing_raw_file_reads_empty(self):
        self.assertEqual(read_messages(self.root / "nope.jsonl"), [])

    def test_target_payload_aggregates_groups_in_date_order(self):
        target = {"username": "sample_user_01", "uid": 1001, "identifier_type": "username",
                  "match_method": "exact_nick"}
        append_messages(raw_messages_path(self.root, "sample_user_01", 1),
                        [{"rid": 2, "date": 200, "text": "b"}, {"rid": 1, "date": 100, "text": "a"}])
        append_messages(raw_messages_path(self.root, "sample_user_01", 2), [{"rid": 3, "date": 300, "text": "c"}])
        groups = [
            {"group_id": 1, "title": "Group A", "status": "success", "reported_total": 2,
             "collected": 2, "truncated": False, "reason_code": None},
            {"group_id": 2, "title": "Group B", "status": "failed", "reported_total": 0,
             "collected": 0, "truncated": False, "reason_code": "rpc_error"},
        ]
        payload = build_target_payload(target, groups, self.root, method="search")
        self.assertEqual(payload["source"], "Bale Search.SearchMessages")
        self.assertEqual(payload["totals"]["groups"], 2)
        self.assertEqual(payload["totals"]["messages"], 3)
        self.assertEqual([message["rid"] for message in payload["groups"][0]["messages"]], [1, 2])
        self.assertEqual(payload["groups"][1]["status"], "failed")
        self.assertEqual(payload["groups"][1]["reason_code"], "rpc_error")
        self.assertEqual(payload["target"]["uid"], 1001)

    def test_history_method_is_recorded_as_source(self):
        payload = build_target_payload(
            {"username": "sample_user_01", "uid": 1}, [], self.root, method="history",
        )
        self.assertEqual(payload["source"], "Bale Messaging.LoadHistory")
        self.assertEqual(payload["totals"]["messages"], 0)

    def test_write_target_json_is_atomic_and_valid(self):
        path = self.root / "messages" / "sample_user_01.json"
        write_target_json(path, {"target": {"username": "sample_user_01"}, "totals": {"messages": 0}})
        self.assertEqual(json.loads(path.read_text(encoding="utf-8"))["target"]["username"], "sample_user_01")
        self.assertEqual(list(path.parent.glob("*.tmp")), [])


if __name__ == "__main__":
    unittest.main()
