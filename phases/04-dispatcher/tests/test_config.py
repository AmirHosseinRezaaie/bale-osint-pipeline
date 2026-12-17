import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from dispatcher.config import BASE_DIR, DEFAULT_GROUPS_FILE, DEFAULT_SESSIONS_FILE, Settings


class ConfigTests(unittest.TestCase):
    def test_defaults_are_local_and_conservative(self):
        settings = Settings()
        self.assertEqual(settings.max_groups_per_session, 500)
        self.assertEqual(settings.reserved_slots, 0)
        self.assertEqual(settings.strategy, "balanced")
        self.assertFalse(settings.allow_overflow)
        self.assertEqual(settings.plan_file.parent, BASE_DIR / "output")
        self.assertEqual(settings.log_file.parent, BASE_DIR / "logs")
        self.assertEqual(DEFAULT_GROUPS_FILE.parent.parent.name, "02-common-groups")
        self.assertTrue(str(DEFAULT_SESSIONS_FILE).endswith("input\\sessions.json")
                        or str(DEFAULT_SESSIONS_FILE).endswith("input/sessions.json"))

    def test_environment_values_are_loaded(self):
        env = {
            "GROUPS_FILE": "input/groups.csv",
            "SESSIONS_FILE": "input/sessions.json",
            "PLAN_FILE": "output/plan.json",
            "OUTPUT_DIR": "out",
            "MAX_GROUPS_PER_SESSION": "250",
            "RESERVED_SLOTS": "5",
            "DISPATCH_STRATEGY": "round_robin",
            "ALLOW_OVERFLOW": "true",
            "LOG_LEVEL": "DEBUG",
        }
        with patch.dict(os.environ, env, clear=True), patch("dispatcher.config.load_dotenv"):
            settings = Settings.from_environment()
        self.assertEqual(settings.max_groups_per_session, 250)
        self.assertEqual(settings.reserved_slots, 5)
        self.assertEqual(settings.strategy, "round_robin")
        self.assertTrue(settings.allow_overflow)
        self.assertEqual(settings.log_level, "DEBUG")
        self.assertEqual(settings.groups_file, (BASE_DIR / "input/groups.csv").resolve())
        self.assertEqual(settings.output_dir, (BASE_DIR / "out").resolve())
        self.assertEqual(settings.plan_file, (BASE_DIR / "output/plan.json").resolve())

    def test_invalid_values_are_rejected(self):
        cases = [
            ("MAX_GROUPS_PER_SESSION", "0"),
            ("MAX_GROUPS_PER_SESSION", "abc"),
            ("RESERVED_SLOTS", "-1"),
            ("RESERVED_SLOTS", "500"),
            ("DISPATCH_STRATEGY", "random"),
            ("LOG_LEVEL", "TRACE"),
            ("ALLOW_OVERFLOW", "maybe"),
        ]
        for key, value in cases:
            with self.subTest(key=key, value=value):
                with patch.dict(os.environ, {key: value}, clear=True), \
                        patch("dispatcher.config.load_dotenv"):
                    with self.assertRaises(ValueError):
                        Settings.from_environment()


if __name__ == "__main__":
    unittest.main()
