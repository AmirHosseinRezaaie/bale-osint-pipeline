import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from common_groups.config import BASE_DIR, ENV_FILE, TOKEN_FILE, load_dotenv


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


if __name__ == "__main__":
    unittest.main()
