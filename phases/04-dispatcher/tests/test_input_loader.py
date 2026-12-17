import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from dispatcher.input_loader import InputFileError, load_groups, load_sessions


class GroupLoaderTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def test_phase02_export_is_unioned_and_deduplicated(self):
        payload = {
            "results": [
                {"row_number": 2, "username": "sample_user_01", "result": {"groups": [
                    {"group_id": 1, "title": "Shared", "access_hash": 11},
                    {"group_id": 2, "title": "Only A"},
                ]}},
                {"row_number": 3, "username": "sample_user_02", "result": {"groups": [
                    {"group_id": 1, "title": "Shared", "access_hash": 11},
                    {"group_id": 3, "title": "Only B"},
                ]}},
            ]
        }
        path = self.root / "common_groups.json"
        path.write_text(json.dumps(payload), encoding="utf-8")
        loaded = load_groups(path)
        self.assertEqual([group.group_id for group in loaded.groups], [1, 2, 3])
        self.assertEqual(loaded.duplicates, 1)
        self.assertEqual(len(loaded.sha256), 64)
        self.assertEqual(loaded.groups[0].origin, "sample_user_01")

    def test_generic_json_list_and_groups_object(self):
        for payload in ([{"group_id": 5, "title": "A"}, {"username": "sample_group"}],
                        {"groups": [{"group_id": 5}, {"username": "sample_group"}]}):
            path = self.root / "groups.json"
            path.write_text(json.dumps(payload), encoding="utf-8")
            loaded = load_groups(path)
            self.assertEqual(len(loaded.groups), 2)

    def test_csv_and_txt_inputs(self):
        csv_path = self.root / "groups.csv"
        csv_path.write_text("group_id,title,username\n7,Group 7,sample_seven\n,Group 8,sample_eight\n",
                            encoding="utf-8")
        loaded = load_groups(csv_path)
        self.assertEqual(len(loaded.groups), 2)
        self.assertEqual(loaded.groups[0].group_id, 7)

        txt_path = self.root / "groups.txt"
        txt_path.write_text("# comment\n9\n@sample_nine\nbad row here\n", encoding="utf-8")
        loaded = load_groups(txt_path)
        self.assertEqual(len(loaded.groups), 2)
        self.assertEqual(len(loaded.rejected), 1)

    def test_duplicates_are_merged_and_invalid_rows_reported(self):
        path = self.root / "groups.txt"
        path.write_text("10\n10\n", encoding="utf-8")
        loaded = load_groups(path)
        self.assertEqual(len(loaded.groups), 1)
        self.assertEqual(loaded.duplicates, 1)

        invalid = self.root / "invalid.csv"
        invalid.write_text("group_id,title\n,x\n", encoding="utf-8")
        with self.assertRaises(InputFileError):
            load_groups(invalid)

    def test_missing_or_bad_files_are_rejected(self):
        with self.assertRaises(InputFileError):
            load_groups(self.root / "nope.csv")
        bad = self.root / "bad.json"
        bad.write_text("{broken", encoding="utf-8")
        with self.assertRaises(InputFileError):
            load_groups(bad)

    def test_xlsx_input(self):
        try:
            from openpyxl import Workbook
        except ImportError:  # pragma: no cover
            self.skipTest("openpyxl is not installed")
        path = self.root / "groups.xlsx"
        workbook = Workbook()
        sheet = workbook.active
        sheet.append(["group_id", "title"])
        sheet.append([11, "Group 11"])
        sheet.append([12, "Group 12"])
        workbook.save(path)
        workbook.close()
        loaded = load_groups(path)
        self.assertEqual([group.group_id for group in loaded.groups], [11, 12])


class SessionLoaderTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def _write(self, payload):
        path = self.root / "sessions.json"
        path.write_text(json.dumps(payload), encoding="utf-8")
        return path

    def test_manifest_is_parsed_with_defaults(self):
        loaded = load_sessions(self._write({"sessions": [
            {"name": "s1", "max_groups": 500},
            {"name": "s2", "enabled": False, "token_file": "sessions/s2.token"},
        ]}))
        self.assertEqual(len(loaded.sessions), 2)
        self.assertEqual(loaded.sessions[0].max_groups, 500)
        self.assertTrue(loaded.sessions[0].enabled)
        self.assertFalse(loaded.sessions[1].enabled)
        self.assertEqual(loaded.sessions[1].token_file, "sessions/s2.token")
        self.assertEqual(loaded.sessions[0].weight, 1)

    def test_list_root_is_supported(self):
        loaded = load_sessions(self._write([{"name": "s1"}]))
        self.assertEqual([session.name for session in loaded.sessions], ["s1"])

    def test_invalid_entries_are_reported(self):
        loaded = load_sessions(self._write({"sessions": [
            {"name": "s1"},
            {"name": "s1"},
            {"max_groups": 10},
            "bad",
        ]}))
        self.assertEqual(len(loaded.sessions), 1)
        reasons = [item["reason"] for item in loaded.rejected]
        self.assertEqual(reasons, ["duplicate_name", "missing_name", "session_not_object"])

    def test_empty_manifest_or_missing_file_is_rejected(self):
        with self.assertRaises(InputFileError):
            load_sessions(self._write({"sessions": []}))
        with self.assertRaises(InputFileError):
            load_sessions(self.root / "nope.json")


if __name__ == "__main__":
    unittest.main()
