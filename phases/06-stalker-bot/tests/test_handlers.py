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
from stalker_bot.stalk import build_report
from stalker_bot.storage import Storage


class FakeAPI:
    def __init__(self):
        self.messages = []
        self.stickers = []
        self.answers = []
        self.deleted = []
        self.documents = []
        self.next_id = 1

    def send_message(self, chat_id, text, reply_markup=None, parse_mode=None,
                     protect_content=False):
        message_id = self.next_id
        self.next_id += 1
        self.messages.append({
            "chat_id": chat_id, "text": text,
            "reply_markup": reply_markup, "parse_mode": parse_mode,
            "protect_content": protect_content,
            "message_id": message_id,
        })
        return {"message_id": message_id}

    def send_sticker(self, chat_id, file_id):
        self.stickers.append({"chat_id": chat_id, "file_id": file_id})

    def answer_callback_query(self, callback_id, text=None):
        self.answers.append({"id": callback_id, "text": text})

    def delete_message(self, chat_id, message_id):
        self.deleted.append(message_id)

    def send_document(self, chat_id, path, caption=None):
        self.documents.append({"chat_id": chat_id, "path": path, "caption": caption})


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


class FakeStalk:
    def __init__(self, report=None, error=None):
        self.report = report
        self.error = error
        self.identifiers = []

    def collect(self, identifier):
        self.identifiers.append(identifier)
        if self.error:
            raise self.error
        if self.report is None:
            raise RuntimeError("No fake stalk report configured")
        return self.report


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
        self.db.set_media("sticker", "success", "success-file-id")
        self.stalk_report = build_report(
            identifier="sample_target",
            username="sample_target",
            uid="123456",
            groups=[{"group_id": 1, "title": "Sample room", "username": "sample_room"}],
            messages=[{
                "rid": 9, "date": 100, "kind": "text",
                "text": "sample message", "group_id": 1,
            }],
        )
        self.stalk_service = FakeStalk(self.stalk_report)
        self.settings = Settings(
            admin_ids=(42,),
            support_id="@sample_support",
            channel_url="https://ble.ir/sample_channel",
            state_dir=Path(self.temp.name),
        )
        self.handlers = BotHandlers(
            self.api, load_assets(ASSETS_DIR),
            logging.getLogger(f"handler-test-{id(self)}"),
            storage=self.db, settings=self.settings,
            stalk_service=self.stalk_service,
        )

    def tearDown(self):
        self.db.close()
        self.temp.cleanup()

    def _message(self, text, user_id=100, chat_id=7):
        return {"message": {"chat": {"id": chat_id, "type": "private"},
                            "from": {"id": user_id, "first_name": "Sample", "username": "sample"},
                            "text": text}}

    def _callback(self, data, user_id=100, chat_id=7, message_id=None):
        message = {"chat": {"id": chat_id, "type": "private"}}
        if message_id is not None:
            message["message_id"] = message_id
        return {"callback_query": {"id": "cb", "data": data,
                                   "message": message,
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

    def test_admin_can_open_stalk_menu_from_admin_panel(self):
        self.handlers.handle_update(self._callback("st:menu:home", user_id=42))
        self.assertIn("یکی از گزینه‌های زیر", self.api.messages[-1]["text"])

    def test_admin_reply_keyboard_opens_stalk_menu(self):
        self.handlers.handle_update(self._message("🕵️‍♂️ گزارش استاک مجاز", user_id=42))
        self.assertIn("یکی از گزینه‌های زیر", self.api.messages[-1]["text"])

    def test_stalk_back_returns_admin_to_admin_home(self):
        self.handlers.handle_update(self._callback("st:back", user_id=42))
        self.assertIn("پنل مدیریت", self.api.messages[-1]["text"])

    def test_stalk_back_returns_user_to_features_menu(self):
        self.handlers.handle_update(self._callback("st:back", user_id=100))
        self.assertIn("آشنایی با قابلیت", self.api.messages[-1]["text"])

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
        self.assertIn("آرشیو جست‌وجو", self.api.messages[0]["text"])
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
        self.assertIn("آرشیو جست‌وجو", self.api.messages[0]["text"])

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

    def test_search_page_replacement_deletes_only_the_previous_page(self):
        hits = [
            make_hit(rid=index, category="photo", types=("photo", "channel"), text=f"item {index}")
            for index in range(1, 13)
        ]
        self.handlers.search_engine = FakeSearch(SearchOutcome(hits=hits, sessions_ok=1))
        self.handlers.handle_update(self._message("🔍 جست‌وجوی جدید"))
        intro_id = self.api.messages[-1]["message_id"]
        self.handlers.handle_update(self._message("عکس"))
        session_id = next(iter(self.handlers.search_sessions))
        page_id = self.api.messages[-1]["message_id"]
        self.assertEqual(self.api.deleted, [])
        self.handlers.handle_update(
            self._callback(f"sr:{session_id}:2:all", message_id=page_id)
        )
        self.assertIn(page_id, self.api.deleted)
        self.assertNotIn(intro_id, self.api.deleted)

    def test_archive_shows_the_last_search_without_charging_again(self):
        self.handlers.search_engine = FakeSearch(SearchOutcome(hits=[make_hit()], sessions_ok=1))
        self.handlers.handle_update(self._message("🔍 جست‌وجوی جدید"))
        self.handlers.handle_update(self._message("سلام"))
        coins = self.db.get_user(100)["coins"]
        self.handlers.handle_update(self._message("📂 آرشیو جست‌وجوها"))
        text = self.api.messages[-1]["text"]
        self.assertIn("آرشیو آخرین جست‌وجو", text)
        self.assertIn("سلام", text)
        self.assertIn("سلام دنیا", text)
        self.assertEqual(self.db.get_user(100)["coins"], coins)

    def test_archive_without_a_saved_search_shows_guidance(self):
        self.handlers.handle_update(self._message("📂 آرشیو جست‌وجوها"))
        self.assertIn("هنوز جست‌وجویی", self.api.messages[-1]["text"])

    def test_reports_show_recent_search_and_stalk_actions(self):
        self.handlers.search_engine = FakeSearch(SearchOutcome(hits=[make_hit()], sessions_ok=1))
        self.handlers.handle_update(self._message("🔍 جست‌وجوی جدید"))
        self.handlers.handle_update(self._message("سلام"))
        self.handlers.handle_update(self._callback("st:mode:username"))
        self.handlers.handle_update(self._message("sample_target"))
        self.handlers.handle_update(self._message("📊 گزارش‌ها"))
        text = self.api.messages[-1]["text"]
        self.assertIn("گزارش عملکردهای اخیر", text)
        self.assertIn("سلام", text)
        self.assertIn("استاک", text)
        self.assertIn("@sample\\_target", text)

    def test_search_error_does_not_charge_coin(self):
        self.handlers.search_engine = FakeSearch(error=RuntimeError("boom"))
        self.handlers.handle_update(self._message("🔍 جست‌وجوی جدید"))
        self.handlers.handle_update(self._message("سلام"))
        self.assertIn("جست‌وجو در حال حاضر", self.api.messages[-1]["text"])
        self.assertEqual(self.db.get_user(100)["coins"], 10)

    def test_admin_reply_keyboard_text_opens_panel(self):
        self.handlers.handle_update(self._message("💬 مدیریت پیام‌ها", user_id=42))
        self.assertIn("مدیریت پیام‌های بات", self.api.messages[0]["text"])

    def test_reply_keyboard_navigation_keeps_menu_messages(self):
        self.handlers.handle_update(self._message("/start"))
        self.handlers.handle_update(self._message("🔍 جست‌وجوی جدید"))
        self.assertEqual(self.api.deleted, [])
        self.handlers.handle_update(self._message("📂 آرشیو جست‌وجوها"))
        self.assertEqual(self.api.deleted, [])

    def test_blocked_user_is_denied(self):
        self.db.touch_user(100, "sample", "Sample")
        self.db.set_blocked(100, True)
        self.handlers.handle_update(self._message("/start", user_id=100))
        self.assertIn("مسدود", self.api.messages[0]["text"])

    def test_stalk_menu_and_report_flow(self):
        self.handlers.handle_update(self._message("🕵️‍♂️ استاک"))
        self.assertIn("یکی از گزینه‌های زیر", self.api.messages[-1]["text"])
        callbacks = [button["callback_data"] for row in self.api.messages[-1]["reply_markup"]["inline_keyboard"] for button in row]
        self.assertIn("st:mode:username", callbacks)
        self.handlers.handle_update(self._callback("st:mode:username"))
        self.handlers.handle_update(self._message("@sample_target"))
        self.assertIn("ردپاهای سطحی", self.api.messages[-1]["text"])
        self.assertIn("success-file-id", [item["file_id"] for item in self.api.stickers])
        report_id = next(iter(self.handlers.stalk_reports))
        self.handlers.handle_update(self._callback(f"st:deep:{report_id}"))
        self.assertIn("تعداد پیام‌ها: 1", self.api.messages[-1]["text"])
        panel_callbacks = [button["callback_data"] for row in self.api.messages[-1]["reply_markup"]["inline_keyboard"] for button in row]
        self.assertEqual(len(panel_callbacks), 11)
        self.handlers.handle_update(self._callback(f"st:types:{report_id}"))
        self.assertIn("متن: 1", self.api.messages[-1]["text"])
        self.handlers.handle_update(self._callback(f"st:groups:{report_id}:1"))
        self.assertIn("sample\\_room", self.api.messages[-1]["text"])
        self.handlers.handle_update(self._callback(f"st:common:{report_id}:1"))
        self.assertIn("گروه‌های مشترک", self.api.messages[-1]["text"])
        self.handlers.handle_update(self._callback(f"st:messages:{report_id}:1:text"))
        self.assertIn("sample message", self.api.messages[-1]["text"])
        self.handlers.handle_update(self._callback(f"st:favorites:{report_id}:1"))
        self.assertIn("لیست گروه‌ها", self.api.messages[-1]["text"])
        self.handlers.handle_update(self._callback(f"st:soon:{report_id}"))
        self.assertIn("به زودی فعال", self.api.messages[-1]["text"])
        self.handlers.handle_update(self._callback(f"st:share:{report_id}"))
        self.assertIn("خلاصه", self.api.messages[-1]["text"])

    def test_stalk_menu_message_stays_after_selecting_a_mode(self):
        self.handlers.handle_update(self._message("🕵️‍♂️ استاک"))
        menu_id = self.api.messages[-1]["message_id"]
        self.handlers.handle_update(
            self._callback("st:mode:username", message_id=menu_id)
        )
        self.assertNotIn(menu_id, self.api.deleted)
        self.assertIn("یوزرنیم", self.api.messages[-1]["text"])

    def test_stalk_result_message_requests_no_copy_protection(self):
        self.handlers.handle_update(self._callback("st:mode:username"))
        self.handlers.handle_update(self._message("sample_target"))
        self.assertTrue(self.api.messages[-1]["protect_content"])

    def test_stalk_pagination_replaces_only_the_previous_page(self):
        messages = [
            {"rid": index, "date": 100 + index, "kind": "text",
             "text": f"message {index}", "group_id": 1}
            for index in range(1, 21)
        ]
        self.stalk_service.report = build_report(
            identifier="sample_target", username="sample_target", uid="123456",
            groups=[{"group_id": 1, "title": "Sample room", "username": "sample_room"}],
            messages=messages,
        )
        self.handlers.handle_update(self._callback("st:mode:username"))
        self.handlers.handle_update(self._message("sample_target"))
        report_id = next(iter(self.handlers.stalk_reports))
        self.handlers.handle_update(self._callback(f"st:messages:{report_id}:1:all"))
        page_id = self.api.messages[-1]["message_id"]
        self.assertIn("صفحه: 1", self.api.messages[-1]["text"])
        self.assertEqual(self.api.deleted, [])
        self.handlers.handle_update(
            self._callback(f"st:messages:{report_id}:2:all", message_id=page_id)
        )
        self.assertIn(page_id, self.api.deleted)
        self.assertIn("صفحه: 2", self.api.messages[-1]["text"])

    def test_stalk_numeric_id_mode_uses_live_service(self):
        self.handlers.handle_update(self._callback("st:mode:uid"))
        self.handlers.handle_update(self._message("123456"))
        self.assertIn("ردپاهای سطحی", self.api.messages[-1]["text"])

    def test_stalk_collects_report_without_consent_registry(self):
        self.handlers.handle_update(self._callback("st:mode:username"))
        self.handlers.handle_update(self._message("sample_target"))
        self.assertIn("ردپاهای سطحی", self.api.messages[-1]["text"])

    def test_stalk_menu_is_open_to_regular_users(self):
        self.handlers.handle_update(self._message("🕵️‍♂️ استاک", user_id=101))
        self.assertIn("یکی از گزینه‌های زیر", self.api.messages[-1]["text"])

    def test_stalk_is_private_chat_only(self):
        update = self._message("🕵️‍♂️ استاک")
        update["message"]["chat"]["type"] = "group"
        self.handlers.handle_update(update)
        self.assertIn("گفت‌وگوی خصوصی", self.api.messages[-1]["text"])
        self.assertNotIn(100, self.handlers.stalk_state)

    def test_stalk_forward_mode_requires_forward_sender_metadata(self):
        self.handlers.handle_update(self._callback("st:mode:forward"))
        self.handlers.handle_update({"message": {"chat": {"id": 7}, "from": {"id": 100},
                                                  "forward_from": {"username": "sample_target"}}})
        self.assertIn("ردپاهای سطحی", self.api.messages[-1]["text"])

    def test_stalk_download_exports_selected_format(self):
        self.handlers.handle_update(self._callback("st:mode:username"))
        self.handlers.handle_update(self._message("sample_target"))
        report_id = next(iter(self.handlers.stalk_reports))
        self.handlers.handle_update(self._callback(f"st:export:{report_id}:json"))
        self.assertEqual(len(self.api.documents), 1)
        self.assertFalse(self.api.documents[0]["path"].exists())


if __name__ == "__main__":
    unittest.main()
