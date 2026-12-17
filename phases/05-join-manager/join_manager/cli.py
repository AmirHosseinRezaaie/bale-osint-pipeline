"""Command-line interface for Phase 05: parallel join execution."""
from __future__ import annotations

import argparse
import asyncio
import json
import logging
import sys
from dataclasses import replace
from pathlib import Path
from typing import Any

from .checkpoint import Checkpoint, CheckpointError, CheckpointLock
from .config import Settings
from .exports import write_failed_csv
from .input_loader import InputFileError, load_manifest, load_plan, resolve_accounts
from .logging_setup import configure_logging
from .manager import JoinManager


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="join_manager",
        description="Execute a Phase 04 dispatch plan across multiple Bale sessions.",
    )
    parser.add_argument("--plan", help="Phase 04 dispatch_plan.json")
    parser.add_argument("--sessions", help="Session manifest with token_file pointers")
    parser.add_argument("--tokens-dir", help="Directory holding the private token files")
    parser.add_argument("--session", action="append", default=[], help="Only these session names (repeatable)")
    parser.add_argument("--dry-run", action="store_true", help="Resolve and verify but never send a join")
    parser.add_argument("--watch", action="store_true", help="Repeat cycles until every assignment is resolved")
    parser.add_argument("--cycles", type=int, help="Maximum watch cycles; 0 means endless")
    parser.add_argument("--cycle-delay", type=float, help="Seconds between watch cycles")
    parser.add_argument("--delay", type=float, help="Seconds between joins inside one session")
    parser.add_argument("--timeout", type=float, help="RPC timeout in seconds")
    parser.add_argument("--max-retries", type=int, help="Retries for one join attempt")
    parser.add_argument("--retry-backoff", type=float, help="Base exponential backoff")
    parser.add_argument("--max-workers", type=int, help="Maximum sessions running at once")
    parser.add_argument("--reset-checkpoint", action="store_true", help="Forget previous join progress")
    parser.add_argument("--allow-plan-change", action="store_true",
                        help="Accept a changed dispatch plan and merge new assignments")
    parser.add_argument("--status", action="store_true", help="Print the current checkpoint progress and exit")
    parser.add_argument("--validate", action="store_true",
                        help="Parse the plan/manifest/tokens and exit without joining")
    parser.add_argument("--checkpoint", help="Override the checkpoint path")
    parser.add_argument("--progress", help="Override the progress JSON path")
    parser.add_argument("--results", help="Override the result JSONL path")
    parser.add_argument("--failed-csv", help="Override the failed-groups CSV path")
    parser.add_argument("--verbose", action="store_true", help="Enable DEBUG logging")
    return parser


def _apply_overrides(settings: Settings, args: argparse.Namespace) -> Settings:
    if args.cycles is not None and args.cycles < 0:
        raise ValueError("--cycles must be zero (endless) or positive.")
    if args.cycle_delay is not None and args.cycle_delay < 0:
        raise ValueError("--cycle-delay must be zero or positive.")
    if args.delay is not None and args.delay < 0:
        raise ValueError("--delay must be zero or positive.")
    if args.timeout is not None and args.timeout <= 0:
        raise ValueError("--timeout must be greater than zero.")
    if args.max_retries is not None and args.max_retries < 0:
        raise ValueError("--max-retries must be zero or positive.")
    if args.retry_backoff is not None and args.retry_backoff < 0:
        raise ValueError("--retry-backoff must be zero or positive.")
    if args.max_workers is not None and args.max_workers < 1:
        raise ValueError("--max-workers must be at least 1.")

    changes: dict[str, Any] = {}
    if args.plan:
        changes["plan_file"] = Path(args.plan).expanduser().resolve()
    if args.sessions:
        changes["sessions_file"] = Path(args.sessions).expanduser().resolve()
    if args.tokens_dir:
        changes["tokens_dir"] = Path(args.tokens_dir).expanduser().resolve()
    if args.checkpoint:
        changes["checkpoint_file"] = Path(args.checkpoint).expanduser().resolve()
    if args.progress:
        changes["progress_file"] = Path(args.progress).expanduser().resolve()
    if args.results:
        changes["results_file"] = Path(args.results).expanduser().resolve()
    if args.failed_csv:
        changes["failed_csv"] = Path(args.failed_csv).expanduser().resolve()
    if args.watch:
        changes["watch"] = True
    if args.cycles is not None:
        changes["max_cycles"] = args.cycles
    if args.cycle_delay is not None:
        changes["cycle_delay"] = args.cycle_delay
    if args.delay is not None:
        changes["request_delay"] = args.delay
    if args.timeout is not None:
        changes["rpc_timeout"] = args.timeout
    if args.max_retries is not None:
        changes["max_retries"] = args.max_retries
    if args.retry_backoff is not None:
        changes["retry_backoff"] = args.retry_backoff
    if args.max_workers is not None:
        changes["max_workers"] = args.max_workers
    if args.dry_run:
        changes["dry_run"] = True
    return replace(settings, **changes) if changes else settings


def _print_inputs(plan, accounts, issues) -> None:
    print(f"Plan: {plan.plan_id[:12]} status={plan.status} groups={plan.groups} "
          f"sessions={len(plan.sessions)} unassigned={plan.unassigned}")
    print(f"Accounts: {len(accounts)} usable")
    if issues:
        reasons: dict[str, int] = {}
        for issue in issues:
            reasons[issue.reason] = reasons.get(issue.reason, 0) + 1
        print("  token/session issues: " + ", ".join(f"{key}={value}" for key, value in sorted(reasons.items())))


