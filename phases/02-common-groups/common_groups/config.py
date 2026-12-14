"""Local configuration and credential loading for Phase 02 only."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[1]
ENV_FILE = BASE_DIR / ".env"
TOKEN_FILE = BASE_DIR / ".bale_token"
LOG_DIR = BASE_DIR / "logs"
INPUT_DIR = BASE_DIR / "input"
OUTPUT_DIR = BASE_DIR / "output"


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


@dataclass(frozen=True)
class Settings:
    rpc_timeout: float = 20.0
    log_level: str = "INFO"
    log_file: Path = LOG_DIR / "common-groups.log"
    log_max_bytes: int = 2_000_000
    log_backup_count: int = 5
    input_file: Path = INPUT_DIR / "users.txt"
    input_format: str = "auto"
    input_column: str = "username"
    input_sheet: str = ""
    input_has_header: bool = True
    checkpoint_file: Path = OUTPUT_DIR / "batch_checkpoint.json"
    resume: bool = True
    request_delay: float = 1.0
    max_retries: int = 2
    retry_backoff: float = 2.0

    @classmethod
    def from_environment(cls) -> "Settings":
        load_dotenv()
        try:
            timeout = float(os.getenv("RPC_TIMEOUT", "20"))
            max_bytes = int(os.getenv("LOG_MAX_BYTES", "2000000"))
            backups = int(os.getenv("LOG_BACKUP_COUNT", "5"))
            request_delay = float(os.getenv("REQUEST_DELAY_SECONDS", "1"))
            max_retries = int(os.getenv("MAX_RETRIES", "2"))
            retry_backoff = float(os.getenv("RETRY_BACKOFF_SECONDS", "2"))
        except ValueError as exc:
            raise ValueError("Numeric runtime settings contain an invalid value") from exc
        if timeout <= 0 or max_bytes < 1024 or backups < 1 or request_delay < 0 or max_retries < 0 or retry_backoff < 0:
            raise ValueError("Invalid runtime settings: timeout > 0, log size >= 1024, backups >= 1, delays/retries >= 0")
        level = os.getenv("LOG_LEVEL", "INFO").upper()
        if level not in {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}:
            raise ValueError("LOG_LEVEL must be DEBUG, INFO, WARNING, ERROR or CRITICAL")
        log_file = Path(os.getenv("LOG_FILE", str(LOG_DIR / "common-groups.log"))).expanduser()
        if not log_file.is_absolute():
            log_file = BASE_DIR / log_file
        input_file = Path(os.getenv("INPUT_FILE", "input/users.txt")).expanduser()
        if not input_file.is_absolute():
            input_file = BASE_DIR / input_file
        checkpoint_file = Path(os.getenv("CHECKPOINT_FILE", "output/batch_checkpoint.json")).expanduser()
        if not checkpoint_file.is_absolute():
            checkpoint_file = BASE_DIR / checkpoint_file
        input_format = os.getenv("INPUT_FORMAT", "auto").strip().lower()
        if input_format not in {"auto", "txt", "csv", "xlsx"}:
            raise ValueError("INPUT_FORMAT must be auto, txt, csv or xlsx")
        input_has_header = _env_bool("INPUT_HAS_HEADER", True)
        resume = _env_bool("RESUME", True)
        input_column = os.getenv("INPUT_COLUMN", "username").strip()
        if not input_column:
            raise ValueError("INPUT_COLUMN must not be empty")
        return cls(
            timeout, level, log_file.resolve(), max_bytes, backups,
            input_file.resolve(), input_format, input_column,
            os.getenv("INPUT_SHEET", "").strip(), input_has_header,
            checkpoint_file.resolve(), resume, request_delay, max_retries, retry_backoff,
        )


def load_token(explicit_token: str | None = None) -> str | None:
    """Read this phase's token; never inspect Phase 01 paths."""
    load_dotenv()
    candidates = (
        explicit_token,
        os.getenv("BALE_TOKEN"),
        TOKEN_FILE.read_text(encoding="utf-8").strip() if TOKEN_FILE.is_file() else None,
    )
    return next((value.strip() for value in candidates if value and value.strip()), None)


def save_token(token: str) -> None:
    """Atomically save a token in this module's private, gitignored directory."""
    if not token or "\n" in token or "\r" in token:
        raise ValueError("Bale returned an invalid token value")
    temporary = TOKEN_FILE.with_name(TOKEN_FILE.name + ".tmp")
    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC
    fd = os.open(temporary, flags, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(token)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, TOKEN_FILE)
        try:
            os.chmod(TOKEN_FILE, 0o600)
        except OSError:
            pass
    finally:
        if temporary.exists():
            temporary.unlink(missing_ok=True)
