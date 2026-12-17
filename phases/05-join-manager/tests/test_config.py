import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from join_manager.config import BASE_DIR, DEFAULT_PLAN_FILE, Settings


class ConfigTests(unittest.TestCase):
    def test_defaults_are_local_and_safe(self):
        settings = Settings()
        self.assertEqual(settings.max_workers, 8)
        self.assertEqual(settings.max_retries, 2)
        self.assertFalse(settings.watch)
        self.assertFalse(settings.dry_run)
        self.assertEqual(settings.tokens_dir, BASE_DIR / "sessions")
        self.assertEqual(DEFAULT_PLAN_FILE.parent.parent.name, "04-dispatcher")

    def test_environment_values_are_loaded(self):
        env = {
            "PLAN_FILE": "input/plan.json",
            "SESSIONS_FILE": "input/sessions.json",
            "TOKENS_DIR": "sessions",
            "CHECKPOINT_FILE": "output/cp.json",
            "PROGRESS_FILE": "output/p.json",
            "RESULTS_FILE": "output/r.jsonl",
            "FAILED_CSV": "output/f.csv",
            "MAX_WORKERS": "4",
            "REQUEST_DELAY_SECONDS": "0.5",
            "RPC_TIMEOUT": "10",
            "MAX_RETRIES": "1",
            "RETRY_BACKOFF_SECONDS": "2",
            "WATCH": "true",
            "CYCLE_DELAY_SECONDS": "15",
            "MAX_CYCLES": "3",
            "DRY_RUN": "true",
            "LOG_LEVEL": "DEBUG",
        }
        with patch.dict(os.environ, env, clear=True), patch("join_manager.config.load_dotenv"):
            settings = Settings.from_environment()
        self.assertEqual(settings.max_workers, 4)
        self.assertEqual(settings.request_delay, 0.5)
        self.assertEqual(settings.rpc_timeout, 10)
        self.assertEqual(settings.max_retries, 1)
        self.assertTrue(settings.watch)
        self.assertEqual(settings.cycle_delay, 15)
        self.assertEqual(settings.max_cycles, 3)
        self.assertTrue(settings.dry_run)
        self.assertEqual(settings.plan_file, (BASE_DIR / "input/plan.json").resolve())
        self.assertEqual(settings.tokens_dir, (BASE_DIR / "sessions").resolve())

    def test_invalid_values_are_rejected(self):
        cases = [
            ("MAX_WORKERS", "0"),
            ("REQUEST_DELAY_SECONDS", "-1"),
            ("RPC_TIMEOUT", "0"),
            ("MAX_RETRIES", "-1"),
            ("RETRY_BACKOFF_SECONDS", "-1"),
            ("CYCLE_DELAY_SECONDS", "-1"),
            ("MAX_CYCLES", "-1"),
            ("DRY_RUN", "maybe"),
            ("LOG_LEVEL", "TRACE"),
        ]
        for key, value in cases:
            with self.subTest(key=key, value=value):
                with patch.dict(os.environ, {key: value}, clear=True), \
                        patch("join_manager.config.load_dotenv"):
                    with self.assertRaises(ValueError):
                        Settings.from_environment()


if __name__ == "__main__":
    unittest.main()
