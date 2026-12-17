import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from stalker_bot.sticker_vault import StickerVault


class StickerVaultTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / "state" / "stickers.json"

    def tearDown(self):
        self.temp.cleanup()

    def test_capture_assign_and_reload(self):
        vault = StickerVault(self.path)
        vault.capture("file-1", unique_id="u1", emoji="✅")
        self.assertEqual(vault.pending_count(), 1)
        self.assertTrue(vault.assign("success"))
        self.assertEqual(vault.get("success"), "file-1")
        self.assertEqual(vault.pending_count(), 0)

        reopened = StickerVault(self.path)
        self.assertEqual(reopened.get("success"), "file-1")
        self.assertTrue(reopened.has("success"))
        self.assertIsNone(reopened.get("welcome"))

    def test_assign_without_pending_returns_false(self):
        vault = StickerVault(self.path)
        self.assertFalse(vault.assign("welcome"))

    def test_latest_pending_is_assigned(self):
        vault = StickerVault(self.path)
        vault.capture("old")
        vault.capture("new")
        self.assertTrue(vault.assign("search"))
        self.assertEqual(vault.get("search"), "new")

    def test_corrupt_state_does_not_crash(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text("{broken", encoding="utf-8")
        vault = StickerVault(self.path)
        self.assertEqual(vault.state_keys(), [])
        vault.capture("file-1")
        self.assertEqual(vault.latest_pending()["file_id"], "file-1")


if __name__ == "__main__":
    unittest.main()
