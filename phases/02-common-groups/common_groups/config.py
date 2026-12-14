"""Local configuration and credential loading for Phase 02 only."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[1]
ENV_FILE = BASE_DIR / ".env"
TOKEN_FILE = BASE_DIR / ".bale_token"
LOG_DIR = BASE_DIR / "logs"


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


@dataclass(frozen=True)
class Settings:
    rpc_timeout: float = 20.0
    log_level: str = "INFO"
    log_file: Path = LOG_DIR / "common-groups.log"
    log_max_bytes: int = 2_000_000
    log_backup_count: int = 5

    @classmethod
    def from_environment(cls) -> "Settings":
        load_dotenv()
        try:
            timeout = float(os.getenv("RPC_TIMEOUT", "20"))
            max_bytes = int(os.getenv("LOG_MAX_BYTES", "2000000"))
            backups = int(os.getenv("LOG_BACKUP_COUNT", "5"))
        except ValueError as exc:
            raise ValueError("RPC_TIMEOUT, LOG_MAX_BYTES and LOG_BACKUP_COUNT must be numeric") from exc
        if timeout <= 0 or max_bytes < 1024 or backups < 1:
            raise ValueError("Invalid runtime settings: timeout > 0, log size >= 1024, backups >= 1")
        level = os.getenv("LOG_LEVEL", "INFO").upper()
        if level not in {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}:
            raise ValueError("LOG_LEVEL must be DEBUG, INFO, WARNING, ERROR or CRITICAL")
        log_file = Path(os.getenv("LOG_FILE", str(LOG_DIR / "common-groups.log"))).expanduser()
        if not log_file.is_absolute():
            log_file = BASE_DIR / log_file
        return cls(timeout, level, log_file.resolve(), max_bytes, backups)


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
