import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from stalker_bot.assets import load_assets
from stalker_bot.config import ASSETS_DIR
from stalker_bot.keyboards import (
    assignment_menu,
    main_menu,
    menu_for_asset,
)


class KeyboardTests(unittest.TestCase):
    def setUp(self):
        self.assets = load_assets(ASSETS_DIR)

    def test_main_menu_has_every_gif_button(self):
        menu = main_menu(self.assets)
        buttons = [button for row in menu["inline_keyboard"] for button in row]
        self.assertEqual(len(buttons), 10)
        self.assertEqual([button["callback_data"] for button in buttons[:5]], [
            "gif:welcome", "gif:search", "gif:surprise", "gif:success", "gif:not_enough",
        ])
        self.assertEqual([button["callback_data"] for button in buttons[5:]], [
            "sticker:welcome", "sticker:search", "sticker:surprise",
            "sticker:success", "sticker:not_enough",
        ])
        self.assertTrue(all(button["text"] for button in buttons))

    def test_menu_has_two_columns(self):
        rows = main_menu(self.assets)["inline_keyboard"]
        self.assertEqual([len(row) for row in rows], [2, 2, 1, 2, 2, 1])

    def test_asset_menu_has_back_button(self):
        menu = menu_for_asset(self.assets["success"])
        self.assertEqual(menu["inline_keyboard"][0][0]["callback_data"], "menu:main")

    def test_assignment_menu(self):
        assignments = [
            button["callback_data"]
            for row in assignment_menu(self.assets)["inline_keyboard"]
            for button in row
        ]
        self.assertEqual(assignments[:2], ["assign:welcome", "assign:search"])


if __name__ == "__main__":
    unittest.main()
