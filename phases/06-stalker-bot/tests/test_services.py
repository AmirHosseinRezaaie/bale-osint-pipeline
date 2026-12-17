import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from stalker_bot.services import (
    Phase2JsonProvider,
    Phase3JsonCollector,
    ServiceError,
    StalkService,
)
from stalker_bot.services.models import CollectedMessage, GroupRef


class ProviderTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def test_phase2_provider_reads_groups_for_one_username(self):
        path = self.root / "common_groups.json"
        path.write_text(json.dumps({
            "results": [
                {"username": "sample_user_01", "result": {"groups": [
                    {"group_id": 1, "title": "One", "username": "sample_one", "access_hash": 11},
                    {"group_id": 2, "title": "Two", "access_hash": 0},
                ]}},
                {"username": "sample_user_02", "result": {"groups": []}},
            ]
        }), encoding="utf-8")
        groups = Phase2JsonProvider(path).find("@sample_user_01")
        self.assertEqual([group.group_id for group in groups], [1, 2])
        self.assertEqual(groups[1].title, "Two")

    def test_phase2_missing_user_and_file_are_errors(self):
        path = self.root / "common_groups.json"
        path.write_text(json.dumps({"results": []}), encoding="utf-8")
        with self.assertRaises(ServiceError):
            Phase2JsonProvider(path).find("nobody")
        with self.assertRaises(ServiceError):
            Phase2JsonProvider(self.root / "missing.json").find("nobody")

    def test_phase3_collector_filters_by_group(self):
        messages_dir = self.root / "messages"
        messages_dir.mkdir()
        (messages_dir / "sample_user_01.json").write_text(json.dumps({
            "groups": [
                {"group_id": 1, "messages": [
                    {"rid": 10, "date": 100, "kind": "text", "text": "hello"},
                ]},
                {"group_id": 2, "messages": [
                    {"rid": 20, "date": 200, "kind": "text", "text": "other"},
                ]},
            ]
        }), encoding="utf-8")
        collector = Phase3JsonCollector(messages_dir)
        all_messages = collector.collect("sample_user_01", [])
        self.assertEqual([item.rid for item in all_messages], [10, 20])
        filtered = collector.collect("sample_user_01", [GroupRef(1, "One", None)])
        self.assertEqual([item.rid for item in filtered], [10])

    def test_missing_collection_output_is_an_error(self):
        with self.assertRaises(ServiceError):
            Phase3JsonCollector(self.root / "messages").collect("sample_user_01", [])

    def test_stalk_service_combines_both_stages(self):
        class Groups:
            def find(self, username, session=None):
                return [GroupRef(1, "One", "sample_one", 11)]

        class Collector:
            def collect(self, username, groups, session=None):
                return [CollectedMessage(rid=10, date=100, kind="text", text="hi", group_id=1)]

        report = StalkService(Groups(), Collector()).stalk("@sample_user_01")
        self.assertEqual(report.username, "sample_user_01")
        self.assertEqual(report.group_count, 1)
        self.assertEqual(report.message_count, 1)


if __name__ == "__main__":
    unittest.main()
