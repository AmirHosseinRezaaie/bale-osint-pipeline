import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from common_groups.input_loader import InputFileError, load_input_file


class InputLoaderTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def test_txt_skips_comments_blanks_and_marks_invalid_and_duplicate(self):
        path = self.root / "users.txt"
        path.write_text("# comment\n@sample_user\n\nsample_user\nhttps://ble.ir/x\n", encoding="utf-8")
        loaded = load_input_file(path)
        self.assertEqual(loaded.format, "txt")
        self.assertEqual([r.status for r in loaded.records], ["pending", "duplicate", "rejected"])
        self.assertEqual(loaded.records[1].duplicate_of, 2)
        self.assertEqual(loaded.records[2].reason_code, "profile_url_not_supported")

    def test_csv_uses_named_column_and_detects_semicolon(self):
        path = self.root / "users.csv"
        path.write_text("name;username\nA;@sample_a\nB;sample_b\n", encoding="utf-8")
        loaded = load_input_file(path, column="username")
        self.assertEqual([r.username for r in loaded.records], ["sample_a", "sample_b"])

    def test_csv_without_header_uses_first_column(self):
        path = self.root / "users.csv"
        path.write_text("@sample_a,source\nsample_b,source\n", encoding="utf-8")
        loaded = load_input_file(path, has_header=False)
        self.assertEqual([r.username for r in loaded.records], ["sample_a", "sample_b"])

    def test_xlsx_reads_named_sheet_and_column(self):
        from openpyxl import Workbook
        path = self.root / "users.xlsx"
        workbook = Workbook()
        sheet = workbook.active
        sheet.title = "Targets"
        sheet.append(["name", "username"])
        sheet.append(["A", "@sample_a"])
        sheet.append(["B", "sample_b"])
        workbook.save(path)
        loaded = load_input_file(path, sheet_name="Targets", column="username")
        self.assertEqual([r.username for r in loaded.records], ["sample_a", "sample_b"])

    def test_missing_column_has_clear_error(self):
        path = self.root / "users.csv"
        path.write_text("name\nA\n", encoding="utf-8")
        with self.assertRaisesRegex(InputFileError, "column"):
            load_input_file(path, column="username")

    def test_input_hash_changes_when_file_changes(self):
        path = self.root / "users.txt"
        path.write_text("sample_a\n", encoding="utf-8")
        first = load_input_file(path)
        path.write_text("sample_b\n", encoding="utf-8")
        second = load_input_file(path)
        self.assertNotEqual(first.sha256, second.sha256)

    def test_persian_digit_identifier_is_normalized_and_deduplicated(self):
        path = self.root / "users.txt"
        path.write_text("@۰۹۱۲۱۲۳۴۵۶۷\n09121234567\n", encoding="utf-8")
        loaded = load_input_file(path)
        self.assertEqual([r.status for r in loaded.records], ["pending", "duplicate"])
        self.assertEqual(loaded.records[0].username, "09121234567")
        self.assertEqual(loaded.records[1].duplicate_of, 1)


if __name__ == "__main__":
    unittest.main()
