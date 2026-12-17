"""Long-polling runner for the Stalker bot."""
from __future__ import annotations

import logging
import time
from typing import Any

from .api import BaleBotAPI, BotAPIError
from .handlers import BotHandlers


class BotRunner:
    def __init__(self, api: BaleBotAPI, handlers: BotHandlers,
                 logger: logging.Logger, *, poll_timeout: float = 30.0):
        self.api = api
        self.handlers = handlers
        self.logger = logger
        self.poll_timeout = poll_timeout

    def run_forever(self, *, max_updates: int = 0) -> None:
        """Poll forever (or for a bounded smoke test when max_updates > 0)."""
        offset: int | None = None
        handled = 0
        backoff = 1.0
        while True:
            try:
                updates = self.api.get_updates(offset, timeout=self.poll_timeout)
                backoff = 1.0
            except BotAPIError as exc:
                self.logger.warning("getUpdates failed (%s); retrying in %.0fs",
                                    type(exc).__name__, backoff)
                time.sleep(backoff)
                backoff = min(backoff * 2, 30.0)
                continue
            for update in updates:
                update_id = update.get("update_id")
                if isinstance(update_id, int):
                    offset = update_id + 1
                self.handlers.handle_update(update)
                handled += 1
                if max_updates and handled >= max_updates:
                    self.logger.info("Reached max_updates; stopping runner")
                    return
            if not updates:
                # Long polling normally blocks; this guards non-blocking APIs.
                time.sleep(0.2)
