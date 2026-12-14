import asyncio
import logging
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from common_groups.cli import _run_batch
from common_groups.config import Settings


class FakeClient:
    connected = 0
    closed = 0

    def __init__(self, token):
        self.token = token

    async def connect(self):
        type(self).connected += 1

    async def close(self):
        type(self).closed += 1


class CliBatchTests(unittest.TestCase):
    def test_batch_refuses_checkpoint_path_over_input_file(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            input_file = root / "users.txt"
            input_file.write_text("sample_a\n", encoding="utf-8")
            settings = Settings(input_file=input_file, checkpoint_file=input_file)
            logger = logging.getLogger(f"cli-batch-path-test-{id(self)}")
            logger.addHandler(logging.NullHandler())
            with self.assertRaisesRegex(Exception, "checkpoint"):
                asyncio.run(_run_batch(
                    input_file, input_file, "test-token", settings, logger,
                    reset_checkpoint=False, timeout_override=None,
                ))

    def test_batch_cli_path_writes_checkpoint_and_skips_resolved_on_resume(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            input_file = root / "users.txt"
            input_file.write_text("sample_a\nsample_b\n", encoding="utf-8")
            checkpoint_file = root / "output" / "state.json"
            settings = Settings(input_file=input_file, checkpoint_file=checkpoint_file, request_delay=0)
            logger = logging.getLogger(f"cli-batch-test-{id(self)}")
            logger.addHandler(logging.NullHandler())
            FakeClient.connected = 0
            FakeClient.closed = 0

            async def fake_lookup(client, username, timeout):
                return {"target": f"@{username}", "count": 0, "groups": []}

            fake_bale = SimpleNamespace(BaleClient=FakeClient)
            with patch.dict(sys.modules, {"bale": fake_bale}), patch(
                "common_groups.batch.find_common_groups", side_effect=fake_lookup
            ):
                summary, path, outputs = asyncio.run(_run_batch(
                    input_file, checkpoint_file, "test-token", settings, logger,
                    reset_checkpoint=False, timeout_override=None,
                ))
                self.assertEqual(summary["success"], 2)
                self.assertTrue(path.is_file())
                self.assertTrue(outputs["results"].is_file())
                self.assertTrue(outputs["rejected_with_reasons"].is_file())
                self.assertTrue(outputs["rejected_retry"].is_file())
                first_connection_count = FakeClient.connected
                summary_again, _, _ = asyncio.run(_run_batch(
                    input_file, checkpoint_file, "test-token", settings, logger,
                    reset_checkpoint=False, timeout_override=None,
                ))

            self.assertEqual(summary_again["success"], 2)
            self.assertEqual(FakeClient.connected, first_connection_count)
            self.assertEqual(FakeClient.closed, 1)


if __name__ == "__main__":
    unittest.main()
