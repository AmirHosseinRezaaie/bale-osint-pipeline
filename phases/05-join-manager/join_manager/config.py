"""Local configuration for Phase 05 (join manager) only."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[1]
ENV_FILE = BASE_DIR / ".env"
LOG_DIR = BASE_DIR / "logs"
INPUT_DIR = BASE_DIR / "input"
OUTPUT_DIR = BASE_DIR / "output"
TOKENS_DIR = BASE_DIR / "sessions"

# Phase 05 consumes Phase 04's dispatcher plan; it never reads Phase 04 code.
DEFAULT_PLAN_FILE = BASE_DIR.parent / "04-dispatcher" / "output" / "dispatch_plan.json"
DEFAULT_SESSIONS_FILE = INPUT_DIR / "sessions.json"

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


def _env_float(name: str, default: float) -> float:
    raw = os.getenv(name)
    return default if raw is None else float(raw)


def _env_int(name: str, default: int) -> int:
    raw = os.getenv(name)
    return default if raw is None else int(raw)


def _env_path(name: str, default: Path) -> Path:
    raw = os.getenv(name)
    path = Path(raw).expanduser() if raw else default
    return path.resolve() if path.is_absolute() else (BASE_DIR / path).resolve()


@dataclass(frozen=True)
class Settings:
    plan_file: Path = DEFAULT_PLAN_FILE
    sessions_file: Path = DEFAULT_SESSIONS_FILE
    tokens_dir: Path = TOKENS_DIR
    checkpoint_file: Path = OUTPUT_DIR / "join_checkpoint.json"
    progress_file: Path = OUTPUT_DIR / "progress.json"
    results_file: Path = OUTPUT_DIR / "join_results.jsonl"
    failed_csv: Path = OUTPUT_DIR / "failed_groups.csv"
    output_dir: Path = OUTPUT_DIR
    max_workers: int = 8
    request_delay: float = 1.0
    rpc_timeout: float = 20.0
    max_retries: int = 2
    retry_backoff: float = 3.0
    watch: bool = False
    cycle_delay: float = 60.0
    max_cycles: int = 0
    dry_run: bool = False
    log_level: str = "INFO"
    log_file: Path = LOG_DIR / "join-manager.log"
    log_max_bytes: int = 2_000_000
    log_backup_count: int = 5

    @classmethod
    def from_environment(cls) -> "Settings":
        load_dotenv()
        try:
            max_workers = _env_int("MAX_WORKERS", 8)
            delay = _env_float("REQUEST_DELAY_SECONDS", 1.0)
            timeout = _env_float("RPC_TIMEOUT", 20.0)
            retries = _env_int("MAX_RETRIES", 2)
            backoff = _env_float("RETRY_BACKOFF_SECONDS", 3.0)
            cycle_delay = _env_float("CYCLE_DELAY_SECONDS", 60.0)
            max_cycles = _env_int("MAX_CYCLES", 0)
            max_bytes = _env_int("LOG_MAX_BYTES", 2_000_000)
            backups = _env_int("LOG_BACKUP_COUNT", 5)
        except ValueError as exc:
            raise ValueError("Numeric join-manager settings contain an invalid value") from exc

        if max_workers < 1:
            raise ValueError("MAX_WORKERS must be at least 1")
        if delay < 0 or timeout <= 0 or retries < 0 or backoff < 0 or cycle_delay < 0:
            raise ValueError("Delays must be non-negative and RPC_TIMEOUT positive")
        if max_cycles < 0:
            raise ValueError("MAX_CYCLES must be zero (endless) or positive")
        if max_bytes < 1024 or backups < 1:
            raise ValueError("LOG_MAX_BYTES must be >= 1024 and LOG_BACKUP_COUNT >= 1")

        level = os.getenv("LOG_LEVEL", "INFO").strip().upper()
        if level not in LOG_LEVELS:
            raise ValueError("LOG_LEVEL must be DEBUG, INFO, WARNING, ERROR or CRITICAL")

        return cls(
            plan_file=_env_path("PLAN_FILE", DEFAULT_PLAN_FILE),
            sessions_file=_env_path("SESSIONS_FILE", DEFAULT_SESSIONS_FILE),
            tokens_dir=_env_path("TOKENS_DIR", TOKENS_DIR),
            checkpoint_file=_env_path("CHECKPOINT_FILE", OUTPUT_DIR / "join_checkpoint.json"),
            progress_file=_env_path("PROGRESS_FILE", OUTPUT_DIR / "progress.json"),
            results_file=_env_path("RESULTS_FILE", OUTPUT_DIR / "join_results.jsonl"),
            failed_csv=_env_path("FAILED_CSV", OUTPUT_DIR / "failed_groups.csv"),
            output_dir=_env_path("OUTPUT_DIR", OUTPUT_DIR),
            max_workers=max_workers,
            request_delay=delay,
            rpc_timeout=timeout,
            max_retries=retries,
            retry_backoff=backoff,
            watch=_env_bool("WATCH", False),
            cycle_delay=cycle_delay,
            max_cycles=max_cycles,
            dry_run=_env_bool("DRY_RUN", False),
            log_level=level,
            log_file=_env_path("LOG_FILE", LOG_DIR / "join-manager.log"),
            log_max_bytes=max_bytes,
            log_backup_count=backups,
        )
