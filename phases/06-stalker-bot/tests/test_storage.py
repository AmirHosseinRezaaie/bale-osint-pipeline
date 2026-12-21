import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from stalker_bot.content import MESSAGE_DEFAULTS, OLD_SEARCH_TEXT
from stalker_bot.storage import Storage


class StorageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / "data" / "bot.db"
        self.db = Storage(self.path)

    def tearDown(self):
        self.db.close()
        self.temp.cleanup()

    def test_messages_are_seeded_and_editable_with_versions(self):
        self.assertEqual(self.db.message("welcome"), MESSAGE_DEFAULTS["welcome"])
        self.db.set_message("welcome", "new welcome", admin_id=42)
        self.assertEqual(self.db.message("welcome"), "new welcome")
        row = self.db.conn.execute("SELECT text FROM bot_message_versions WHERE key='welcome'").fetchone()
        self.assertEqual(row["text"], MESSAGE_DEFAULTS["welcome"])

    def test_features_are_seeded(self):
        keys = [feature["key"] for feature in self.db.features()]
        self.assertEqual(keys, ["search", "archive", "reports", "ai", "settings", "stalk"])
        self.assertEqual(self.db.feature("search")["status"], "ACTIVE")
        self.assertEqual(self.db.feature("stalk")["status"], "ACTIVE")
        self.assertTrue(
            all(item["status"] == "DEVELOPMENT" for item in self.db.features() if item["key"] not in {"search", "stalk"})
        )
        self.db.set_feature_status("search", "ACTIVE", admin_id=1)
        self.assertEqual(self.db.feature("search")["status"], "ACTIVE")

    def test_media_seed_and_alias(self):
        self.assertIsNone(self.db.media("sticker", "welcome"))
        self.db.seed_sticker_ids({"welcome": "welcome-id", "not_enough": "none-id"})
        self.assertEqual(self.db.media("sticker", "welcome"), "welcome-id")
        self.assertEqual(self.db.media("sticker", "no_result"), "none-id")

    def test_users_and_stats(self):
        self.db.touch_user(100, "sample", "Sample")
        self.assertEqual(self.db.get_user(100)["coins"], 10)
        self.assertTrue(self.db.spend_coins(100, 1))
        self.assertEqual(self.db.get_user(100)["coins"], 9)
        self.assertTrue(self.db.spend_coins(100, 9))
        self.assertFalse(self.db.spend_coins(100, 1))
        self.db.touch_user(200, "other", "Other")
        self.assertEqual(self.db.count_users(), 2)
        self.db.set_blocked(200, True)
        stats = self.db.stats()
        self.assertEqual((stats["total"], stats["active"], stats["blocked"]), (2, 1, 1))
        self.assertEqual(self.db.search_users("@sample")[0]["user_id"], 100)
        self.assertEqual(self.db.broadcast_users(), [100])

    def test_broadcast_history(self):
        broadcast_id = self.db.create_broadcast("text", "hello", 2)
        self.db.update_broadcast(broadcast_id, status="DONE", sent=2, failed=0)
        history = self.db.broadcast_history()
        self.assertEqual(history[0]["status"], "DONE")
        self.assertEqual(history[0]["sent"], 2)

    def test_old_search_message_and_feature_are_migrated(self):
        self.db.conn.execute(
            "UPDATE bot_messages SET text = ? WHERE key = 'search'", (OLD_SEARCH_TEXT,)
        )
        self.db.conn.execute(
            "UPDATE bot_features SET status = 'DEVELOPMENT' WHERE key = 'search'"
        )
        self.db.conn.execute("DELETE FROM bot_meta WHERE key = 'search_feature_activated_v1'")
        self.db.conn.commit()
        self.db.close()
        self.db = Storage(self.path)
        self.assertEqual(self.db.message("search"), MESSAGE_DEFAULTS["search"])
        self.assertEqual(self.db.feature("search")["status"], "ACTIVE")

    def test_coming_soon_search_text_with_old_bold_is_migrated(self):
        legacy = "🔍 **موتور جست‌وجو هنوز آماده نیست!**\n\n*The Hunt Hasn't Started Yet!*"
        self.db.conn.execute(
            "UPDATE bot_messages SET text = ? WHERE key = 'search'", (legacy,)
        )
        self.db.conn.commit()
        self.db.close()
        self.db = Storage(self.path)
        self.assertEqual(self.db.message("search"), MESSAGE_DEFAULTS["search"])

    def test_old_archive_and_report_texts_are_migrated(self):
        self.db.conn.execute(
            "UPDATE bot_messages SET text = ? WHERE key = 'archive'",
            ("📂 *اتاق بایگانی هنوز باز نشده!*",),
        )
        self.db.conn.execute(
            "UPDATE bot_messages SET text = ? WHERE key = 'reports'",
            ("📊 *اتاق تحلیل هنوز آماده نیست!*",),
        )
        self.db.conn.commit()
        self.db.close()
        self.db = Storage(self.path)
        self.assertEqual(self.db.message("archive"), MESSAGE_DEFAULTS["archive"])
        self.assertEqual(self.db.message("reports"), MESSAGE_DEFAULTS["reports"])


if __name__ == "__main__":
    unittest.main()
