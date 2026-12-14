"""Logging setup for Obsidian Clipper (stdlib only)."""

from __future__ import annotations

import json
import logging
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

_TEXT_FORMAT = "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s"


class _JsonFormatter(logging.Formatter):
    """One JSON object per line: ts, level, logger, msg (+ exc on errors)."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, object] = {
            "ts": self.formatTime(record, self.datefmt),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
        }
        if record.exc_info:
            payload["exc"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False)


def _level(value: str | int) -> int:
    return value if isinstance(value, int) else getattr(logging, value.upper())


def setup_logging(
    level: str | int = "WARNING",
    log_file: Path | str | None = None,
    json_format: bool = False,
) -> None:
    """Configure the ``obsidian_clipper`` logger.

    Args:
        level: Console log level.
        log_file: Optional rotating log file (5 MB x 3). It always records at
            least INFO, so hotkey-launched failures are kept even when the
            console is quiet.
        json_format: Emit structured JSON lines instead of text.
    """
    console_level = _level(level)
    logger = logging.getLogger("obsidian_clipper")
    logger.handlers.clear()
    formatter: logging.Formatter = (
        _JsonFormatter() if json_format else logging.Formatter(_TEXT_FORMAT)
    )

    console = logging.StreamHandler(sys.stderr)
    console.setLevel(console_level)
    console.setFormatter(formatter)
    logger.addHandler(console)
    effective = console_level

    if log_file:
        log_path = Path(log_file)
        log_path.parent.mkdir(parents=True, exist_ok=True)
        file_handler = RotatingFileHandler(
            log_path, maxBytes=5 * 1024 * 1024, backupCount=3
        )
        file_level = min(logging.INFO, console_level)
        file_handler.setLevel(file_level)
        file_handler.setFormatter(formatter)
        logger.addHandler(file_handler)
        effective = min(effective, file_level)

    logger.setLevel(effective)
