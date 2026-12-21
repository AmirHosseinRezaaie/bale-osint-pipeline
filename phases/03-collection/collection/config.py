"""Local configuration and credential loading for Phase 03 only."""
from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[1]
ENV_FILE = BASE_DIR / ".env"
TOKEN_FILE = BASE_DIR / ".bale_token"
LOG_DIR = BASE_DIR / "logs"
OUTPUT_DIR = BASE_DIR / "output"
RAW_DIR = OUTPUT_DIR / "raw"

# Phase 03 never reads another phase's data implicitly during a run, but the
# documented default points at Phase 02's export because that is the only
# supported source of mutual groups. The path is local and git-ignored.
DEFAULT_INPUT_FILE = BASE_DIR.parent / "02-common-groups" / "output" / "common_groups.json"

COLLECTION_METHODS = ("search", "history")
MAX_HISTORY_PAGE_SIZE = 40
LOG_LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL")
REDACTION_RULES = ("phone", "mention", "url")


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


def _env_path(name: str, default: Path | None) -> Path | None:
    raw = os.getenv(name)
    if raw is None:
        return default
    if not raw.strip():
        return None
    path = Path(raw).expanduser()
    return path.resolve() if path.is_absolute() else (BASE_DIR / path).resolve()


def _env_date_ms(name: str, default: int = 0) -> int:
    """Parse an optional ``YYYY-MM-DD`` UTC date into epoch milliseconds."""
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    value = raw.strip()
    try:
        moment = datetime.strptime(value, "%Y-%m-%d").replace(tzinfo=timezone.utc)
    except ValueError as exc:
        raise ValueError(f"{name} must be a YYYY-MM-DD date") from exc
    return int(moment.timestamp() * 1000)


def _env_redaction(name: str) -> tuple[str, ...]:
    raw = os.getenv(name, "").strip()
    if not raw:
        return ()
    rules = tuple(item.strip().lower() for item in raw.split(",") if item.strip())
    unknown = [rule for rule in rules if rule not in REDACTION_RULES]
    if unknown:
        raise ValueError(f"{name} supports only: {', '.join(REDACTION_RULES)}")
    return tuple(dict.fromkeys(rules))


