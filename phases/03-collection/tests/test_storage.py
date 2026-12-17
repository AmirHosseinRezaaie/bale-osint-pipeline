import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from collection.storage import (
    append_messages,
    build_target_payload,
    method_json_path,
    purge_outputs,
    raw_messages_path,
    read_messages,
    redact_text,
    sanitize_name,
    target_json_path,
    target_jsonl_path,
    write_target_json,
    write_target_jsonl,
)

TARGET = {"username": "sample_user_01", "uid": 1001, "access_hash": 555,
          "identifier_type": "username", "match_method": "exact_nick"}


def _message(rid, date, source="search", text="hello", group_id=1, access_hash=77):
    return {
        "rid": rid, "date": date, "sender_id": 1001, "kind": "text", "text": text,
        "media": None, "reply_to_rid": None, "edited_at": None,
        "raw_variant": "textMessage", "source": source, "group_id": group_id,
        "access_hash": access_hash, "sender_access_hash": 555,
    }


class StorageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.raw = self.root / "raw"
        self.groups = [
            {"group_id": 1, "title": "Group A", "status": "success", "reported_total": 2,
             "scanned": 10, "collected": 2, "truncated": False, "reason_code": None},
            {"group_id": 2, "title": "Group B", "status": "failed", "reported_total": 0,
             "scanned": 0, "collected": 0, "truncated": False, "reason_code": "rpc_error"},
        ]

    def tearDown(self):
        self.temp.cleanup()

    def _seed(self):
        append_messages(raw_messages_path(self.raw, "sample_user_01", 1), [
            _message(2, 200, text="second"),
            _message(1, 100, text="first"),
            _message(3, 300, source="history", text="from history"),
        ])

    def test_sanitize_name_is_file_safe(self):
        self.assertEqual(sanitize_name("sample_user_01"), "sample_user_01")
        self.assertEqual(sanitize_name("@sample_user_01"), "sample_user_01")
        self.assertEqual(sanitize_name("a/b\\c:d"), "a_b_c_d")
        self.assertNotIn("/", sanitize_name("..\\..\\etc"))
        self.assertTrue(sanitize_name("").startswith("target_"))
        self.assertTrue(sanitize_name("..").startswith("target_"))
        self.assertLessEqual(len(sanitize_name("x" * 300)), 80)

    def test_paths_live_under_the_private_directories(self):
        self.assertEqual(raw_messages_path(self.raw, "@sample_user_01", 123).parent,
                         self.raw / "sample_user_01")
        self.assertEqual(target_json_path(self.root / "output", "sample_user_01"),
                         self.root / "output" / "messages" / "sample_user_01.json")
        self.assertEqual(target_jsonl_path(self.root / "output", "x"),
                         self.root / "output" / "messages" / "x.jsonl")
        self.assertEqual(method_json_path(self.root / "output", "x", "search"),
                         self.root / "output" / "methods" / "search" / "x.json")

    def test_append_and_read_roundtrip(self):
        path = self.raw / "sample_user_01" / "1.jsonl"
        self.assertEqual(append_messages(path, []), 0)
        self.assertEqual(append_messages(path, [{"rid": 1, "text": "سلام"}]), 1)
        append_messages(path, [{"rid": 2, "text": "two"}])
        self.assertEqual([message["rid"] for message in read_messages(path)], [1, 2])

    def test_torn_trailing_line_is_ignored(self):
        path = self.raw / "t" / "1.jsonl"
        append_messages(path, [{"rid": 1}])
        with path.open("a", encoding="utf-8") as handle:
            handle.write('{"rid": 2, "text": "cut')
        self.assertEqual([message["rid"] for message in read_messages(path)], [1])

    def test_merged_payload_dedupes_sorts_and_drops_method(self):
        self._seed()
        payload = build_target_payload(TARGET, self.groups, self.raw, run_id="run1")
        self.assertEqual(payload["schema_version"], 2)
        self.assertEqual(payload["run_id"], "run1")
        self.assertEqual(payload["generated_by"], "bale-osint-pipeline/phase3")
        self.assertEqual(payload["totals"]["groups"], 2)
        self.assertEqual(payload["totals"]["messages"], 3)
        self.assertEqual(payload["methods"], ["history", "search"])
        messages = payload["groups"][0]["messages"]
        self.assertEqual([message["rid"] for message in messages], [1, 2, 3])
        self.assertNotIn("source", messages[0])
        self.assertEqual(messages[0]["access_hash"], 77)
        self.assertEqual(payload["target"]["access_hash"], 555)
        self.assertEqual(payload["groups"][1]["status"], "failed")

    def test_per_method_payload_filters_and_keeps_source(self):
        self._seed()
        search = build_target_payload(TARGET, self.groups, self.raw, method="search", run_id="run1")
        self.assertEqual(search["method"], "search")
        self.assertEqual(search["totals"]["messages"], 2)
        self.assertIn("source", search["groups"][0]["messages"][0])
        history = build_target_payload(TARGET, self.groups, self.raw, method="history", run_id="run1")
        self.assertEqual(history["totals"]["messages"], 1)

    def test_jsonl_export_streams_every_message(self):
        self._seed()
        path = target_jsonl_path(self.root / "output", "sample_user_01")
        write_target_jsonl(path, self.groups, self.raw, "sample_user_01")
        lines = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
        self.assertEqual([line["rid"] for line in lines], [1, 2, 3])
        self.assertEqual(lines[0]["group_id"], 1)

    def test_redaction_touches_exports_only(self):
        self.assertEqual(redact_text("call 09121234567", ("phone",)), "call [phone]")
        self.assertEqual(redact_text("@sample_user hi", ("mention",)), "@[mention] hi")
        self.assertEqual(redact_text("see https://x.y/z", ("url",)), "see [url]")
        append_messages(raw_messages_path(self.raw, "sample_user_01", 1), [
            _message(1, 100, text="call 09121234567 and @sample_user https://x.y/z"),
        ])
        payload = build_target_payload(
            TARGET, self.groups, self.raw, redact=("phone", "mention", "url"),
        )
        text = payload["groups"][0]["messages"][0]["text"]
        self.assertEqual(text, "call [phone] and @[mention] [url]")
        raw = read_messages(raw_messages_path(self.raw, "sample_user_01", 1))[0]["text"]
        self.assertIn("09121234567", raw)

    def test_write_target_json_is_atomic_and_valid(self):
        path = self.root / "messages" / "sample_user_01.json"
        write_target_json(path, {"target": {"username": "sample_user_01"}})
        self.assertEqual(json.loads(path.read_text(encoding="utf-8"))["target"]["username"],
                         "sample_user_01")
        self.assertEqual(list(path.parent.glob("*.tmp")), [])

    def test_purge_removes_only_old_exports(self):
        old_path = target_json_path(self.root / "output", "old")
        new_path = target_json_path(self.root / "output", "new")
        write_target_json(old_path, {"x": 1})
        write_target_json(new_path, {"x": 2})
        ancient = time.time() - 40 * 86400
        os.utime(old_path, (ancient, ancient))
        deleted = purge_outputs(self.root / "output", self.raw, 30)
        self.assertEqual(deleted, [old_path])
        self.assertTrue(new_path.is_file())

    def test_purge_is_disabled_without_a_window(self):
        self.assertEqual(purge_outputs(self.root / "output", self.raw, 0), [])


if __name__ == "__main__":
    unittest.main()
