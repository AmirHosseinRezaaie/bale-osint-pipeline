"""Independent configuration for the Stalker bot."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[1]
ENV_FILE = BASE_DIR / ".env"
ASSETS_DIR = BASE_DIR / "assets"
LOG_DIR = BASE_DIR / "logs"
STATE_DIR = BASE_DIR / "state"
DATA_DIR = BASE_DIR / "data"
DEFAULT_SEARCH_SESSIONS_FILE = BASE_DIR.parent / "05-join-manager" / "input" / "sessions.json"
DEFAULT_SEARCH_SESSIONS_DIR = BASE_DIR.parent / "05-join-manager" / "sessions"
DEFAULT_TOKENS_FILE = BASE_DIR / "sessions" / "tokens.txt"

DEFAULT_API_BASE = "https://tapi.bale.ai/bot{token}"
LOG_LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL")


def load_dotenv(path: Path = ENV_FILE) -> None:
    """Tiny KEY=VALUE loader so the bot has no dotenv dependency."""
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


def _env_float(name: str, default: float) -> float:
    raw = os.getenv(name)
    return default if raw is None else float(raw)


def _env_path(name: str, default: Path) -> Path:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    path = Path(raw.strip()).expanduser()
    return path.resolve() if path.is_absolute() else (BASE_DIR / path).resolve()


@dataclass(frozen=True)
class Settings:
    bot_token: str = ""
    api_base: str = DEFAULT_API_BASE
    admin_ids: tuple[int, ...] = ()
    support_id: str = ""
    channel_url: str = ""
    poll_timeout: float = 30.0
    request_timeout: float = 30.0
    assets_dir: Path = ASSETS_DIR
    state_dir: Path = STATE_DIR
    database_path: Path = DATA_DIR / "stalker.db"
    # ------------------------------------------------------------------
    # Global text search
    # ------------------------------------------------------------------
    search_token: str = ""
    search_tokens_file: Path = DEFAULT_TOKENS_FILE
    search_sessions_file: Path = DEFAULT_SEARCH_SESSIONS_FILE
    search_sessions_dir: Path = DEFAULT_SEARCH_SESSIONS_DIR
    local_sessions_dir: Path = BASE_DIR / "sessions"
    search_fallback_env_file: Path | None = BASE_DIR.parent / "03-collection" / ".env"
    search_max_pages: int = 5
    search_max_results: int = 200
    search_page_size: int = 10
    search_timeout: float = 20.0
    search_concurrency: int = 4
    search_link_template: str = "https://ble.ir/{nick}/{rid}/{date}"
    search_private_link_template: str = "https://ble.ir/c/{peer_id}/{rid}/{date}"
    # Stalk reports are read from the local Phase 02/03 exports only.
    stalk_phase2_file: Path = BASE_DIR.parent / "02-common-groups" / "output" / "common_groups.json"
    stalk_phase3_dir: Path = BASE_DIR.parent / "03-collection" / "output" / "messages"
    stalk_consent_file: Path = STATE_DIR / "consented_targets.txt"
    stalk_page_size: int = 6
    stalk_allowed_user_ids: tuple[int, ...] = ()
    initial_coins: int = 10
    log_level: str = "INFO"
    log_file: Path = LOG_DIR / "stalker-bot.log"
    log_max_bytes: int = 2_000_000
    log_backup_count: int = 5

    @classmethod
    def from_environment(cls, *, require_token: bool = True) -> "Settings":
        load_dotenv()
        token = os.getenv("BOT_TOKEN", "").strip()
        if require_token and not token:
            raise ValueError("BOT_TOKEN is missing. Put it in .env or the environment.")
        try:
            poll_timeout = _env_float("POLL_TIMEOUT", 30.0)
            request_timeout = _env_float("REQUEST_TIMEOUT", 30.0)
            max_bytes = _env_int("LOG_MAX_BYTES", 2_000_000)
            backups = _env_int("LOG_BACKUP_COUNT", 5)
            search_max_pages = _env_int("SEARCH_MAX_PAGES", 5)
            search_max_results = _env_int("SEARCH_MAX_RESULTS", 200)
            search_page_size = _env_int("SEARCH_PAGE_SIZE", 10)
            search_timeout = _env_float("SEARCH_TIMEOUT", 20.0)
            search_concurrency = _env_int("SEARCH_CONCURRENCY", 4)
            initial_coins = _env_int("INITIAL_COINS", 10)
        except ValueError as exc:
            raise ValueError("Numeric bot settings contain an invalid value.") from exc
        if poll_timeout < 0 or request_timeout <= 0:
            raise ValueError("POLL_TIMEOUT must be >= 0 and REQUEST_TIMEOUT > 0.")
        if max_bytes < 1024 or backups < 1:
            raise ValueError("LOG_MAX_BYTES must be >= 1024 and LOG_BACKUP_COUNT >= 1.")
        if min(search_max_pages, search_max_results, search_page_size) < 1:
            raise ValueError("SEARCH_MAX_PAGES, SEARCH_MAX_RESULTS and SEARCH_PAGE_SIZE must be >= 1.")
        if search_timeout <= 0 or search_concurrency < 1:
            raise ValueError("SEARCH_TIMEOUT must be > 0 and SEARCH_CONCURRENCY >= 1.")
        if initial_coins < 0:
            raise ValueError("INITIAL_COINS must be zero or positive.")

        level = os.getenv("LOG_LEVEL", "INFO").strip().upper()
        if level not in LOG_LEVELS:
            raise ValueError("LOG_LEVEL must be DEBUG, INFO, WARNING, ERROR or CRITICAL.")
        api_base = os.getenv("API_BASE", DEFAULT_API_BASE).strip() or DEFAULT_API_BASE
        admin_ids: list[int] = []
        for raw in os.getenv("ADMIN_IDS", "").replace(";", ",").split(","):
            value = raw.strip()
            if not value:
                continue
            try:
                admin_ids.append(int(value))
            except ValueError as exc:
                raise ValueError("ADMIN_IDS must be a comma-separated list of numeric ids.") from exc
        assets = os.getenv("ASSETS_DIR", "").strip()
        assets_dir = (BASE_DIR / assets).resolve() if assets else ASSETS_DIR
        log_file = os.getenv("LOG_FILE", "").strip()
        state = os.getenv("STATE_DIR", "").strip()
        state_dir = (BASE_DIR / state).resolve() if state else STATE_DIR
        database = os.getenv("DATABASE_PATH", "").strip()
        stalk_page_size = _env_int("STALK_PAGE_SIZE", 6)
        if not 1 <= stalk_page_size <= 20:
            raise ValueError("STALK_PAGE_SIZE must be between 1 and 20.")
        stalk_allowed_user_ids: list[int] = []
        for raw in os.getenv("STALK_ALLOWED_USER_IDS", "").replace(";", ",").split(","):
            value = raw.strip()
            if value:
                try:
                    stalk_allowed_user_ids.append(int(value))
                except ValueError as exc:
                    raise ValueError("STALK_ALLOWED_USER_IDS must contain numeric user IDs.") from exc
        return cls(
            bot_token=token,
            api_base=api_base,
            admin_ids=tuple(admin_ids),
            support_id=os.getenv("SUPPORT_ID", "").strip(),
            channel_url=os.getenv("CHANNEL_URL", "").strip(),
            poll_timeout=poll_timeout,
            request_timeout=request_timeout,
            assets_dir=assets_dir,
            state_dir=state_dir,
            database_path=(BASE_DIR / database).resolve() if database else DATA_DIR / "stalker.db",
            search_token=os.getenv("SEARCH_TOKEN", "").strip(),
            search_tokens_file=_env_path("SEARCH_TOKENS_FILE", DEFAULT_TOKENS_FILE),
            search_sessions_file=_env_path(
                "SEARCH_SESSIONS_FILE", DEFAULT_SEARCH_SESSIONS_FILE),
            search_sessions_dir=_env_path(
                "SEARCH_SESSIONS_DIR", DEFAULT_SEARCH_SESSIONS_DIR),
            local_sessions_dir=(BASE_DIR / "sessions").resolve(),
            search_fallback_env_file=_env_path(
                "SEARCH_FALLBACK_ENV_FILE",
                BASE_DIR.parent / "03-collection" / ".env",
            ),
            search_max_pages=search_max_pages,
            search_max_results=search_max_results,
            search_page_size=search_page_size,
            search_timeout=search_timeout,
            search_concurrency=search_concurrency,
            search_link_template=os.getenv(
                "SEARCH_LINK_TEMPLATE", "https://ble.ir/{nick}/{rid}/{date}").strip()
            or "https://ble.ir/{nick}/{rid}/{date}",
            search_private_link_template=os.getenv(
                "SEARCH_PRIVATE_LINK_TEMPLATE", "https://ble.ir/c/{peer_id}/{rid}/{date}").strip()
            or "https://ble.ir/c/{peer_id}/{rid}/{date}",
            stalk_phase2_file=_env_path(
                "STALK_PHASE2_FILE", BASE_DIR.parent / "02-common-groups" / "output" / "common_groups.json"),
            stalk_phase3_dir=_env_path(
                "STALK_PHASE3_DIR", BASE_DIR.parent / "03-collection" / "output" / "messages"),
            stalk_consent_file=_env_path(
                "STALK_CONSENT_FILE", state_dir / "consented_targets.txt"),
            stalk_page_size=stalk_page_size,
            stalk_allowed_user_ids=tuple(dict.fromkeys(stalk_allowed_user_ids)),
            initial_coins=initial_coins,
            log_level=level,
            log_file=(BASE_DIR / log_file).resolve() if log_file else LOG_DIR / "stalker-bot.log",
            log_max_bytes=max_bytes,
            log_backup_count=backups,
        )

    def api_url(self) -> str:
        """Build the bot API base URL without ever logging the token."""
        if "{token}" in self.api_base:
            return self.api_base.format(token=self.bot_token).rstrip("/")
        return self.api_base.rstrip("/")
