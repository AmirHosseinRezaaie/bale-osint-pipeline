import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from stalker_bot.config import BASE_DIR, Settings


class ConfigTests(unittest.TestCase):
    def test_defaults(self):
        settings = Settings()
        self.assertEqual(settings.poll_timeout, 30)
        self.assertEqual(settings.assets_dir, BASE_DIR / "assets")
        self.assertIn("{token}", settings.api_base)
        self.assertEqual(settings.state_dir, BASE_DIR / "state")
        self.assertEqual(settings.admin_ids, ())
        self.assertEqual(settings.support_id, "")
        self.assertEqual(settings.database_path, BASE_DIR / "data" / "stalker.db")
        self.assertEqual(settings.search_page_size, 10)
        self.assertEqual(settings.search_max_pages, 5)
        self.assertEqual(settings.initial_coins, 10)
        self.assertEqual(settings.search_link_template, "https://ble.ir/{nick}/{rid}/{date}")

    def test_environment_values(self):
        env = {
            "BOT_TOKEN": "123:abc",
            "API_BASE": "https://example.test/bot{token}",
            "ADMIN_IDS": "42, 99",
            "SUPPORT_ID": "@sample_support",
            "CHANNEL_URL": "https://ble.ir/sample_channel",
            "DATABASE_PATH": "data/test.db",
            "POLL_TIMEOUT": "5",
            "REQUEST_TIMEOUT": "10",
            "ASSETS_DIR": "assets",
            "LOG_LEVEL": "DEBUG",
            "LOG_FILE": "logs/test.log",
            "SEARCH_TOKEN": "user-token",
            "SEARCH_MAX_PAGES": "3",
            "SEARCH_MAX_RESULTS": "50",
            "SEARCH_PAGE_SIZE": "7",
            "SEARCH_TIMEOUT": "9",
            "SEARCH_CONCURRENCY": "2",
            "SEARCH_LINK_TEMPLATE": "https://ble.ir/{nick}/{rid}/{date}",
            "SEARCH_PRIVATE_LINK_TEMPLATE": "https://ble.ir/c/{peer_id}/{rid}/{date}",
            "INITIAL_COINS": "4",
            "STALK_PAGE_SIZE": "8",
            "STALK_MAX_PAGES": "4",
            "STALK_MAX_MESSAGES": "100",
            "STALK_TIMEOUT": "7",
            "STATE_DIR": "private-state",
        }
        with patch.dict(os.environ, env, clear=True), patch("stalker_bot.config.load_dotenv"):
            settings = Settings.from_environment()
        self.assertEqual(settings.bot_token, "123:abc")
        self.assertEqual(settings.poll_timeout, 5)
        self.assertEqual(settings.request_timeout, 10)
        self.assertEqual(settings.log_level, "DEBUG")
        self.assertEqual(settings.admin_ids, (42, 99))
        self.assertEqual(settings.support_id, "@sample_support")
        self.assertEqual(settings.channel_url, "https://ble.ir/sample_channel")
        self.assertEqual(settings.database_path, (BASE_DIR / "data/test.db").resolve())
        self.assertEqual(settings.search_token, "user-token")
        self.assertEqual(settings.search_max_pages, 3)
        self.assertEqual(settings.search_max_results, 50)
        self.assertEqual(settings.search_page_size, 7)
        self.assertEqual(settings.search_timeout, 9)
        self.assertEqual(settings.search_concurrency, 2)
        self.assertEqual(settings.initial_coins, 4)
        self.assertEqual(settings.stalk_page_size, 8)
        self.assertEqual(settings.stalk_max_pages, 4)
        self.assertEqual(settings.stalk_max_messages, 100)
        self.assertEqual(settings.stalk_timeout, 7)
        self.assertEqual(settings.api_url(), "https://example.test/bot123:abc")

    def test_missing_token_is_rejected_when_required(self):
        with patch.dict(os.environ, {}, clear=True), patch("stalker_bot.config.load_dotenv"):
            with self.assertRaises(ValueError):
                Settings.from_environment()
            settings = Settings.from_environment(require_token=False)
        self.assertEqual(settings.bot_token, "")

    def test_invalid_values(self):
        for key, value in (("POLL_TIMEOUT", "-1"), ("REQUEST_TIMEOUT", "0"),
                           ("LOG_LEVEL", "TRACE"), ("LOG_MAX_BYTES", "10"),
                           ("ADMIN_IDS", "not-a-number"),
                           ("SEARCH_MAX_PAGES", "0"), ("SEARCH_PAGE_SIZE", "0"),
                           ("SEARCH_CONCURRENCY", "0"), ("INITIAL_COINS", "-1")):
            with self.subTest(key=key):
                with patch.dict(os.environ, {key: value}, clear=True), \
                        patch("stalker_bot.config.load_dotenv"):
                    with self.assertRaises(ValueError):
                        Settings.from_environment(require_token=False)

    def test_invalid_stalk_settings(self):
        for key, value in (("STALK_PAGE_SIZE", "0"), ("STALK_PAGE_SIZE", "21"),
                           ("STALK_MAX_PAGES", "0"), ("STALK_MAX_MESSAGES", "-1"),
                           ("STALK_TIMEOUT", "0")):
            with self.subTest(key=key, value=value):
                with patch.dict(os.environ, {key: value}, clear=True), \
                        patch("stalker_bot.config.load_dotenv"):
                    with self.assertRaises(ValueError):
                        Settings.from_environment(require_token=False)


if __name__ == "__main__":
    unittest.main()