def _print_summary(progress: dict[str, Any], settings: Settings) -> None:
    totals = progress["totals"]
    print("")
    print(f"{'Session':<24}{'Assigned':>10}{'Joined':>8}{'Already':>9}{'Dry':>6}"
          f"{'Failed':>8}{'Rejected':>10}{'Pending':>9}")
    for row in progress["sessions_detail"]:
        print(f"{row['name']:<24}{row['assigned']:>10}{row['joined']:>8}{row['already_member']:>9}"
              f"{row['dry_run']:>6}{row['failed']:>8}{row['rejected']:>10}{row['pending']:>9}")
    print("")
    print(f"Totals: assigned={totals['assigned']} joined={totals['joined']} "
          f"already={totals['already_member']} dry_run={totals['dry_run']} "
          f"failed={totals['failed']} rejected={totals['rejected']} pending={totals['pending']}")
    print(f"Checkpoint: {settings.checkpoint_file}")
    print(f"Progress: {settings.progress_file}")
    print(f"Results: {settings.results_file}")
    print(f"Failed CSV: {settings.failed_csv}")


def _checkpoint_progress(path: Path) -> dict[str, int]:
    if not path.is_file():
        raise CheckpointError("Checkpoint was not found.")
    payload = json.loads(path.read_text(encoding="utf-8"))
    groups = payload.get("groups") or []
    counts: dict[str, int] = {}
    results: dict[str, int] = {}
    for item in groups:
        status = str(item.get("status") or "unknown")
        counts[status] = counts.get(status, 0) + 1
        result = item.get("result")
        if result:
            results[str(result)] = results.get(str(result), 0) + 1
    counts.update({f"result:{key}": value for key, value in results.items()})
    return counts


async def _run(
    *,
    plan,
    accounts,
    settings: Settings,
    logger: logging.Logger,
    reset_checkpoint: bool,
    allow_plan_change: bool,
) -> tuple[dict[str, Any], Checkpoint]:
    from bale import BaleClient

    with CheckpointLock(settings.checkpoint_file):
        checkpoint = Checkpoint.open(
            settings.checkpoint_file, plan,
            resume=True, reset=reset_checkpoint, allow_plan_change=allow_plan_change,
        )
        logger.info(
            "Checkpoint ready; groups=%d pending=%d summary=%s",
            len(checkpoint.groups()), len(checkpoint.pending()), checkpoint.summary(),
        )
        manager = JoinManager(
            client_factory=BaleClient,
            plan=plan,
            checkpoint=checkpoint,
            accounts=accounts,
            settings=settings,
            logger=logger,
        )
        cycles = 0
        while True:
            cycles += 1
            logger.info("Cycle started; number=%d pending=%d", cycles, len(checkpoint.pending()))
            summary = await manager.run_cycle()
            if summary["pending"] == 0 and summary["failed"] == 0:
                manager.write_progress(finished=True)
                break
            if not settings.watch:
                manager.write_progress(finished=False)
                break
            if settings.max_cycles and cycles >= settings.max_cycles:
                logger.warning("Reached --cycles limit; pending groups remain")
                manager.write_progress(finished=False)
                break
            logger.info(
                "Waiting %.1fs before the next cycle; pending=%d",
                settings.cycle_delay, summary["pending"],
            )
            await asyncio.sleep(settings.cycle_delay)
        if settings.failed_csv:
            write_failed_csv(settings.failed_csv, checkpoint, plan)
        return manager.summary(), checkpoint


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    args = build_parser().parse_args(argv)
    try:
        settings = _apply_overrides(Settings.from_environment(), args)
        logger = configure_logging(
            settings.log_file,
            "DEBUG" if args.verbose else settings.log_level,
            settings.log_max_bytes,
            settings.log_backup_count,
        )
        logger.info("Join manager started")

        if args.status:
            counts = _checkpoint_progress(settings.checkpoint_file)
            print(json.dumps(counts, ensure_ascii=False, indent=2))
            return 0

        plan = load_plan(settings.plan_file)
        manifest = load_manifest(settings.sessions_file)
        accounts, issues = resolve_accounts(
            manifest, plan, settings.tokens_dir,
            session_filter=tuple(args.session),
        )
        _print_inputs(plan, accounts, issues)
        for issue in issues:
            logger.warning("Session issue; session=%s reason=%s", issue.session, issue.reason)

        if args.validate:
            return 0
        if plan.status != "ok":
            logger.warning(
                "Dispatch plan is incomplete; unassigned groups=%d are ignored by this phase",
                plan.unassigned,
            )
        if not accounts:
            print("ERROR: no usable session account (check tokens/, manifest and plan).", file=sys.stderr)
            return 2

        summary, checkpoint = asyncio.run(_run(
            plan=plan, accounts=accounts, settings=settings, logger=logger,
            reset_checkpoint=args.reset_checkpoint,
            allow_plan_change=args.allow_plan_change,
        ))
        progress = json.loads(settings.progress_file.read_text(encoding="utf-8"))
        _print_summary(progress, settings)
        if summary["pending"] == 0 and summary["failed"] == 0:
            logger.info("Join manager completed")
            return 0
        logger.warning("Join run is incomplete; rerun or use --watch")
        return 2
    except KeyboardInterrupt:
        print("Join manager interrupted by user.", file=sys.stderr)
        return 130
    except (InputFileError, CheckpointError, ValueError) as exc:
        logger = logging.getLogger("bale_join_manager")
        if logger.handlers:
            logger.error("Join manager failed; error_type=%s", type(exc).__name__)
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    except Exception as exc:  # noqa: BLE001 - CLI boundary
        logger = logging.getLogger("bale_join_manager")
        if logger.handlers:
            logger.error("Join manager failed; error_type=%s", type(exc).__name__)
        print(f"ERROR: Unexpected failure ({type(exc).__name__}).", file=sys.stderr)
        return 1
