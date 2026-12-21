import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from stalker_bot.history import (
    load_activity, load_last_search, record_activity, save_last_search,
)
from stalker_bot.search import SearchHit


def make_hit(keyword="hello", rid=1):
    return SearchHit(
        rid=rid, date=1000, peer_type=2, peer_id=5, peer_kind="channel",
        peer_title="Channel", peer_username="sample_channel", sender_id=7,
        sender_name="Sender", text=keyword, snippet=keyword, category="text",
        types=frozenset({"text", "channel"}), link="https://ble.ir/sample_channel/1/1000",
        score=1,
    )


class HistoryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.state = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def test_last_search_is_per_user_and_overwritten(self):
        save_last_search(self.state, 100, "first", [make_hit("first")])
        save_last_search(self.state, 100, "second", [make_hit("second", 2)])
        save_last_search(self.state, 200, "other-user", [])
        first = load_last_search(self.state, 100)
        second = load_last_search(self.state, 200)
        self.assertEqual(first["keyword"], "second")
        self.assertEqual(first["hits"][0].link, "https://ble.ir/sample_channel/1/1000")
        self.assertEqual(second["keyword"], "other-user")
        self.assertEqual(second["hits"], [])

    def test_activity_keeps_only_the_three_most_recent(self):
        for index in range(5):
            record_activity(self.state, 100, "search", keyword=f"q{index}", count=index)
        items = load_activity(self.state, 100)
        self.assertEqual([item["keyword"] for item in items], ["q4", "q3", "q2"])
        self.assertEqual(load_activity(self.state, 999), [])


if __name__ == "__main__":
    unittest.main()
