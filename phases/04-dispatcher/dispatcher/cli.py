"""Command-line interface for Phase 04: plan group distribution across sessions."""
from __future__ import annotations

import argparse
import json
import logging
import sys
from dataclasses import replace
from pathlib import Path
from typing import Any

from .config import STRATEGIES, Settings
from .exports import (
    PlanFileError,
    PlanLock,
    plan_summary,
    verify_plan,
    write_assignments_csv,
    write_plan,
    write_queues,
)
from .input_loader import InputFileError, load_groups, load_sessions
from .logging_setup import configure_logging
from .planner import PlanError, PlanningConstraints, build_plan


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="dispatcher",
        description="Plan how many groups each Bale session should own.",
    )
    parser.add_argument("--groups", help="Group source: Phase 02 JSON, JSON/CSV/XLSX/TXT list")
    parser.add_argument("--sessions", help="Session manifest JSON")
    parser.add_argument("--limit", type=int, help="Max groups per session (default 500)")
    parser.add_argument("--reserved", type=int, help="Slots kept free per session")
    parser.add_argument("--strategy", choices=STRATEGIES, help="Distribution strategy")
    parser.add_argument("--allow-overflow", action="store_true",
                        help="Assign groups even when the total capacity is insufficient")
    parser.add_argument("--out", help="Output directory for plan/queues/CSV")
    parser.add_argument("--plan", help="Path of the plan JSON file")
    parser.add_argument("--check", action="store_true",
                        help="Verify that the existing plan matches the current inputs")
    parser.add_argument("--validate", action="store_true",
                        help="Only parse inputs and print counts; do not write a plan")
    parser.add_argument("--json", action="store_true", help="Print a machine-readable plan summary")
    parser.add_argument("--verbose", action="store_true", help="Enable DEBUG logging")
    return parser


def _apply_overrides(settings: Settings, args: argparse.Namespace) -> Settings:
    if args.limit is not None and args.limit < 1:
        raise PlanError("--limit must be at least 1.", "invalid_limit")
    if args.reserved is not None and args.reserved < 0:
        raise PlanError("--reserved must be zero or positive.", "invalid_reserved")
    if args.limit is not None and args.reserved is not None and args.reserved >= args.limit:
        raise PlanError("--reserved must be smaller than --limit.", "invalid_reserved")

    changes: dict[str, Any] = {}
    if args.groups:
        changes["groups_file"] = Path(args.groups).expanduser().resolve()
    if args.sessions:
        changes["sessions_file"] = Path(args.sessions).expanduser().resolve()
    if args.limit is not None:
        changes["max_groups_per_session"] = args.limit
    if args.reserved is not None:
        changes["reserved_slots"] = args.reserved
    if args.strategy:
        changes["strategy"] = args.strategy
    if args.allow_overflow:
        changes["allow_overflow"] = True
    if args.out:
        changes["output_dir"] = Path(args.out).expanduser().resolve()
        changes["plan_file"] = Path(args.out).expanduser().resolve() / "dispatch_plan.json"
    if args.plan:
        changes["plan_file"] = Path(args.plan).expanduser().resolve()
    updated = replace(settings, **changes) if changes else settings
    if updated.reserved_slots >= updated.max_groups_per_session:
        raise PlanError("Reserved slots must be smaller than the per-session limit.", "invalid_reserved")
    return updated


def _print_validation(groups, sessions) -> None:
    enabled = [session for session in sessions.sessions if session.enabled]
    print(f"Groups: {len(groups.groups)} usable, {groups.duplicates} duplicate(s) merged, "
          f"{len(groups.rejected)} rejected")
    if groups.rejected:
        reasons: dict[str, int] = {}
        for item in groups.rejected:
            reasons[item["reason"]] = reasons.get(item["reason"], 0) + 1
        print("  group rejections: " + ", ".join(f"{key}={value}" for key, value in sorted(reasons.items())))
    print(f"Sessions: {len(sessions.sessions)} usable, {len(enabled)} enabled, "
          f"{len(sessions.rejected)} rejected")
    if sessions.rejected:
        reasons = {}
        for item in sessions.rejected:
            reasons[item["reason"]] = reasons.get(item["reason"], 0) + 1
        print("  session rejections: " + ", ".join(f"{key}={value}" for key, value in sorted(reasons.items())))


