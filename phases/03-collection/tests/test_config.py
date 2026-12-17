import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from collection.config import (
    BASE_DIR,
    DEFAULT_INPUT_FILE,
    ENV_FILE,
    OUTPUT_DIR,
    TOKEN_FILE,
    Settings,
    load_token,
    save_token,
)


class ConfigTests(unittest.TestCase):
    def test_paths_are_scoped_to_phase_three(self):
        self.assertEqual(BASE_DIR.name, "03-collection")
        self.assertEqual(ENV_FILE, BASE_DIR / ".env")
        self.assertEqual(TOKEN_FILE, BASE_DIR / ".bale_token")
        self.assertEqual(Settings().checkpoint_file.parent, OUTPUT_DIR)
        self.assertEqual(Settings().output_dir, OUTPUT_DIR)
        self.assertEqual(Settings().raw_dir, OUTPUT_DIR / "raw")
        self.assertEqual(Settings().page_size, 40)

    def test_default_input_points_at_the_phase_two_export(self):
        self.assertEqual(Settings().input_file, DEFAULT_INPUT_FILE)
        self.assertEqual(DEFAULT_INPUT_FILE.parent.parent.name, "02-common-groups")
        self.assertEqual(DEFAULT_INPUT_FILE.parent.name, "output")
        self.assertEqual(DEFAULT_INPUT_FILE.name, "common_groups.json")

    def test_settings_are_loaded_from_environment(self):
        env = {
            "RPC_TIMEOUT": "5",
            "PAGE_SIZE": "10",
            "MAX_PAGES": "50",
            "MAX_MESSAGES": "300",
            "COLLECTION_METHOD": "history",
            "RESUME": "false",
            "REQUEST_DELAY_SECONDS": "0.5",
            "MAX_RETRIES": "1",
            "RETRY_BACKOFF_SECONDS": "1.5",
            "INPUT_FILE": "input/x.json",
            "CHECKPOINT_FILE": "output/cp.json",
            "OUTPUT_DIR": "out",
            "RAW_DIR": "out/raw",
            "LOG_FILE": "logs/l.log",
        }
        with patch.dict(os.environ, env, clear=True), patch("collection.config.load_dotenv"):
            settings = Settings.from_environment()
        self.assertEqual(settings.rpc_timeout, 5)
        self.assertEqual(settings.page_size, 10)
        self.assertEqual(settings.max_pages, 50)
        self.assertEqual(settings.max_messages, 300)
        self.assertEqual(settings.method, "history")
        self.assertFalse(settings.resume)
        self.assertEqual(settings.max_retries, 1)
        self.assertEqual(settings.input_file, (BASE_DIR / "input/x.json").resolve())
        self.assertEqual(settings.checkpoint_file, (BASE_DIR / "output/cp.json").resolve())
        self.assertEqual(settings.output_dir, (BASE_DIR / "out").resolve())
        self.assertEqual(settings.raw_dir, (BASE_DIR / "out/raw").resolve())
        self.assertEqual(settings.log_file, (BASE_DIR / "logs/l.log").resolve())

    def test_legacy_page_size_is_capped_at_bale_history_limit(self):
        with patch.dict(os.environ, {"PAGE_SIZE": "100"}, clear=True), \
                patch("collection.config.load_dotenv"):
            settings = Settings.from_environment()
        self.assertEqual(settings.page_size, 40)

    def test_invalid_settings_are_rejected(self):
        cases = [
            ("RPC_TIMEOUT", "0"),
            ("PAGE_SIZE", "0"),
            ("PAGE_SIZE", "501"),
            ("PAGE_SIZE", "abc"),
            ("MAX_PAGES", "-1"),
            ("MAX_MESSAGES", "-1"),
            ("MAX_RETRIES", "-1"),
            ("REQUEST_DELAY_SECONDS", "-1"),
            ("COLLECTION_METHOD", "telepathy"),
            ("LOG_LEVEL", "TRACE"),
            ("RESUME", "maybe"),
            ("LOG_MAX_BYTES", "10"),
            ("LOG_BACKUP_COUNT", "0"),
            ("SINCE_DATE", "2023-13-01"),
            ("FROM_DATE", "yesterday"),
            ("EMPTY_PAGE_LIMIT", "-1"),
            ("CYCLE_DELAY_SECONDS", "-1"),
            ("MAX_CYCLES", "-1"),
            ("RETENTION_DAYS", "-1"),
            ("REDACT", "password"),
        ]
        for key, value in cases:
            with self.subTest(key=key, value=value):
                with patch.dict(os.environ, {key: value}, clear=True), patch("collection.config.load_dotenv"):
                    with self.assertRaises(ValueError):
                        Settings.from_environment()

    def test_since_date_is_parsed_to_utc_milliseconds(self):
        with patch.dict(os.environ, {"SINCE_DATE": "2023-01-01"}, clear=True), \
                patch("collection.config.load_dotenv"):
            settings = Settings.from_environment()
        self.assertEqual(settings.since_date, 1672531200000)
        with patch.dict(os.environ, {}, clear=True), patch("collection.config.load_dotenv"):
            self.assertEqual(Settings.from_environment().since_date, 0)

    def test_from_date_and_empty_page_limit_are_loaded(self):
        env = {"FROM_DATE": "2024-06-01", "EMPTY_PAGE_LIMIT": "50"}
        with patch.dict(os.environ, env, clear=True), patch("collection.config.load_dotenv"):
            settings = Settings.from_environment()
        self.assertEqual(settings.from_date, 1717200000000)
        self.assertEqual(settings.empty_page_limit, 50)

    def test_from_date_must_be_newer_than_since_date(self):
        env = {"FROM_DATE": "2023-01-01", "SINCE_DATE": "2024-01-01"}
        with patch.dict(os.environ, env, clear=True), patch("collection.config.load_dotenv"):
            with self.assertRaises(ValueError):
                Settings.from_environment()

    def test_defaults_use_the_fast_search_strategy(self):
        settings = Settings()
        self.assertEqual(settings.method, "search")
        self.assertEqual(settings.page_size, 40)
        self.assertEqual(settings.max_pages, 0)
        self.assertEqual(settings.request_delay, 0.0)

    def test_defaults_keep_batch_mode_safe(self):
        settings = Settings()
        self.assertIsNone(settings.users_file)
        self.assertTrue(settings.fallback)
        self.assertFalse(settings.refresh)
        self.assertFalse(settings.watch)
        self.assertEqual(settings.cycle_delay, 60.0)
        self.assertEqual(settings.max_cycles, 0)
        self.assertFalse(settings.allow_input_change)
        self.assertEqual(settings.redact, ())
        self.assertEqual(settings.retention_days, 0)

    def test_batch_and_resilience_settings_are_loaded(self):
        env = {
            "USERS_FILE": "input/users.txt",
            "FALLBACK_HISTORY": "false",
            "REFRESH": "true",
            "WATCH": "true",
            "CYCLE_DELAY_SECONDS": "15",
            "MAX_CYCLES": "3",
            "ALLOW_INPUT_CHANGE": "true",
            "REDACT": "phone, url",
            "RETENTION_DAYS": "7",
        }
        with patch.dict(os.environ, env, clear=True), patch("collection.config.load_dotenv"):
            settings = Settings.from_environment()
        self.assertEqual(settings.users_file, (BASE_DIR / "input/users.txt").resolve())
        self.assertFalse(settings.fallback)
        self.assertTrue(settings.refresh)
        self.assertTrue(settings.watch)
        self.assertEqual(settings.cycle_delay, 15)
        self.assertEqual(settings.max_cycles, 3)
        self.assertTrue(settings.allow_input_change)
        self.assertEqual(settings.redact, ("phone", "url"))
        self.assertEqual(settings.retention_days, 7)

    def test_token_is_saved_and_loaded_for_this_phase_only(self):
        with tempfile.TemporaryDirectory() as directory:
            token_path = Path(directory) / ".bale_token"
            with patch("collection.config.TOKEN_FILE", token_path), \
                    patch("collection.config.load_dotenv"), \
                    patch.dict(os.environ, {}, clear=True):
                save_token("header.payload.signature")
                self.assertEqual(load_token(), "header.payload.signature")
                self.assertEqual(token_path.read_text(encoding="utf-8"), "header.payload.signature")
                with self.assertRaises(ValueError):
                    save_token("bad\ntoken")


if __name__ == "__main__":
    unittest.main()
