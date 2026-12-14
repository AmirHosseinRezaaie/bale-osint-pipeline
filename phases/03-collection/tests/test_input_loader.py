import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from collection.config import BASE_DIR
from collection.input_loader import InputFileError, load_phase2_json

SAMPLE = BASE_DIR / "input" / "common_groups.sample.json"


def _payload() -> dict:
    return {
        "source_file": "users.sample.csv",
        "results": [
            {
                "row_number": 2,
                "username": "sample_user_01",
                "result": {
                    "identifier_type": "username",
                    "match_method": "exact_nick",
                    "groups": [
                        {"group_id": 1, "title": "Group A", "is_member": True, "access_hash": None,
                         "members_count": 10},
                        {"group_id": 1, "title": "Duplicate A"},
                        {"group_id": 2, "title": "Group B", "is_member": False, "access_hash": 5},
                    ],
                },
            }
        ],
    }


class InputLoaderTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def _write(self, payload, name: str = "common_groups.json") -> Path:
        path = self.root / name
        path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        return path

    def test_sample_export_is_readable(self):
        source = load_phase2_json(SAMPLE)
        self.assertEqual(source.user_count, 2)
        self.assertEqual(len(source.sha256), 64)
        groups = source.groups_for("sample_user_01")
        self.assertEqual([group.group_id for group in groups], [123456])
        self.assertEqual(groups[0].title, "Sample discussion group")
        self.assertEqual(groups[0].access_hash, 0)
        self.assertTrue(groups[0].is_member)

    def test_numeric_target_keeps_every_reported_group(self):
        source = load_phase2_json(SAMPLE)
        groups = source.groups_for("09121234567")
        self.assertEqual([group.group_id for group in groups], [654321, 654322])
        self.assertFalse(groups[1].is_member)
        self.assertEqual(groups[1].access_hash, 111222333)

    def test_target_lookup_ignores_at_prefix_and_case(self):
        source = load_phase2_json(SAMPLE)
        self.assertEqual(source.record_for("@SAMPLE_USER_01").username, "sample_user_01")
        self.assertTrue(source.has_user("sample_user_01"))

    def test_persian_digits_resolve_the_numeric_target(self):
        source = load_phase2_json(SAMPLE)
        self.assertEqual(source.record_for("۰۹۱۲۱۲۳۴۵۶۷").username, "09121234567")
        self.assertTrue(source.has_user("@٠٩١٢١٢٣٤٥٦٧"))

    def test_missing_target_is_a_clear_error(self):
        source = load_phase2_json(SAMPLE)
        with self.assertRaisesRegex(InputFileError, "not found"):
            source.groups_for("someone_else")

    def test_groups_are_deduplicated_and_null_hash_becomes_zero(self):
        source = load_phase2_json(self._write(_payload()))
        groups = source.groups_for("sample_user_01")
        self.assertEqual([group.group_id for group in groups], [1, 2])
        self.assertEqual(groups[0].access_hash, 0)
        self.assertFalse(groups[1].is_member)
        self.assertEqual(groups[1].access_hash, 5)

    def test_duplicate_user_entries_keep_the_first(self):
        payload = _payload()
        payload["results"].append({
            "row_number": 9,
            "username": "SAMPLE_USER_01",
            "result": {"groups": [{"group_id": 99}]},
        })
        source = load_phase2_json(self._write(payload))
        self.assertEqual(source.user_count, 1)
        self.assertEqual([group.group_id for group in source.groups_for("sample_user_01")], [1, 2])

    def test_invalid_structures_are_rejected(self):
        bad_payloads = {
            "root list": [],
            "no results": {"results": []},
            "result not object": {"results": ["x"]},
            "missing username": {"results": [{"result": {"groups": []}}]},
            "invalid username": {"results": [{"username": "@@bad", "result": {"groups": []}}]},
            "missing result": {"results": [{"username": "sample_user"}]},
            "groups not list": {"results": [{"username": "sample_user", "result": {"groups": "x"}}]},
            "group without id": {"results": [{"username": "sample_user", "result": {"groups": [{"title": "x"}]}}]},
            "group not object": {"results": [{"username": "sample_user", "result": {"groups": ["x"]}}]},
        }
        for label, payload in bad_payloads.items():
            with self.subTest(label=label):
                with self.assertRaises(InputFileError):
                    load_phase2_json(self._write(payload))

    def test_unreadable_or_missing_file_is_rejected(self):
        with self.assertRaises(InputFileError):
            load_phase2_json(self.root / "nope.json")
        broken = self.root / "broken.json"
        broken.write_text("{not json", encoding="utf-8")
        with self.assertRaises(InputFileError):
            load_phase2_json(broken)

    def test_fingerprint_changes_with_file_content(self):
        first = load_phase2_json(self._write(_payload(), "a.json"))
        payload = _payload()
        payload["results"][0]["result"]["groups"].append({"group_id": 3})
        second = load_phase2_json(self._write(payload, "b.json"))
        self.assertNotEqual(first.sha256, second.sha256)

    def test_restrict_to_keeps_only_requested_groups(self):
        source = load_phase2_json(self._write(_payload()))
        restricted = source.restrict_to({2})
        self.assertEqual([group.group_id for group in restricted.groups_for("sample_user_01")], [2])
        self.assertEqual(restricted.sha256, source.sha256)
        self.assertFalse(restricted.has_user("someone_else"))


if __name__ == "__main__":
    unittest.main()