def _print_summary(plan, settings: Settings, plan_file: Path, queues: list[Path], csv_path: Path) -> None:
    summary = plan_summary(plan)
    print(f"Plan: {summary['plan_id'][:12]} status={summary['status']} "
          f"strategy={summary['strategy']} limit={summary['limit']} "
          f"reserved={summary['reserved']} overflow={summary['overflow']}")
    print(f"Groups: {summary['groups']} assigned={summary['assigned']} unassigned={summary['unassigned']}")
    print("")
    print(f"{'Session':<24}{'Assigned':>10}{'Capacity':>10}{'Utilization':>13}")
    for row in summary["sessions"]:
        utilization = (row["assigned"] / row["capacity"]) if row["capacity"] else 0.0
        print(f"{row['name']:<24}{row['assigned']:>10}{row['capacity']:>10}{utilization:>12.1%}")
    print("")
    print(f"Plan file: {plan_file}")
    print(f"Queues: {len(queues)} file(s) in {settings.output_dir / 'queues'}")
    print(f"Assignments CSV: {csv_path}")
    if summary["unassigned"]:
        print(f"WARNING: {summary['unassigned']} group(s) have no free session slot.", file=sys.stderr)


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
        logger.info("Planning started")

        groups = load_groups(settings.groups_file)
        sessions = load_sessions(settings.sessions_file)
        logger.info(
            "Inputs loaded; groups=%d duplicates=%d rejected=%d sessions=%d enabled=%d",
            len(groups.groups), groups.duplicates, len(groups.rejected),
            len(sessions.sessions), sum(1 for item in sessions.sessions if item.enabled),
        )

        if args.validate:
            _print_validation(groups, sessions)
            return 0

        if args.check:
            ok, reasons = verify_plan(
                settings.plan_file,
                groups_fingerprint=groups.sha256,
                sessions_fingerprint=sessions.sha256,
                max_groups_per_session=settings.max_groups_per_session,
                reserved_slots=settings.reserved_slots,
                strategy=settings.strategy,
            )
            if ok:
                print(f"Plan is current: {settings.plan_file}")
                return 0
            print(f"Plan is stale or missing: {settings.plan_file}", file=sys.stderr)
            for reason in reasons:
                print(f"  - {reason}", file=sys.stderr)
            return 2

        plan_file = settings.plan_file.resolve()
        if plan_file in {groups.path, sessions.path}:
            raise PlanFileError("The plan path must not overwrite an input file.")

        constraints = PlanningConstraints(
            max_groups_per_session=settings.max_groups_per_session,
            reserved_slots=settings.reserved_slots,
            strategy=settings.strategy,
            allow_overflow=settings.allow_overflow,
        )
        plan = build_plan(
            groups.groups, sessions.sessions, constraints,
            groups_fingerprint=groups.sha256,
            sessions_fingerprint=sessions.sha256,
            groups_file=groups.path.name,
            sessions_file=sessions.path.name,
        )
        with PlanLock(plan_file):
            write_plan(plan, plan_file)
            queues = write_queues(plan, settings.output_dir)
            csv_path = write_assignments_csv(plan, settings.output_dir)

        logger.info(
            "Plan written; plan_id=%s status=%s assigned=%d unassigned=%d",
            plan.plan_id, plan.status, plan.assigned_count, len(plan.unassigned),
        )
        _print_summary(plan, settings, plan_file, queues, csv_path)
        if args.json:
            print(json.dumps(plan_summary(plan), ensure_ascii=False, indent=2))
        if plan.status != "ok":
            return 2
        logger.info("Planning completed")
        return 0
    except KeyboardInterrupt:
        print("Planning interrupted by user.", file=sys.stderr)
        return 130
    except (PlanError, InputFileError, PlanFileError, ValueError) as exc:
        logger = logging.getLogger("bale_dispatcher")
        if logger.handlers:
            logger.error("Planning failed; error_type=%s", type(exc).__name__)
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    except Exception as exc:  # noqa: BLE001 - CLI boundary
        logger = logging.getLogger("bale_dispatcher")
        if logger.handlers:
            logger.error("Planning failed; error_type=%s", type(exc).__name__)
        print(f"ERROR: Unexpected failure ({type(exc).__name__}).", file=sys.stderr)
        return 1
