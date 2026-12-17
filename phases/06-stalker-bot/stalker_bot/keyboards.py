"""Inline keyboards for the Stalker bot."""
from __future__ import annotations

from typing import Any

from .assets import GifAsset


def main_menu(assets: dict[str, GifAsset]) -> dict[str, Any]:
    """Two-column test menu for the five GIF states and five sticker states."""
    order = list(assets.values())

    def gif_button(asset: GifAsset) -> dict[str, str]:
        return {"text": f"{asset.emoji} {asset.label}", "callback_data": f"gif:{asset.key}"}

    def sticker_button(asset: GifAsset) -> dict[str, str]:
        return {"text": f"🎨 {asset.label}", "callback_data": f"sticker:{asset.key}"}

    rows: list[list[dict[str, str]]] = []
    for index in range(0, len(order), 2):
        rows.append([gif_button(asset) for asset in order[index:index + 2]])
    for index in range(0, len(order), 2):
        rows.append([sticker_button(asset) for asset in order[index:index + 2]])
    return {"inline_keyboard": rows}


def menu_for_asset(asset: GifAsset) -> dict[str, Any]:
    return {
        "inline_keyboard": [
            [{"text": "🔙 بازگشت به منوی تست", "callback_data": "menu:main"}],
        ]
    }


def assignment_menu(assets: dict[str, GifAsset]) -> dict[str, Any]:
    order = list(assets.values())
    rows: list[list[dict[str, str]]] = []
    for index in range(0, len(order), 2):
        rows.append([
            {"text": f"{asset.emoji} {asset.label}",
             "callback_data": f"assign:{asset.key}"}
            for asset in order[index:index + 2]
        ])
    return {"inline_keyboard": rows}
