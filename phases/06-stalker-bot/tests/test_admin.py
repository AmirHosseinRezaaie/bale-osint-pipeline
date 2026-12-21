import logging
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from stalker_bot.assets import load_assets
from stalker_bot.config import ASSETS_DIR, Settings
from stalker_bot.handlers import BotHandlers
from stalker_bot.storage import Storage


class FakeAPI:
    def __init__(self):
        self.messages = []
        self.stickers = []
        self.animations = []
        self.gifs = []
        self.answers = []
        self.deleted = []
        self.next_id = 1

    def send_message(self, chat_id, text, reply_markup=None, parse_mode=None):
        self.messages.append({"chat_id": chat_id, "text": text, "reply_markup": reply_markup})
        message_id = self.next_id
        self.next_id += 1
        return {"message_id": message_id}

    def send_sticker(self, chat_id, file_id):
        self.stickers.append({"chat_id": chat_id, "file_id": file_id})

    def send_animation(self, chat_id, file_id):
        self.animations.append({"chat_id": chat_id, "file_id": file_id})

    def send_gif(self, chat_id, gif, *, webm=None, caption=None):
        self.gifs.append({"chat_id": chat_id, "gif": str(gif)})
        return {"message_id": self.next_id}

    def answer_callback_query(self, callback_id, text=None):
        self.answers.append(callback_id)

    def delete_message(self, chat_id, message_id):
        self.deleted.append(message_id)


class AdminPanelTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.api = FakeAPI()
        self.db = Storage(Path(self.temp.name) / "bot.db")
        self.db.set_media("sticker", "welcome", "old-file-id")
        self.settings = Settings(
            admin_ids=(42,), support_id="@support", state_dir=Path(self.temp.name),
        )
        self.handlers = BotHandlers(
            self.api, load_assets(ASSETS_DIR),
            logging.getLogger(f"admin-test-{id(self)}"),
            storage=self.db, settings=self.settings,
        )
        self.admin = 42

    def tearDown(self):
        self.db.close()
        self.temp.cleanup()

    def _cb(self, data):
        self.handlers.handle_update({
            "callback_query": {"id": "cb", "data": data,
                               "message": {"chat": {"id": 7}},
                               "from": {"id": self.admin}}
        })

    def _text(self, text):
        self.handlers.handle_update({
            "message": {"chat": {"id": 7}, "from": {"id": self.admin}, "text": text}
        })

    def _sticker(self, file_id):
        self.handlers.handle_update({
            "message": {"chat": {"id": 7}, "from": {"id": self.admin},
                        "sticker": {"file_id": file_id}}
        })

    def _animation(self, file_id):
        self.handlers.handle_update({
            "message": {"chat": {"id": 7}, "from": {"id": self.admin},
                        "animation": {"file_id": file_id}}
        })

    def test_message_is_previewed_then_saved(self):
        self._cb("a:msg_edit:welcome")
        self._text("متن جدید خوش‌آمد")
        self.assertIn("پیش‌نمایش", self.api.messages[-1]["text"])
        self.assertNotEqual(self.db.message("welcome"), "متن جدید خوش‌آمد")
        self._cb("a:msg_save")
        self.assertEqual(self.db.message("welcome"), "متن جدید خوش‌آمد")
        self.assertIn("ذخیره موفق", self.api.messages[-1]["text"])

    def test_feature_activation(self):
        self._cb("a:feat_enable:search")
        self.assertIn("اطمینان", self.api.messages[-1]["text"])
        self._cb("a:feat_do:search:ACTIVE")
        self.assertEqual(self.db.feature("search")["status"], "ACTIVE")

    def test_sticker_can_be_replaced(self):
        self._cb("a:med_rep:sticker:welcome")
        self._sticker("new-file-id")
        self.assertEqual(self.db.media("sticker", "welcome"), "old-file-id")
        self._cb("a:med_save:sticker")
        self.assertEqual(self.db.media("sticker", "welcome"), "new-file-id")

    def test_gif_can_be_replaced(self):
        self._cb("a:med_rep:gif:welcome")
        self._animation("gif-file-id")
        self._cb("a:med_save:gif")
        self.assertEqual(self.db.media("gif", "welcome"), "gif-file-id")

    def test_media_library_item_opens(self):
        self._cb("a:medi:sticker:welcome")
        self.assertIn("استیکر خوش‌آمدگویی", self.api.messages[-1]["text"])

    def test_gif_library_item_previews_local_gif(self):
        self._cb("a:medi:gif:welcome")
        self.assertEqual(len(self.api.gifs), 1)
        self.assertIn("welcome.gif", self.api.gifs[0]["gif"])

    def test_media_replacement_can_be_cancelled(self):
        self._cb("a:med_rep:sticker:welcome")
        self.assertIn("a:cancel:media",
                      str(self.api.messages[-1]["reply_markup"]))
        self._cb("a:cancel:media")
        self.assertEqual(self.handlers.admin.flows.get(42), None)

    def test_user_search_flow(self):
        self.db.touch_user(100, "sample", "Sample")
        self._cb("a:users:search")
        self._text("100")
        self.assertIn("100", self.api.messages[-1]["text"])
        self.assertIn("اطلاعات کاربر", self.api.messages[-1]["text"])

    def test_admin_message_list_is_sent(self):
        self._cb("a:messages")
        self.assertIn("مدیریت پیام‌های بات", self.api.messages[-1]["text"])
        self.assertGreaterEqual(len(self.api.messages[-1]["reply_markup"]["inline_keyboard"]), 8)

    def test_admin_reply_navigation_keeps_menu_messages(self):
        self._text("/start")
        self._text("💬 مدیریت پیام‌ها")
        self.assertEqual(self.api.deleted, [])


if __name__ == "__main__":
    unittest.main()
