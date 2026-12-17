import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from stalker_bot.assets import AssetError, asset_for_text, load_assets
from stalker_bot.config import ASSETS_DIR


class AssetTests(unittest.TestCase):
    def test_five_assets_load_in_order(self):
        assets = load_assets(ASSETS_DIR)
        self.assertEqual(list(assets), ["welcome", "search", "surprise", "success", "not_enough"])
        self.assertEqual(assets["welcome"].label, "1-Wellcome")
        self.assertEqual(assets["not_enough"].label, "5-Not Enough")
        for asset in assets.values():
            self.assertTrue(asset.gif.is_file(), asset.gif)
            self.assertIsNotNone(asset.webm)
            self.assertTrue(asset.webm.is_file(), asset.webm)
            self.assertIsNotNone(asset.sticker)
            self.assertTrue(asset.sticker.is_file(), asset.sticker)

    def test_text_matching_supports_labels_keys_and_numbers(self):
        assets = load_assets(ASSETS_DIR)
        for text in ("4-Success", "success", "4", "✅ 4-Success"):
            with self.subTest(text=text):
                self.assertEqual(asset_for_text(assets, text).key, "success")
        self.assertIsNone(asset_for_text(assets, "unknown"))

    def test_missing_asset_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            with self.assertRaises(AssetError):
                load_assets(Path(temp))


if __name__ == "__main__":
    unittest.main()
