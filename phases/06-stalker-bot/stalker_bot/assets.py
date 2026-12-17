"""Asset registry for the five bot GIFs and the design references."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

ASSET_ORDER = ("welcome", "search", "surprise", "success", "not_enough")


class AssetError(RuntimeError):
    """A required GIF/WEBM asset is missing."""


@dataclass(frozen=True)
class GifAsset:
    key: str
    label: str
    emoji: str
    caption: str
    gif: Path
    webm: Path | None = None
    sticker: Path | None = None

    def exists(self) -> bool:
        return self.gif.is_file()


# Labels deliberately keep the names from the user's design (including "Wellcome").
_ASSET_SPECS = (
    ("welcome", "1-Wellcome", "👋", "خوش آمدی! به استاکربات خوش آمدی."),
    ("search", "2-Search", "🔎", "در حال جست‌وجوی اطلاعات…"),
    ("surprise", "3-Surprise", "😮", "استاک متوقف شد؛ نتیجه‌ای برای نمایش نیست."),
    ("success", "4-Success", "✅", "استاک با موفقیت انجام شد!"),
    ("not_enough", "5-Not Enough", "🪙", "سکه یا امکانات کافی برای این درخواست نیست."),
)


def load_assets(assets_dir: Path) -> dict[str, GifAsset]:
    """Return the five assets in a stable order, validating required files."""
    assets: dict[str, GifAsset] = {}
    sticker_dir = assets_dir / "stickers"
    for key, label, emoji, caption in _ASSET_SPECS:
        stem = key.replace("_", "-")
        gif = sticker_dir / f"{stem}.gif"
        webm = sticker_dir / f"{stem}.webm"
        sticker = sticker_dir / f"{stem}.png"
        asset = GifAsset(
            key=key, label=label, emoji=emoji, caption=caption,
            gif=gif, webm=webm if webm.is_file() else None,
            sticker=sticker if sticker.is_file() else None,
        )
        if not asset.exists():
            raise AssetError(f"Missing GIF asset: {gif}")
        assets[key] = asset
    return assets


def asset_for_text(assets: dict[str, GifAsset], text: str) -> GifAsset | None:
    """Match a menu label, key, numeric prefix or bare number to an asset."""
    value = (text or "").strip().casefold()
    if not value:
        return None
    for asset in assets.values():
        candidates = {
            asset.key.casefold(),
            asset.label.casefold(),
            f"{asset.emoji} {asset.label}".casefold(),
            asset.label.split("-", 1)[0].strip().casefold(),
        }
        if value in candidates:
            return asset
    return None
