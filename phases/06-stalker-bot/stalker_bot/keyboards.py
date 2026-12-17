"""Inline keyboards for the Stalker bot."""
from __future__ import annotations

from typing import Any

from .assets import GifAsset


def main_menu(assets: dict[str, GifAsset]) -> dict[str, Any]:
    """Two-column test menu for the five GIF states."""
    order = list(assets.values())

    def button(asset: GifAsset) -> dict[str, str]:
        return {"text": f"{asset.emoji} {asset.label}", "callback_data": f"gif:{asset.key}"}

    rows: list[list[dict[str, str]]] = []
    for index in range(0, len(order), 2):
        rows.append([button(asset) for asset in order[index:index + 2]])
    return {"inline_keyboard": rows}


def menu_for_asset(asset: GifAsset) -> dict[str, Any]:
    return {
        "inline_keyboard": [
            [{"text": "🔙 بازگشت به منوی تست", "callback_data": "menu:main"}],
        ]
    }
