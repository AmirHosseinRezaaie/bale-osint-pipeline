import logging
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from stalker_bot.assets import load_assets
from stalker_bot.config import ASSETS_DIR, Settings
from stalker_bot.handlers import BotHandlers
from stalker_bot.search import SearchHit, SearchOutcome
from stalker_bot.storage import Storage


class FakeAPI:
    def __init__(self):
        self.messages = []
        self.stickers = []
        self.answers = []
        self.deleted = []
        self.next_id = 1

    def send_message(self, chat_id, text, reply_markup=None, parse_mode=None):
        message_id = self.next_id
        self.next_id += 1
        self.messages.append({
            "chat_id": chat_id, "text": text,
            "reply_markup": reply_markup, "parse_mode": parse_mode,
            "message_id": message_id,
        })
        return {"message_id": message_id}

    def send_sticker(self, chat_id, file_id):
        self.stickers.append({"chat_id": chat_id, "file_id": file_id})

    def answer_callback_query(self, callback_id, text=None):
        self.answers.append({"id": callback_id, "text": text})

    def delete_message(self, chat_id, message_id):
        self.deleted.append(message_id)


class FakeSearch:
    def __init__(self, outcome=None, error=None):
        self.outcome = outcome
        self.error = error
        self.keywords = []

    def search(self, keyword):
        self.keywords.append(keyword)
        if self.error:
            raise self.error
        return self.outcome or SearchOutcome(hits=[], sessions_ok=1)


def make_hit(rid=1, category="photo", types=("photo", "channel"), text="سلام دنیا"):
    return SearchHit(
        rid=rid, date=200, peer_type=2, peer_id=5, peer_kind="channel",
        peer_title="Channel", peer_username="sample_channel", sender_id=7,
        sender_name="Sender", text=text, snippet=text, category=category,
        types=frozenset(types), link=f"https://ble.ir/sample_channel/{rid}", score=1,
    )


class HandlerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.api = FakeAPI()
        self.db = Storage(Path(self.temp.name) / "bot.db")
        self.db.set_media("sticker", "welcome", "welcome-file-id")
        self.settings = Settings(
            admin_ids=(42,),
            support_id="@sample_support",
            channel_url="https://ble.ir/sample_channel",
        )
        self.handlers = BotHandlers(
            self.api, load_assets(ASSETS_DIR),
            logging.getLogger(f"handler-test-{id(self)}"),
            storage=self.db, settings=self.settings,
        )

    def tearDown(self):
        self.db.close()
        self.temp.cleanup()

    def _message(self, text, user_id=100, chat_id=7):
        return {"message": {"chat": {"id": chat_id},
                            "from": {"id": user_id, "first_name": "Sample", "username": "sample"},
                            "text": text}}

    def _callback(self, data, user_id=100, chat_id=7):
        return {"callback_query": {"id": "cb", "data": data,
                                   "message": {"chat": {"id": chat_id}},
                                   "from": {"id": user_id, "first_name": "Sample"}}}

    def test_regular_start_sends_welcome_sticker_text_and_menu(self):
        self.handlers.handle_update(self._message("/start"))
        self.assertEqual(self.api.stickers[0]["file_id"], "welcome-file-id")
        self.assertIn("در حال آماده‌سازی", self.api.messages[0]["text"])
        texts = [
            button["text"]
            for row in self.api.messages[0]["reply_markup"]["keyboard"]
            for button in row
        ]
        self.assertIn("🔍 جست‌وجوی جدید", texts)
        self.assertIn("💬 پشتیبانی", texts)
        self.assertIsNotNone(self.db.get_user(100))

    def test_admin_start_opens_admin_panel_without_sticker(self):
        self.handlers.handle_update(self._message("/start", user_id=42))
        self.assertEqual(self.api.stickers, [])
        self.assertIn("پنل مدیریت", self.api.messages[0]["text"])
        texts = [
            button["text"]
            for row in self.api.messages[0]["reply_markup"]["keyboard"]
            for button in row
        ]
        self.assertIn("💬 مدیریت پیام‌ها", texts)

    def test_features_button_shows_user_main_menu(self):
        self.handlers.handle_update(self._callback("u:features"))
        texts = [
            button["text"]
            for row in self.api.messages[0]["reply_markup"]["keyboard"]
            for button in row
        ]
        self.assertIn("🔍 جست‌وجوی جدید", texts)
        self.assertIn("⚙️ تنظیمات", texts)

    def test_feature_button_sends_its_message_and_back_keyboard(self):
        self.handlers.handle_update(self._callback("feat:archive"))
        self.assertIn("اتاق بایگانی", self.api.messages[0]["text"])
        callbacks = [
            button["callback_data"]
            for row in self.api.messages[0]["reply_markup"]["inline_keyboard"]
            for button in row
        ]
        self.assertEqual(callbacks, ["u:features", "u:support"])

    def test_support_includes_env_contacts(self):
        self.handlers.handle_update(self._callback("u:support"))
        text = self.api.messages[0]["text"]
        self.assertIn("@sample_support", text)
        self.assertIn("https://ble.ir/sample_channel", text)

    def test_reply_keyboard_text_opens_feature(self):
        self.handlers.handle_update(self._message("📂 آرشیو جست‌وجوها"))
        self.assertIn("اتاق بایگانی", self.api.messages[0]["text"])

    def test_search_intro_and_keyword_flow(self):
        self.handlers.search_engine = FakeSearch(SearchOutcome(
            hits=[make_hit()], sessions_ok=1,
        ))
        self.handlers.handle_update(self._message("🔍 جست‌وجوی جدید"))
        self.assertIn("قیمت هر سرچ", self.api.messages[-1]["text"])
        self.assertEqual(self.handlers.search_engine.keywords, [])
        self.assertIn(100, self.handlers.search_state)
        self.handlers.handle_update(self._message("سلام"))
        self.assertEqual(self.handlers.search_engine.keywords, ["سلام"])
        text = self.api.messages[-1]["text"]
        self.assertIn("نتایج جست‌وجو", text)
        self.assertIn("[سلام دنیا](https://ble.ir/sample_channel/1)", text)
        self.assertEqual(self.db.get_user(100)["coins"], 9)

    def test_search_not_enough_coins(self):
        self.db.set_media("sticker", "no_result", "not-enough-file-id")
        self.db.touch_user(100, "sample", "Sample")
        self.db.spend_coins(100, 10)
        self.handlers.search_engine = FakeSearch()
        self.handlers.handle_update(self._message("🔍 جست‌وجوی جدید"))
        self.assertIn("سکه", self.api.messages[-1]["text"])
        self.assertIn("not-enough-file-id", [item["file_id"] for item in self.api.stickers])
        self.assertNotIn(100, self.handlers.search_state)

    def test_search_pagination_and_filter_callback(self):
        hits = [
            make_hit(rid=index, category="photo", types=("photo", "channel"), text=f"item {index}")
            for index in range(1, 13)
        ]
        self.handlers.search_engine = FakeSearch(SearchOutcome(hits=hits, sessions_ok=1))
        self.handlers.handle_update(self._message("🔍 جست‌وجوی جدید"))
        self.handlers.handle_update(self._message("عکس"))
        session_id = next(iter(self.handlers.search_sessions))
        self.assertIn("صفحه 1/2", self.api.messages[-1]["text"])
        self.handlers.handle_update(self._callback(f"sr:{session_id}:2:all"))
        self.assertIn("صفحه 2/2", self.api.messages[-1]["text"])
        self.handlers.handle_update(self._callback(f"sr:{session_id}:1:photo"))
        self.assertIn("فیلتر: تصویر", self.api.messages[-1]["text"])

    def test_search_error_does_not_charge_coin(self):
        self.handlers.search_engine = FakeSearch(error=RuntimeError("boom"))
        self.handlers.handle_update(self._message("🔍 جست‌وجوی جدید"))
        self.handlers.handle_update(self._message("سلام"))
        self.assertIn("جست‌وجو در حال حاضر", self.api.messages[-1]["text"])
        self.assertEqual(self.db.get_user(100)["coins"], 10)

    def test_admin_reply_keyboard_text_opens_panel(self):
        self.handlers.handle_update(self._message("💬 مدیریت پیام‌ها", user_id=42))
        self.assertIn("مدیریت پیام‌های بات", self.api.messages[0]["text"])

    def test_reply_keyboard_navigation_keeps_root_and_replaces_submenu(self):
        self.handlers.handle_update(self._message("/start"))
        self.handlers.handle_update(self._message("🔍 جست‌وجوی جدید"))
        self.assertEqual(self.api.deleted, [])
        self.handlers.handle_update(self._message("📂 آرشیو جست‌وجوها"))
        self.assertEqual(self.api.deleted, [2])

    def test_blocked_user_is_denied(self):
        self.db.touch_user(100, "sample", "Sample")
        self.db.set_blocked(100, True)
        self.handlers.handle_update(self._message("/start", user_id=100))
        self.assertIn("مسدود", self.api.messages[0]["text"])


if __name__ == "__main__":
    unittest.main()