@dataclass(frozen=True)
class Settings:
    rpc_timeout: float = 20.0
    log_level: str = "INFO"
    log_file: Path = LOG_DIR / "collection.log"
    log_max_bytes: int = 2_000_000
    log_backup_count: int = 5
    input_file: Path = DEFAULT_INPUT_FILE
    users_file: Path | None = None
    checkpoint_file: Path = OUTPUT_DIR / "collection_checkpoint.json"
    output_dir: Path = OUTPUT_DIR
    raw_dir: Path = RAW_DIR
    method: str = "search"
    fallback: bool = True
    refresh: bool = False
    watch: bool = False
    cycle_delay: float = 60.0
    max_cycles: int = 0
    allow_input_change: bool = False
    redact: tuple[str, ...] = ()
    retention_days: int = 0
    page_size: int = MAX_HISTORY_PAGE_SIZE
    # 0 means "no page cap": crawl the whole visible history.
    max_pages: int = 0
    max_messages: int = 0
    from_date: int = 0
    since_date: int = 0
    empty_page_limit: int = 0
    resume: bool = True
    request_delay: float = 0.0
    max_retries: int = 2
    retry_backoff: float = 2.0
    message_link_template: str = "https://ble.ir/{nick}/{rid}/{date}"
    private_message_link_template: str = "https://ble.ir/c/{peer_id}/{rid}/{date}"

    @classmethod
    def from_environment(cls) -> "Settings":
        load_dotenv()
        try:
            timeout = _env_float("RPC_TIMEOUT", 20.0)
            page_size = _env_int("PAGE_SIZE", MAX_HISTORY_PAGE_SIZE)
            max_pages = _env_int("MAX_PAGES", 0)
            max_messages = _env_int("MAX_MESSAGES", 0)
            from_date = _env_date_ms("FROM_DATE", 0)
            since_date = _env_date_ms("SINCE_DATE", 0)
            empty_page_limit = _env_int("EMPTY_PAGE_LIMIT", 0)
            request_delay = _env_float("REQUEST_DELAY_SECONDS", 0.0)
            max_retries = _env_int("MAX_RETRIES", 2)
            retry_backoff = _env_float("RETRY_BACKOFF_SECONDS", 2.0)
            cycle_delay = _env_float("CYCLE_DELAY_SECONDS", 60.0)
            max_cycles = _env_int("MAX_CYCLES", 0)
            retention_days = _env_int("RETENTION_DAYS", 0)
            max_bytes = _env_int("LOG_MAX_BYTES", 2_000_000)
            backups = _env_int("LOG_BACKUP_COUNT", 5)
        except ValueError as exc:
            raise ValueError("Numeric runtime settings contain an invalid value") from exc

        if timeout <= 0:
            raise ValueError("RPC_TIMEOUT must be greater than zero")
        if not 1 <= page_size <= 500:
            raise ValueError("PAGE_SIZE must be between 1 and 500")
        # LoadHistory currently caps responses at 40 entries. Preserve older
        # configurations but never request a larger page than the service returns.
        page_size = min(page_size, MAX_HISTORY_PAGE_SIZE)
        if max_pages < 0:
            raise ValueError("MAX_PAGES must be zero (no cap) or positive")
        if max_messages < 0:
            raise ValueError("MAX_MESSAGES must be zero or positive")
        if empty_page_limit < 0:
            raise ValueError("EMPTY_PAGE_LIMIT must be zero or positive")
        if from_date and since_date and from_date <= since_date:
            raise ValueError("FROM_DATE must be newer than SINCE_DATE")
        if request_delay < 0 or max_retries < 0 or retry_backoff < 0:
            raise ValueError("Delays and retries must be zero or positive")
        if cycle_delay < 0:
            raise ValueError("CYCLE_DELAY_SECONDS must be zero or positive")
        if max_cycles < 0:
            raise ValueError("MAX_CYCLES must be zero (endless) or positive")
        if retention_days < 0:
            raise ValueError("RETENTION_DAYS must be zero or positive")
        if max_bytes < 1024 or backups < 1:
            raise ValueError("LOG_MAX_BYTES must be >= 1024 and LOG_BACKUP_COUNT >= 1")

        level = os.getenv("LOG_LEVEL", "INFO").strip().upper()
        if level not in LOG_LEVELS:
            raise ValueError("LOG_LEVEL must be DEBUG, INFO, WARNING, ERROR or CRITICAL")
        method = os.getenv("COLLECTION_METHOD", "search").strip().lower()
        if method not in COLLECTION_METHODS:
            raise ValueError("COLLECTION_METHOD must be search or history")

        return cls(
            rpc_timeout=timeout,
            log_level=level,
            log_file=_env_path("LOG_FILE", LOG_DIR / "collection.log") or LOG_DIR / "collection.log",
            log_max_bytes=max_bytes,
            log_backup_count=backups,
            input_file=_env_path("INPUT_FILE", DEFAULT_INPUT_FILE) or DEFAULT_INPUT_FILE,
            users_file=_env_path("USERS_FILE", None),
            checkpoint_file=_env_path("CHECKPOINT_FILE", OUTPUT_DIR / "collection_checkpoint.json")
            or OUTPUT_DIR / "collection_checkpoint.json",
            output_dir=_env_path("OUTPUT_DIR", OUTPUT_DIR) or OUTPUT_DIR,
            raw_dir=_env_path("RAW_DIR", RAW_DIR) or RAW_DIR,
            method=method,
            fallback=_env_bool("FALLBACK_HISTORY", True),
            refresh=_env_bool("REFRESH", False),
            watch=_env_bool("WATCH", False),
            cycle_delay=cycle_delay,
            max_cycles=max_cycles,
            allow_input_change=_env_bool("ALLOW_INPUT_CHANGE", False),
            redact=_env_redaction("REDACT"),
            retention_days=retention_days,
            page_size=page_size,
            max_pages=max_pages,
            max_messages=max_messages,
            from_date=from_date,
            since_date=since_date,
            empty_page_limit=empty_page_limit,
            resume=_env_bool("RESUME", True),
            request_delay=request_delay,
            max_retries=max_retries,
            retry_backoff=retry_backoff,
            message_link_template=os.getenv(
                "MESSAGE_LINK_TEMPLATE", "https://ble.ir/{nick}/{rid}/{date}").strip()
            or "https://ble.ir/{nick}/{rid}/{date}",
            private_message_link_template=os.getenv(
                "PRIVATE_MESSAGE_LINK_TEMPLATE", "https://ble.ir/c/{peer_id}/{rid}/{date}").strip()
            or "https://ble.ir/c/{peer_id}/{rid}/{date}",
        )


def load_token(explicit_token: str | None = None) -> str | None:
    """Read this phase's token; never inspect another phase's token file."""
    load_dotenv()
    candidates = (
        explicit_token,
        os.getenv("BALE_TOKEN"),
        TOKEN_FILE.read_text(encoding="utf-8").strip() if TOKEN_FILE.is_file() else None,
    )
    return next((value.strip() for value in candidates if value and value.strip()), None)


def save_token(token: str) -> None:
    """Atomically save a token in this module's private, git-ignored directory."""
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
