import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from stalker_bot.keyboards import (
    ADMIN_REPLY_ACTIONS,
    USER_REPLY_ACTIONS,
    admin_home_keyboard,
    admin_messages_keyboard,
    admin_reply_keyboard,
    feature_actions_keyboard,
    message_saved_keyboard,
    user_reply_keyboard,
)


def _keyboard_texts(keyboard):
    return [button["text"] for row in keyboard["keyboard"] for button in row]


def _callbacks(keyboard):
    return [button["callback_data"] for row in keyboard["inline_keyboard"] for button in row]


class KeyboardTests(unittest.TestCase):
    def test_user_reply_keyboard_has_feature_buttons(self):
        texts = _keyboard_texts(user_reply_keyboard())
        for label in ("🔍 جست‌وجوی جدید", "📂 آرشیو جست‌وجوها", "🕵️‍♂️ استاک", "📊 گزارش‌ها",
                      "🧠 تحلیل هوشمند", "⚙️ تنظیمات", "💬 پشتیبانی", "🏠 منوی اصلی"):
            self.assertIn(label, texts)
        self.assertEqual(USER_REPLY_ACTIONS["💬 پشتیبانی"], "u:support")

    def test_admin_reply_keyboard_has_five_sections(self):
        texts = _keyboard_texts(admin_reply_keyboard())
        self.assertIn("💬 مدیریت پیام‌ها", texts)
        self.assertIn("🎞️ مدیریت گیف و استیکر", texts)
        self.assertIn("📢 اطلاع‌رسانی همگانی", texts)
        self.assertIn("🚀 مدیریت قابلیت‌ها", texts)
        self.assertIn("👥 مدیریت کاربران", texts)
        self.assertEqual(ADMIN_REPLY_ACTIONS["💬 مدیریت پیام‌ها"], "a:messages")

    def test_stalk_menu_is_available(self):
        self.assertIn("🕵️‍♂️ استاک", _keyboard_texts(user_reply_keyboard()))
        self.assertEqual(USER_REPLY_ACTIONS["🕵️‍♂️ استاک"], "feat:stalk")

    def test_admin_home_inline_still_has_sections(self):
        callbacks = _callbacks(admin_home_keyboard())
        self.assertIn("a:messages", callbacks)
        self.assertIn("a:users", callbacks)

    def test_admin_messages_has_eight_editable_texts(self):
        callbacks = [item for item in _callbacks(admin_messages_keyboard()) if item.startswith("a:msg:")]
        self.assertEqual(len(callbacks), 11)

    def test_feature_actions(self):
        callbacks = _callbacks(feature_actions_keyboard("search"))
        self.assertIn("a:feat_enable:search", callbacks)
        self.assertIn("a:feat_disable:search", callbacks)
        self.assertIn("a:feat_msg:search", callbacks)

    def test_message_saved_actions(self):
        callbacks = _callbacks(message_saved_keyboard("welcome"))
        self.assertIn("a:msg_view:welcome", callbacks)
        self.assertIn("a:messages", callbacks)


if __name__ == "__main__":
    unittest.main()
