import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from stalker_bot.stalk import (
    build_report, export_report, format_utc, normalize_identifier,
    normalize_kind, render_deep, render_groups, render_messages, render_types,
)


class StalkReportTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.report = build_report(
            identifier="sample_user_01",
            username="sample_user_01",
            uid="123456789",
            groups=[
                {"group_id": 10, "title": "Public room", "username": "public_room"},
                {"group_id": 20, "title": "Private room"},
            ],
            messages=[
                {"rid": 1, "date": 100, "kind": "text", "text": "hello", "group_id": 10},
                {"rid": 2, "date": 200, "kind": "photo", "text": "caption", "group_id": 10},
                {"rid": 3, "date": 300, "kind": "sticker", "group_id": 20},
            ],
        )

    def tearDown(self):
        self.temp.cleanup()

    def test_normalize_username_and_persian_numeric_identifier(self):
        self.assertEqual(normalize_identifier("@Sample_User_01"), "sample_user_01")
        self.assertEqual(normalize_identifier("۱۲۳۴۵۶۷۸۹"), "123456789")

    def test_media_type_classification_uses_phase3_media_metadata(self):
        self.assertEqual(normalize_kind("media", {"kind": "gif"}), "gif")
        self.assertEqual(normalize_kind("media", {"mime": "image/jpeg"}), "photo")
        self.assertEqual(normalize_kind("media", {"mime": "audio/ogg"}), "voice")
        self.assertEqual(normalize_kind("unknown", raw_variant="videoMessage"), "video_message")

    def test_build_report_links_and_counts(self):
        report = self.report
        self.assertEqual(report.uid, "123456789")
        self.assertEqual(report.group_count, 2)
        self.assertEqual(report.message_count, 3)
        self.assertEqual(report.public_group_count, 1)
        self.assertEqual(report.type_counts["text"], 1)
        # Public messages come first (newest first within the linked group);
        # private-group messages have no link and therefore land on the last pages.
        self.assertEqual([item["rid"] for item in report.messages], [2, 1, 3])
        self.assertEqual(report.messages[0]["link"], "https://ble.ir/public_room/2/200")
        self.assertEqual(report.messages[1]["link"], "https://ble.ir/public_room/1/100")
        self.assertEqual(report.messages[2]["link"], "")

    def test_renderers_and_exports(self):
        report = self.report
        self.assertIn("تعداد پیام‌ها: 3", render_deep(report))
        self.assertIn("متن: 1", render_types(report))
        self.assertIn("@public\\_room", render_groups(report, 1, 1)[0])
        rendered = render_messages(report, 1, 10)[0]
        self.assertIn("[hello](https://ble.ir/public_room/1/100)", rendered)
        self.assertNotIn("https://ble.ir/c/", rendered)
        for fmt in ("csv", "json", "html", "txt"):
            path = export_report(report, fmt, self.root / f"report.{fmt}")
            self.assertTrue(path.is_file())
            self.assertGreater(path.stat().st_size, 0)
        self.assertIn("https://ble.ir/public_room/2/200",
                      (self.root / "report.csv").read_text(encoding="utf-8-sig"))

    def test_csv_export_neutralizes_spreadsheet_formulas(self):
        self.report.messages[0]["text"] = "=HYPERLINK('https://example.test')"
        path = export_report(self.report, "csv", self.root / "safe.csv")
        content = path.read_text(encoding="utf-8-sig")
        self.assertIn("'=HYPERLINK", content)

    def test_millisecond_timestamps_are_rendered_as_utc(self):
        self.assertEqual(format_utc(1700000000000), "2023-11-14 22:13 UTC")
        self.assertEqual(format_utc(0), "زمان نامشخص")


if __name__ == "__main__":
    unittest.main()
