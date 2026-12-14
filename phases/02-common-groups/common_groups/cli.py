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
from .batch import process_batch
from .checkpoint import Checkpoint, CheckpointError, CheckpointLock
from .config import ENV_FILE, TOKEN_FILE, Settings, load_token
from .exports import write_batch_outputs
from .input_loader import InputFileError, load_input_file
from .logging_setup import configure_logging
from .service import CommonGroupsError, find_common_groups


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="common-groups",
        description="Find profile mutual groups and export batch results.",
    )
    parser.add_argument("username", nargs="?", help="Bale username for a single lookup")
    parser.add_argument("--input", help="Input file; defaults to INPUT_FILE in .env")
    parser.add_argument("--login", action="store_true", help="Sign in to the Phase 2 Bale account")
    parser.add_argument("--phone", help="International phone number for sign-in")
    parser.add_argument("--no-save", action="store_true", help="Keep the login token in memory only")
    parser.add_argument("--timeout", type=float, help="RPC timeout in seconds")
    parser.add_argument("--json-out", help="Save a single-user result as JSON")
    parser.add_argument("--reset-checkpoint", action="store_true", help="Start a new batch and replace its checkpoint")
    parser.add_argument("--verbose", action="store_true", help="Enable DEBUG logging")
    return parser


def _print_result(result: dict[str, Any]) -> None:
    print(f"Target: {result['target']}")
    print(f"Mutual groups: {result['count']}")
    if not result["groups"]:
        print("No mutual groups were returned by Bale.")
        return
    for index, group in enumerate(result["groups"], 1):
        title = group["title"] or f"(untitled group {group['group_id']})"
        print(f"{index}. {title}")
        print(f"   ID: {group['group_id']}")
        if group.get("access_hash") is not None:
            print(f"   Peer access hash: {group['access_hash']}")
        if group.get("username"):
            print(f"   Username: @{group['username']}")
        if group.get("public_link"):
            print(f"   Public link: {group['public_link']}")
        for key, label in (
            ("is_member", "Account is member"), ("members_count", "Members"),
            ("group_type", "Group type"), ("owner_uid", "Owner ID"),
            ("is_hidden", "Hidden"), ("can_send_message", "Can send messages"),
            ("is_suspended", "Suspended"), ("discussion_group_enabled", "Discussion group"),
            ("linked_group_id", "Linked group ID"),
        ):
            value = group.get(key)
            if value is not None:
                print(f"   {label}: {value}")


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


