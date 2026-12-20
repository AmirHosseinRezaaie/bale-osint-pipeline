import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from stalker_bot.api import BaleBotAPI, BotAPIError
from stalker_bot.config import Settings


class FakeResponse:
    def __init__(self, payload, status=200):
        self.payload = payload
        self.status_code = status

    def json(self):
        return self.payload


class FakeSession:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def post(self, url, data=None, files=None, timeout=None):
        self.calls.append({"url": url, "data": data, "files": files})
        return self.responses.pop(0)


class ApiTests(unittest.TestCase):
    def setUp(self):
        self.settings = Settings(
            bot_token="test-token",
            api_base="https://example.test/bot{token}",
            request_timeout=5,
        )

    def test_get_me_and_url_do_not_leak_token(self):
        session = FakeSession([FakeResponse({"ok": True, "result": {"username": "sample_bot"}})])
        api = BaleBotAPI(self.settings, session=session)
        self.assertEqual(api.get_me()["username"], "sample_bot")
        self.assertEqual(session.calls[0]["url"], "https://example.test/bottest-token/getMe")
        self.assertNotIn("test-token", repr(api))

    def test_send_message_serializes_inline_keyboard(self):
        session = FakeSession([FakeResponse({"ok": True, "result": {}})])
        api = BaleBotAPI(self.settings, session=session)
        api.send_message(1, "hello", reply_markup={"inline_keyboard": [[{"text": "x", "callback_data": "y"}]]})
        self.assertEqual(json.loads(session.calls[0]["data"]["reply_markup"])["inline_keyboard"][0][0]["text"], "x")

    def test_error_response_raises_without_token(self):
        session = FakeSession([FakeResponse({"ok": False, "description": "Unauthorized"}, status=401)])
        api = BaleBotAPI(self.settings, session=session)
        with self.assertRaises(BotAPIError) as raised:
            api.get_me()
        self.assertIn("Unauthorized", str(raised.exception))
        self.assertNotIn("test-token", str(raised.exception))

    def test_send_gif_falls_back_to_document(self):
        with tempfile.TemporaryDirectory() as temp:
            gif = Path(temp) / "sample.gif"
            gif.write_bytes(b"GIF89a")
            webm = Path(temp) / "sample.webm"
            webm.write_bytes(b"WEBM")
            session = FakeSession([
                FakeResponse({"ok": False, "description": "unknown method"}, status=400),
                FakeResponse({"ok": False, "description": "unknown method"}, status=400),
                FakeResponse({"ok": False, "description": "unknown method"}, status=400),
                FakeResponse({"ok": True, "result": {"message_id": 1}}),
            ])
            api = BaleBotAPI(self.settings, session=session)
            api.send_gif(1, gif, webm=webm, caption="hi")
        methods = [call["url"].rsplit("/", 1)[-1] for call in session.calls]
        self.assertEqual(methods[-1], "sendDocument")
        self.assertEqual(session.calls[-1]["data"]["caption"], "hi")
        self.assertEqual(api.last_send_method, "sendDocument")

    def test_send_sticker_uses_a_saved_file_id(self):
        session = FakeSession([FakeResponse({"ok": True, "result": {"message_id": 9}})])
        api = BaleBotAPI(self.settings, session=session)
        api.send_sticker(1, "stored-file-id")
        self.assertEqual(session.calls[0]["url"].rsplit("/", 1)[-1], "sendSticker")
        self.assertEqual(session.calls[0]["data"]["sticker"], "stored-file-id")
        self.assertIsNone(session.calls[0]["files"])
        self.assertNotIn("caption", session.calls[0]["data"])
        self.assertEqual(api.last_send_method, "sendSticker")

    def test_send_document_uploads_report_file(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "report.json"
            path.write_text("{}", encoding="utf-8")
            session = FakeSession([FakeResponse({"ok": True, "result": {"message_id": 10}})])
            api = BaleBotAPI(self.settings, session=session)
            api.send_document(7, path, caption="report")
            self.assertEqual(session.calls[0]["url"].rsplit("/", 1)[-1], "sendDocument")
            self.assertEqual(session.calls[0]["data"]["caption"], "report")
            self.assertIn("document", session.calls[0]["files"])


if __name__ == "__main__":
    unittest.main()
