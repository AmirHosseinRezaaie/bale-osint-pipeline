"""Privacy-conscious console and rotating-file logging for Phase 05."""
from __future__ import annotations

import logging
import logging.handlers
from pathlib import Path


def configure_logging(
    log_file: Path,
    level: str = "INFO",
    max_bytes: int = 2_000_000,
    backup_count: int = 5,
) -> logging.Logger:
    log_file.parent.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger("bale_join_manager")
    logger.handlers.clear()
    logger.setLevel(getattr(logging, level))
    logger.propagate = False

    formatter = logging.Formatter(
        "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    file_handler = logging.handlers.RotatingFileHandler(
        log_file, maxBytes=max_bytes, backupCount=backup_count, encoding="utf-8"
    )
    file_handler.setFormatter(formatter)
    console_handler = logging.StreamHandler()
    console_handler.setFormatter(formatter)
    logger.addHandler(file_handler)
    logger.addHandler(console_handler)
    return logger
