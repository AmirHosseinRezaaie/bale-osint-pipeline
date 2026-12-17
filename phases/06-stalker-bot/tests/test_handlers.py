import logging
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from stalker_bot.assets import load_assets
from stalker_bot.config import ASSETS_DIR
from stalker_bot.handlers import BotHandlers
from stalker_bot.sticker_vault import StickerVault


class FakeAPI:
    def __init__(self):
        self.messages = []
        self.gifs = []
        self.stickers = []
        self.answers = []

    def send_message(self, chat_id, text, reply_markup=None, parse_mode=None):
        self.messages.append({"chat_id": chat_id, "text": text, "reply_markup": reply_markup,
                              "parse_mode": parse_mode})

    def send_gif(self, chat_id, gif, *, webm=None, caption=None):
        self.gifs.append({"chat_id": chat_id, "gif": Path(gif).name, "caption": caption})

    def send_sticker(self, chat_id, file_id):
        self.stickers.append({"chat_id": chat_id, "file_id": file_id})

    def answer_callback_query(self, callback_id, text=None):
        self.answers.append({"id": callback_id, "text": text})


class HandlerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.api = FakeAPI()
        self.vault = StickerVault(Path(self.temp.name) / "stickers.json")
        self.handlers = BotHandlers(
            self.api, load_assets(ASSETS_DIR), logging.getLogger(f"handler-test-{id(self)}"),
            vault=self.vault,
        )

    def tearDown(self):
        self.temp.cleanup()

    def _message(self, text, chat_id=7):
        return {"message": {"chat": {"id": chat_id}, "from": {"first_name": "Sample"}, "text": text}}

    def test_start_sends_welcome_gif_then_menu(self):
        self.handlers.handle_update(self._message("/start"))
        self.assertEqual(self.api.gifs[0]["gif"], "welcome.gif")
        self.assertEqual(len(self.api.messages), 1)
        self.assertIn("PERSIAN STALKER", self.api.messages[0]["text"])
        self.assertEqual(self.api.messages[0]["parse_mode"], "Markdown")
        buttons = [b for row in self.api.messages[0]["reply_markup"]["inline_keyboard"] for b in row]
        self.assertEqual(len(buttons), 10)

    def test_callback_sends_the_requested_gif(self):
        self.handlers.handle_update({
            "callback_query": {
                "id": "cb1", "data": "gif:success",
                "message": {"chat": {"id": 7}}, "from": {"id": 9},
            }
        })
        self.assertEqual(self.api.answers[0]["id"], "cb1")
        self.assertEqual(self.api.gifs[0]["gif"], "success.gif")
        self.assertIn("4-Success", self.api.gifs[0]["caption"])

    def test_sticker_callback_sends_a_sticker(self):
        self.vault.assign("success", "stored-file-id")
        self.handlers.handle_update({
            "callback_query": {
                "id": "cb-sticker", "data": "sticker:success",
                "message": {"chat": {"id": 7}}, "from": {"id": 9},
            }
        })
        self.assertEqual(self.api.stickers[0]["file_id"], "stored-file-id")
        self.assertEqual(self.api.gifs, [])

    def test_incoming_sticker_is_captured_and_assigned(self):
        self.handlers.handle_update({
            "message": {
                "chat": {"id": 7},
                "sticker": {"file_id": "sticker-file-id", "file_unique_id": "u1", "emoji": "✅"},
            }
        })
        self.assertEqual(self.vault.pending_count(), 1)
        self.handlers.handle_update({
            "callback_query": {"id": "cb-assign", "data": "assign:success",
                               "message": {"chat": {"id": 7}}}
        })
        self.assertEqual(self.vault.get("success"), "sticker-file-id")

    def test_unassigned_sticker_asks_for_file_id(self):
        self.handlers.handle_update({
            "callback_query": {"id": "cb-empty", "data": "sticker:success",
                               "message": {"chat": {"id": 7}}}
        })
        self.assertEqual(self.api.stickers, [])
        self.assertIn("file_id", self.api.messages[0]["text"])

    def test_text_label_sends_the_same_gif(self):
        self.handlers.handle_update(self._message("4-Success"))
        self.assertEqual(self.api.gifs[0]["gif"], "success.gif")
        self.handlers.handle_update(self._message("5"))
        self.assertEqual(self.api.gifs[1]["gif"], "not-enough.gif")

    def test_menu_command_and_unknown_text(self):
        self.handlers.handle_update(self._message("/menu"))
        self.assertIn("منوی تست", self.api.messages[0]["text"])
        self.handlers.handle_update(self._message("چیز نامعتبر"))
        self.assertIn("نشناختم", self.api.messages[1]["text"])
        self.assertEqual(self.api.messages[1]["reply_markup"]["inline_keyboard"][0][0]["callback_data"],
                         "gif:welcome")

    def test_back_to_menu_callback(self):
        self.handlers.handle_update({"callback_query": {"id": "cb2", "data": "menu:main",
                                                      "message": {"chat": {"id": 7}}}})
        self.assertIn("منوی تست", self.api.messages[0]["text"])


if __name__ == "__main__":
    unittest.main()
