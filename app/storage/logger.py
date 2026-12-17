"""Logging MacroFlow: ke file harian di folder logs dan ke panel log UI."""
from __future__ import annotations

import logging
import sys
from datetime import date
from pathlib import Path

ROOT_LOGGER = "macroflow"
LOG_FORMAT = "%(asctime)s [%(levelname)s] %(name)s: %(message)s"
_HANDLER_TAG = "_macroflow_handler"

LEVEL_LABELS = {
    logging.DEBUG: "DEBUG",
    logging.INFO: "INFO",
    logging.WARNING: "PERINGATAN",
    logging.ERROR: "ERROR",
    logging.CRITICAL: "FATAL",
}


def setup_logging(logs_dir: Path, level: str = "INFO") -> Path:
    """Siapkan logger 'macroflow'. Aman dipanggil berulang. Mengembalikan path file log."""
    logs_dir = Path(logs_dir)
    logs_dir.mkdir(parents=True, exist_ok=True)
    log_file = logs_dir / f"macroflow_{date.today():%Y-%m-%d}.log"

    logger = logging.getLogger(ROOT_LOGGER)
    logger.setLevel(getattr(logging, str(level).upper(), logging.INFO))
    logger.propagate = False
    for handler in list(logger.handlers):
        if getattr(handler, _HANDLER_TAG, False):
            logger.removeHandler(handler)
            handler.close()

    file_handler = logging.FileHandler(log_file, encoding="utf-8")
    file_handler.setFormatter(logging.Formatter(LOG_FORMAT))
    setattr(file_handler, _HANDLER_TAG, True)
    logger.addHandler(file_handler)

    if not getattr(sys, "frozen", False) and sys.stderr is not None:
        console = logging.StreamHandler(sys.stderr)
        console.setFormatter(logging.Formatter(LOG_FORMAT))
        setattr(console, _HANDLER_TAG, True)
        logger.addHandler(console)
    return log_file


def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(f"{ROOT_LOGGER}.{name}")
