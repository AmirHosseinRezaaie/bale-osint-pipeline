import logging
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from common_groups.logging_setup import configure_logging


class LoggingSetupTests(unittest.TestCase):
    def test_important_events_are_persisted_in_english(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "logs" / "module.log"
            logger = configure_logging(path)
            logger.info("Batch started; total=%d", 3)
            for handler in logger.handlers:
                handler.flush()
            content = path.read_text(encoding="utf-8")
            self.assertIn("INFO", content)
            self.assertIn("Batch started; total=3", content)
            for handler in logger.handlers:
                handler.close()
            logger.handlers.clear()


if __name__ == "__main__":
    unittest.main()
