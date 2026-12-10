"""Configuração de logs: console + arquivo rotativo com horário de cada evento."""
from __future__ import annotations

import logging
import logging.handlers
from datetime import datetime
from pathlib import Path

FMT = "%(asctime)s.%(msecs)03d | %(levelname)-7s | %(name)-10s | %(message)s"
DATEFMT = "%Y-%m-%d %H:%M:%S"


def setup_logging(level: str = "INFO", log_dir: str | Path = "logs", console: bool = True,
                  file_prefix: str = "farm") -> Path:
    log_dir = Path(log_dir)
    log_dir.mkdir(parents=True, exist_ok=True)
    log_file = log_dir / f"{file_prefix}_{datetime.now():%Y%m%d_%H%M%S}.log"

    root = logging.getLogger("dmo")
    root.setLevel(getattr(logging, str(level).upper(), logging.INFO))
    root.handlers.clear()
    root.propagate = False
    formatter = logging.Formatter(FMT, DATEFMT)

    fh = logging.handlers.RotatingFileHandler(log_file, maxBytes=5_000_000, backupCount=5, encoding="utf-8")
    fh.setFormatter(formatter)
    root.addHandler(fh)
    if console:
        ch = logging.StreamHandler()
        ch.setFormatter(formatter)
        root.addHandler(ch)
    return log_file


def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(f"dmo.{name}")
