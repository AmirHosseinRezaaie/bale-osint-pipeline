"""Local configuration for Phase 04 (dispatcher planner) only."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[1]
ENV_FILE = BASE_DIR / ".env"
LOG_DIR = BASE_DIR / "logs"
INPUT_DIR = BASE_DIR / "input"
OUTPUT_DIR = BASE_DIR / "output"

# Default group source: the Phase 02 export (the union of every mutual group).
DEFAULT_GROUPS_FILE = BASE_DIR.parent / "02-common-groups" / "output" / "common_groups.json"
DEFAULT_SESSIONS_FILE = INPUT_DIR / "sessions.json"

STRATEGIES = ("balanced", "round_robin")
LOG_LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL")


def load_dotenv(path: Path = ENV_FILE) -> None:
    """Load a deliberately small KEY=VALUE .env format without dependencies."""
    if not path.is_file():
        return
    for raw_line in path.read_text(encoding="utf-8-sig").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip("\"'")
        if key and key not in os.environ:
            os.environ[key] = value


def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    value = raw.strip().lower()
    if value in {"1", "true", "yes", "on"}:
        return True
    if value in {"0", "false", "no", "off"}:
        return False
    raise ValueError(f"{name} must be true/false, yes/no, on/off or 1/0")


def _env_int(name: str, default: int) -> int:
    raw = os.getenv(name)
    return default if raw is None else int(raw)


def _env_path(name: str, default: Path) -> Path:
    raw = os.getenv(name)
    path = Path(raw).expanduser() if raw else default
    return path.resolve() if path.is_absolute() else (BASE_DIR / path).resolve()


@dataclass(frozen=True)
class Settings:
    groups_file: Path = DEFAULT_GROUPS_FILE
    sessions_file: Path = DEFAULT_SESSIONS_FILE
    plan_file: Path = OUTPUT_DIR / "dispatch_plan.json"
    output_dir: Path = OUTPUT_DIR
    max_groups_per_session: int = 500
    reserved_slots: int = 0
    strategy: str = "balanced"
    allow_overflow: bool = False
    log_level: str = "INFO"
    log_file: Path = LOG_DIR / "dispatcher.log"
    log_max_bytes: int = 2_000_000
    log_backup_count: int = 5

    @classmethod
    def from_environment(cls) -> "Settings":
        load_dotenv()
        try:
            limit = _env_int("MAX_GROUPS_PER_SESSION", 500)
            reserved = _env_int("RESERVED_SLOTS", 0)
            max_bytes = _env_int("LOG_MAX_BYTES", 2_000_000)
            backups = _env_int("LOG_BACKUP_COUNT", 5)
        except ValueError as exc:
            raise ValueError("Numeric dispatcher settings contain an invalid value") from exc

        if limit < 1:
            raise ValueError("MAX_GROUPS_PER_SESSION must be at least 1")
        if reserved < 0:
            raise ValueError("RESERVED_SLOTS must be zero or positive")
        if reserved >= limit:
            raise ValueError("RESERVED_SLOTS must be smaller than MAX_GROUPS_PER_SESSION")
        if max_bytes < 1024 or backups < 1:
            raise ValueError("LOG_MAX_BYTES must be >= 1024 and LOG_BACKUP_COUNT >= 1")

        level = os.getenv("LOG_LEVEL", "INFO").strip().upper()
        if level not in LOG_LEVELS:
            raise ValueError("LOG_LEVEL must be DEBUG, INFO, WARNING, ERROR or CRITICAL")
        strategy = os.getenv("DISPATCH_STRATEGY", "balanced").strip().lower()
        if strategy not in STRATEGIES:
            raise ValueError("DISPATCH_STRATEGY must be balanced or round_robin")

        return cls(
            groups_file=_env_path("GROUPS_FILE", DEFAULT_GROUPS_FILE),
            sessions_file=_env_path("SESSIONS_FILE", DEFAULT_SESSIONS_FILE),
            plan_file=_env_path("PLAN_FILE", OUTPUT_DIR / "dispatch_plan.json"),
            output_dir=_env_path("OUTPUT_DIR", OUTPUT_DIR),
            max_groups_per_session=limit,
            reserved_slots=reserved,
            strategy=strategy,
            allow_overflow=_env_bool("ALLOW_OVERFLOW", False),
            log_level=level,
            log_file=_env_path("LOG_FILE", LOG_DIR / "dispatcher.log"),
            log_max_bytes=max_bytes,
            log_backup_count=backups,
        )
