import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from collection.config import BASE_DIR
from collection.input_loader import InputFileError, load_phase2_json
from collection.users_loader import (
    load_users_file,
    merge_usernames,
    phase2_usernames,
)

SAMPLE = BASE_DIR / "input" / "common_groups.sample.json"


class UsersFileTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def test_txt_file_skips_comments_and_reports_rejections(self):
        path = self.root / "users.txt"
        path.write_text(
            "# comment\n@sample_user_01\n\nsample_user_01\nhttps://ble.ir/x\nbad name\nsample_user_02\n",
            encoding="utf-8",
        )
        loaded = load_users_file(path)
        self.assertEqual(loaded.usernames, ["sample_user_01", "sample_user_02"])
        reasons = [row.reason_code for row in loaded.rejected]
        self.assertIn("duplicate_username", reasons)
        self.assertIn("profile_url_not_supported", reasons)

    def test_numeric_handles_and_digits_are_normalized(self):
        path = self.root / "users.txt"
        path.write_text("@۰۹۱۲۱۲۳۴۵۶۷\n09121234567\n", encoding="utf-8")
        loaded = load_users_file(path)
        self.assertEqual(loaded.usernames, ["09121234567"])
        self.assertEqual(loaded.rejected[0].reason_code, "duplicate_username")

    def test_csv_column_and_semicolon(self):
        path = self.root / "users.csv"
        path.write_text("user;note\nsample_user_01;a\nsample_user_02;b\n", encoding="utf-8")
        loaded = load_users_file(path, column="user")
        self.assertEqual(loaded.usernames, ["sample_user_01", "sample_user_02"])

    def test_csv_without_header_uses_first_column(self):
        path = self.root / "users.csv"
        path.write_text("sample_user_01,a\nsample_user_02,b\n", encoding="utf-8")
        loaded = load_users_file(path, has_header=False)
        self.assertEqual(loaded.usernames, ["sample_user_01", "sample_user_02"])

    def test_xlsx_sheet_and_column(self):
        try:
            from openpyxl import Workbook
        except ImportError:  # pragma: no cover - optional dependency
            self.skipTest("openpyxl is not installed")
        path = self.root / "users.xlsx"
        workbook = Workbook()
        sheet = workbook.active
        sheet.title = "Targets"
        sheet.append(["user", "note"])
        sheet.append(["sample_user_01", "a"])
        sheet.append(["sample_user_02", "b"])
        workbook.save(path)
        workbook.close()
        loaded = load_users_file(path, column="user", sheet_name="Targets")
        self.assertEqual(loaded.usernames, ["sample_user_01", "sample_user_02"])

    def test_missing_or_empty_files_are_rejected(self):
        with self.assertRaises(InputFileError):
            load_users_file(self.root / "nope.txt")
        empty = self.root / "empty.txt"
        empty.write_text("# only comments\n", encoding="utf-8")
        with self.assertRaises(InputFileError):
            load_users_file(empty)
        unsupported = self.root / "users.json"
        unsupported.write_text("[]", encoding="utf-8")
        with self.assertRaises(InputFileError):
            load_users_file(unsupported)

    def test_merge_usernames_preserves_order_without_duplicates(self):
        self.assertEqual(
            merge_usernames(["a", "b"], ["B", "c"], ["a"]),
            ["a", "b", "c"],
        )

    def test_phase2_usernames_are_reused(self):
        source = load_phase2_json(SAMPLE)
        names = phase2_usernames(source)
        self.assertEqual(names, [record.username for record in source.users])
        self.assertEqual(len(names), 2)


if __name__ == "__main__":
    unittest.main()
