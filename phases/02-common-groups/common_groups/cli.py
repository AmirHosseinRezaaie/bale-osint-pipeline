"""Command-line interface for Phase 02."""
from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import sys
import uuid
from pathlib import Path
from typing import Any

from .auth import login
from .config import Settings, load_token
from .logging_setup import configure_logging
from .service import CommonGroupsError, find_common_groups


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="common-groups",
        description="نمایش گروه‌هایی که بله در پروفایل به‌عنوان گروه مشترک نشان می‌دهد.",
    )
    parser.add_argument("username", nargs="?", help="شناسهٔ بله، مانند @example_user")
    parser.add_argument("--login", action="store_true", help="ورود مستقل به حساب بله")
    parser.add_argument("--phone", help="شمارهٔ بین‌المللی برای ورود")
    parser.add_argument("--no-save", action="store_true", help="توکن ورود فقط در حافظه بماند")
    parser.add_argument("--timeout", type=float, help="مهلت هر درخواست RPC بر حسب ثانیه")
    parser.add_argument("--json-out", help="ذخیرهٔ نتیجه در فایل JSON (حاوی دادهٔ حساس حساب)")
    parser.add_argument("--verbose", action="store_true", help="فعال‌کردن لاگ DEBUG")
    return parser


def _print_result(result: dict[str, Any]) -> None:
    print(f"Target: {result['target']}")
    print(f"Mutual groups: {result['count']}")
    if not result["groups"]:
        print("No mutual groups were returned by Bale.")
        return
    for index, group in enumerate(result["groups"], 1):
        title = group["title"] or f"(untitled group {group['group_id']})"
        print(f"{index}. {title}  [id={group['group_id']}]")


def _write_json(path_value: str, result: dict[str, Any]) -> Path:
    path = Path(path_value).expanduser()
    if not path.is_absolute():
        path = Path(__file__).resolve().parents[1] / path
    path = path.resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
    return path


async def _lookup(username: str, token: str, timeout: float, logger: logging.Logger) -> dict[str, Any]:
    from bale import BaleClient

    client = BaleClient(token)
    try:
        logger.info("Connecting to Bale")
        await client.connect()
        logger.info("Bale connection established")
        result = await find_common_groups(client, username, timeout=timeout)
        logger.info("Mutual-groups lookup completed; group_count=%d", result["count"])
        return result
    finally:
        await client.close()


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    args = build_parser().parse_args(argv)
    token: str | None = None
    try:
        settings = Settings.from_environment()
        level = "DEBUG" if args.verbose else settings.log_level
        logger = configure_logging(
            settings.log_file, level, settings.log_max_bytes, settings.log_backup_count
        )
        run_id = uuid.uuid4().hex[:10]
        logger.info("Run started; run_id=%s", run_id)

        token = None
        if args.login:
            token = login(args.phone, save=not args.no_save)
            logger.info("Independent Bale login completed; token_saved=%s", not args.no_save)
        if not args.username:
            if args.login:
                logger.info("Login-only operation completed; run_id=%s", run_id)
                print("ورود موفق بود. توکن فقط در همین فاز ذخیره شد." if not args.no_save else "ورود موفق بود؛ توکن ذخیره نشد.")
                return 0
            raise CommonGroupsError("یک شناسهٔ بله وارد کنید یا از --login استفاده کنید.")

        token = token or load_token()
        if not token:
            raise CommonGroupsError("توکن فاز دوم پیدا نشد؛ ابتدا python -m common_groups --login را اجرا کنید.")
        timeout = args.timeout if args.timeout is not None else settings.rpc_timeout
        if timeout <= 0:
            raise CommonGroupsError("timeout باید بزرگ‌تر از صفر باشد.")

        result = asyncio.run(_lookup(args.username, token, timeout, logger))
        _print_result(result)
        if args.json_out:
            output = _write_json(args.json_out, result)
            logger.info("JSON result saved; path=%s", output.name)
            print(f"JSON saved: {output}")
        logger.info("Run completed; run_id=%s", run_id)
        return 0
    except KeyboardInterrupt:
        print("اجرا توسط کاربر متوقف شد.", file=sys.stderr)
        return 130
    except Exception as exc:  # noqa: BLE001 - CLI boundary intentionally redacts RPC details
        logger = logging.getLogger("bale_common_groups")
        if logger.handlers:
            logger.error("Run failed; error_type=%s", type(exc).__name__)
        if isinstance(exc, (CommonGroupsError, ValueError)):
            message = str(exc)
        else:
            message = f"خطای غیرمنتظره ({type(exc).__name__}). جزئیات حساس عمداً نمایش داده نشد."
        print(f"ERROR: {message}", file=sys.stderr)
        return 1
