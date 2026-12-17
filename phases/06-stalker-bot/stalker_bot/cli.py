"""Command-line entry point for the Stalker bot."""
from __future__ import annotations

import argparse
import sys

from .api import BaleBotAPI, BotAPIError
from .assets import AssetError, asset_for_text, load_assets
from .config import Settings
from .handlers import BotHandlers
from .logging_setup import configure_logging
from .runner import BotRunner
from .sticker_vault import StickerVault


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="stalker_bot",
        description="Bale Stalker bot — GIF/menu test stage.",
    )
    parser.add_argument("--check", action="store_true", help="Verify the bot token with getMe")
    parser.add_argument("--list-assets", action="store_true", help="List the five GIF assets")
    parser.add_argument("--send", nargs=2, metavar=("CHAT_ID", "ASSET"),
                        help="Send one GIF to a chat and exit (e.g. 12345 success)")
    parser.add_argument("--send-sticker", nargs=2, metavar=("CHAT_ID", "ASSET"),
                        help="Send one sticker to a chat and exit (e.g. 12345 success)")
    parser.add_argument("--max-updates", type=int, default=0,
                        help="Stop after N updates (0 = forever)")
    parser.add_argument("--verbose", action="store_true", help="Enable DEBUG logging")
    return parser


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    args = build_parser().parse_args(argv)
    try:
        settings = Settings.from_environment(require_token=not args.list_assets)
        logger = configure_logging(
            settings.log_file,
            "DEBUG" if args.verbose else settings.log_level,
            settings.log_max_bytes,
            settings.log_backup_count,
        )
        assets = load_assets(settings.assets_dir)

        if args.list_assets:
            for asset in assets.values():
                size = asset.gif.stat().st_size if asset.gif.is_file() else 0
                sticker_size = asset.sticker.stat().st_size if asset.sticker else 0
                print(f"{asset.label:<18} key={asset.key:<12} gif={size} bytes "
                      f"png={sticker_size} bytes")
            return 0

        api = BaleBotAPI(settings)

        if args.check:
            me = api.get_me()
            username = str(me.get("username") or "").strip()
            print(f"Bot is reachable: @{username}" if username else "Bot is reachable.")
            return 0

        if args.send:
            chat_id, wanted = args.send
            asset = asset_for_text(assets, wanted)
            if asset is None:
                print(f"Unknown asset: {wanted}. Use --list-assets.", file=sys.stderr)
                return 1
            api.send_gif(
                chat_id, asset.gif, webm=asset.webm,
                caption=f"{asset.emoji} {asset.label}\n{asset.caption}",
            )
            print(f"Sent {asset.label} to {chat_id}.")
            return 0

        if args.send_sticker:
            chat_id, wanted = args.send_sticker
            asset = asset_for_text(assets, wanted)
            if asset is None or asset.sticker is None:
                print(f"Unknown sticker asset: {wanted}. Use --list-assets.", file=sys.stderr)
                return 1
            vault = StickerVault(settings.state_dir / "sticker_ids.json")
            file_id = vault.get(asset.key)
            if not file_id:
                print("No saved file_id for this sticker. Send it to the bot once and assign it.",
                      file=sys.stderr)
                return 2
            api.send_sticker(chat_id, file_id)
            print(f"Sent saved sticker {asset.label} to {chat_id}.")
            return 0

        vault = StickerVault(settings.state_dir / "sticker_ids.json")
        handlers = BotHandlers(api, assets, logger, vault=vault)
        runner = BotRunner(api, handlers, logger, poll_timeout=settings.poll_timeout)
        logger.info("Stalker bot started; assets=%d", len(assets))
        runner.run_forever(max_updates=max(0, args.max_updates))
        return 0
    except KeyboardInterrupt:
        print("Stalker bot interrupted by user.", file=sys.stderr)
        return 130
    except (ValueError, AssetError, BotAPIError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    except Exception as exc:  # noqa: BLE001 - CLI boundary
        print(f"ERROR: Unexpected failure ({type(exc).__name__}).", file=sys.stderr)
        return 1
