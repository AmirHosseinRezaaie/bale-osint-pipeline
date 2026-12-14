import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from common_groups.config import BASE_DIR, ENV_FILE, TOKEN_FILE, Settings, load_dotenv


class ConfigTests(unittest.TestCase):
    def test_credentials_are_scoped_to_phase_two(self):
        self.assertEqual(BASE_DIR.name, "02-common-groups")
        self.assertEqual(ENV_FILE.parent, BASE_DIR)
        self.assertEqual(TOKEN_FILE.parent, BASE_DIR)

    def test_dotenv_does_not_override_existing_environment(self):
        with tempfile.TemporaryDirectory() as directory:
            env_file = Path(directory) / ".env"
            env_file.write_text("BALE_TOKEN=test\nLOG_LEVEL=DEBUG\n", encoding="utf-8")
            with patch.dict(os.environ, {"BALE_TOKEN": "process-token"}, clear=False):
                load_dotenv(env_file)
                self.assertEqual(os.environ["BALE_TOKEN"], "process-token")
                self.assertEqual(os.environ["LOG_LEVEL"], "DEBUG")

    def test_batch_settings_are_loaded_from_environment(self):
        values = {
            "INPUT_FILE": "input/list.csv",
            "INPUT_FORMAT": "auto",
            "INPUT_COLUMN": "handle",
            "INPUT_SHEET": "Targets",
            "INPUT_HAS_HEADER": "false",
            "CHECKPOINT_FILE": "output/progress.json",
            "RESUME": "false",
            "REQUEST_DELAY_SECONDS": "0.5",
            "MAX_RETRIES": "4",
            "RETRY_BACKOFF_SECONDS": "3",
        }
        with patch.dict(os.environ, values, clear=False):
            settings = Settings.from_environment()
        self.assertEqual(settings.input_file, (BASE_DIR / "input/list.csv").resolve())
        self.assertEqual(settings.input_column, "handle")
        self.assertEqual(settings.input_sheet, "Targets")
        self.assertFalse(settings.input_has_header)
        self.assertFalse(settings.resume)
        self.assertEqual(settings.request_delay, 0.5)
        self.assertEqual(settings.max_retries, 4)
        self.assertEqual(settings.retry_backoff, 3)

    def test_invalid_boolean_environment_setting_is_rejected(self):
        with patch.dict(os.environ, {"INPUT_HAS_HEADER": "sometimes"}, clear=False):
            with self.assertRaisesRegex(ValueError, "INPUT_HAS_HEADER"):
                Settings.from_environment()


if __name__ == "__main__":
    unittest.main()