async def _run_batch(
    input_file: Path,
    checkpoint_path: Path,
    token: str,
    settings: Settings,
    logger: logging.Logger,
    *,
    reset_checkpoint: bool,
    timeout_override: float | None,
) -> tuple[dict[str, int], Path, dict[str, Path]]:
    input_file = input_file.expanduser().resolve()
    checkpoint_path = checkpoint_path.expanduser().resolve()
    protected_paths = {ENV_FILE.resolve(), TOKEN_FILE.resolve(), settings.log_file.resolve()}
    if input_file in protected_paths:
        raise InputFileError("Input path must not overwrite the environment, token or log file.")
    if checkpoint_path == input_file or checkpoint_path in protected_paths:
        raise CommonGroupsError("checkpoint path must not overwrite the input, environment, token or log file.")
    loaded = load_input_file(
        input_file,
        settings.input_format,
        settings.input_column,
        settings.input_sheet,
        settings.input_has_header,
    )
    if not loaded.records:
        raise InputFileError("Input contains no usernames to process.")
    export_paths = {
        (checkpoint_path.parent / "common_groups.json").resolve(),
        (checkpoint_path.parent / "rejected_with_reasons.csv").resolve(),
        (checkpoint_path.parent / f"rejected_retry.{loaded.format}").resolve(),
    }
    if checkpoint_path in export_paths or input_file in export_paths:
        raise CommonGroupsError("Input and checkpoint paths must not overlap batch export files.")
    if export_paths & protected_paths:
        raise CommonGroupsError("Batch export paths must not overwrite the environment, token or log file.")
    logger.info(
        "Input loaded; file=%s format=%s rows=%d fingerprint=%s",
        loaded.path.name, loaded.format, len(loaded.records), loaded.sha256[:12],
    )
    timeout = timeout_override if timeout_override is not None else settings.rpc_timeout
    if timeout <= 0:
        raise CommonGroupsError("Timeout must be greater than zero.")

    with CheckpointLock(checkpoint_path):
        checkpoint = Checkpoint.open(
            checkpoint_path,
            loaded,
            resume=settings.resume and not reset_checkpoint,
        )
        logger.info(
            "Checkpoint ready; path=%s resume=%s total=%d summary=%s",
            checkpoint_path.name, settings.resume and not reset_checkpoint,
            len(checkpoint.payload["records"]), checkpoint.summary(),
        )
        if checkpoint.pending_indices():
            from bale import BaleClient

            client = BaleClient(token)
            try:
                logger.info("Connecting to Bale for batch processing")
                await client.connect()
                logger.info("Bale connection established")
                summary = await process_batch(
                    client,
                    checkpoint,
                    logger,
                    timeout=timeout,
                    request_delay=settings.request_delay,
                    max_retries=settings.max_retries,
                    retry_backoff=settings.retry_backoff,
                )
            finally:
                await client.close()
        else:
            summary = checkpoint.summary()
            logger.info("No pending targets; checkpoint is already resolved")
        output_paths = write_batch_outputs(
            loaded, checkpoint, checkpoint_path.parent,
            has_header=settings.input_has_header, sheet_name=settings.input_sheet,
        )
        logger.info("Batch exports saved; results=%s rejected=%s retry_input=%s",
                    output_paths["results"].name, output_paths["rejected_with_reasons"].name,
                    output_paths["rejected_retry"].name)
        return summary, checkpoint_path, output_paths


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    args = build_parser().parse_args(argv)
    token: str | None = None
    try:
        if args.username and args.input:
            raise CommonGroupsError("Use either a single username or --input, not both.")
        if args.username and args.reset_checkpoint:
            raise CommonGroupsError("--reset-checkpoint is available only in batch mode.")
        if args.phone and not args.login:
            raise CommonGroupsError("--phone requires --login.")
        if args.no_save and not args.login:
            raise CommonGroupsError("--no-save requires --login.")
        if not args.username and args.json_out:
            raise CommonGroupsError("--json-out is only available for single-user mode; batch results are exported automatically.")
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
        if not args.username and args.login and not args.input and not args.reset_checkpoint:
            if args.login:
                logger.info("Login-only operation completed; run_id=%s", run_id)
                print("Login successful. Token saved for this phase." if not args.no_save else "Login successful. Token was not saved.")
                return 0
        token = token or load_token()
        if not token:
            raise CommonGroupsError("Phase 2 token not found. Run: python -m common_groups --login")
        if args.username:
            timeout = args.timeout if args.timeout is not None else settings.rpc_timeout
            if timeout <= 0:
                raise CommonGroupsError("Timeout must be greater than zero.")
            result = asyncio.run(_lookup(args.username, token, timeout, logger))
            _print_result(result)
            if args.json_out:
                output = _write_json(args.json_out, result)
                logger.info("JSON result saved; path=%s", output.name)
                print(f"JSON saved: {output}")
        else:
            input_path = Path(args.input).expanduser() if args.input else settings.input_file
            if not input_path.is_absolute():
                input_path = Path(__file__).resolve().parents[1] / input_path
            summary, checkpoint_path, output_paths = asyncio.run(
                _run_batch(
                    input_path,
                    settings.checkpoint_file,
                    token,
                    settings,
                    logger,
                    reset_checkpoint=args.reset_checkpoint,
                    timeout_override=args.timeout,
                )
            )
            print("Batch summary:")
            for status in ("success", "rejected", "duplicate", "failed", "pending", "in_progress"):
                print(f"  {status}: {summary.get(status, 0)}")
            print(f"Checkpoint: {checkpoint_path}")
            print(f"Results: {output_paths['results']}")
            print(f"Rejected (with reasons): {output_paths['rejected_with_reasons']}")
            print(f"Rejected (retry input): {output_paths['rejected_retry']}")
            if summary.get("failed", 0) or summary.get("pending", 0) or summary.get("in_progress", 0):
                logger.warning("Batch incomplete; inspect checkpoint and rerun to resume")
                return 2
        logger.info("Run completed; run_id=%s", run_id)
        return 0
    except KeyboardInterrupt:
        print("Run interrupted by user.", file=sys.stderr)
        return 130
    except Exception as exc:  # noqa: BLE001 - CLI boundary intentionally redacts RPC details
        logger = logging.getLogger("bale_common_groups")
        if logger.handlers:
            logger.error("Run failed; error_type=%s", type(exc).__name__)
        if isinstance(exc, (CommonGroupsError, CheckpointError, InputFileError, ValueError)):
            message = str(exc)
        else:
            message = f"Unexpected error ({type(exc).__name__}). Sensitive details were omitted."
        print(f"ERROR: {message}", file=sys.stderr)
        return 1
