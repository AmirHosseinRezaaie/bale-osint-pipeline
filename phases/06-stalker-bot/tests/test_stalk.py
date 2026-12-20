import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from stalker_bot.stalk import (
    StalkDataError, StalkReportService, export_report, normalize_identifier,
    format_utc, normalize_kind, render_deep, render_groups, render_messages, render_types,
)


class StalkReportTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.phase2 = self.root / "phase2.json"
        self.phase3 = self.root / "messages"
        self.phase3.mkdir()
        self.consent = self.root / "consented_targets.txt"
        self.consent.write_text("sample_user_01\n123456789\n", encoding="utf-8")
        self.phase2.write_text(json.dumps({"results": [{
            "username": "sample_user_01", "result": {"groups": [
                {"group_id": 10, "title": "Public room", "username": "public_room"},
                {"group_id": 20, "title": "Private room"},
            ]}
        }]}), encoding="utf-8")
        (self.phase3 / "sample_user_01.json").write_text(json.dumps({
            "generated_at": "2026-12-20T12:00:00+00:00",
            "target": {"uid": "123456789", "username": "sample_user_01"},
            "groups": [
                {"group_id": 10, "title": "Public room", "username": "public_room", "collected": 2,
                 "messages": [{"rid": 1, "date": 100, "kind": "text", "text": "hello"},
                              {"rid": 2, "date": 200, "kind": "photo", "text": "caption"}]},
                {"group_id": 20, "title": "Private room", "collected": 1,
                 "messages": [{"rid": 3, "date": 300, "kind": "sticker"}]},
            ],
        }), encoding="utf-8")
        self.service = StalkReportService(self.phase2, self.phase3, self.consent)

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

    def test_requires_explicit_consent(self):
        with self.assertRaises(StalkDataError):
            self.service.load("@unknown_user")

    def test_malformed_consent_rows_do_not_disable_other_targets(self):
        self.consent.write_text("bad @@@ row\n@sample_user_01\n", encoding="utf-8")
        report = self.service.load("sample_user_01")
        self.assertEqual(report.message_count, 3)

    def test_loads_only_consented_local_exports(self):
        report = self.service.load("@sample_user_01")
        self.assertEqual(report.uid, "123456789")
        self.assertEqual(report.group_count, 2)
        self.assertEqual(report.message_count, 3)
        self.assertEqual(report.public_group_count, 1)
        self.assertEqual(report.type_counts["text"], 1)
        self.assertEqual(report.messages[0]["link"], "https://ble.ir/c/20/3/300")
        self.assertEqual(report.messages[1]["link"], "https://ble.ir/public_room/2/200")

    def test_numeric_id_resolves_existing_phase3_export(self):
        report = self.service.load("۱۲۳۴۵۶۷۸۹")
        self.assertEqual(report.username, "sample_user_01")

    def test_renderers_and_exports(self):
        report = self.service.load("sample_user_01")
        self.assertIn("تعداد پیام‌ها: 3", render_deep(report))
        self.assertIn("متن: 1", render_types(report))
        self.assertIn("@public\\_room", render_groups(report, 1, 1)[0])
        self.assertIn("hello", render_messages(report, 1, 10)[0])
        for fmt in ("csv", "json", "html", "txt"):
            path = export_report(report, fmt, self.root / f"report.{fmt}")
            self.assertTrue(path.is_file())
            self.assertGreater(path.stat().st_size, 0)
        self.assertIn("https://ble.ir/public_room/2/200",
                      (self.root / "report.csv").read_text(encoding="utf-8-sig"))

    def test_millisecond_timestamps_are_rendered_as_utc(self):
        self.assertEqual(format_utc(1700000000000), "2023-11-14 22:13 UTC")
        self.assertEqual(format_utc(0), "زمان نامشخص")

    def test_csv_export_neutralizes_spreadsheet_formulas(self):
        report = self.service.load("sample_user_01")
        report.messages[0]["text"] = "=HYPERLINK('https://example.test')"
        path = export_report(report, "csv", self.root / "safe.csv")
        content = path.read_text(encoding="utf-8-sig")
        self.assertIn("'=HYPERLINK", content)


if __name__ == "__main__":
    unittest.main()
