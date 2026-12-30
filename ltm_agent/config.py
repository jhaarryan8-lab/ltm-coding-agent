"""Configuration and structured logging for ltm-coding-agent."""

from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class AgentConfig:
    """Runtime configuration loaded from environment variables or defaults."""

    db_path: Path = Path(os.getenv("LTM_DB_PATH", "ltm_agent.db"))
    model_version: str = os.getenv("LTM_MODEL_VERSION", "ltm-agent-v1")
    log_level: str = os.getenv("LTM_LOG_LEVEL", "INFO")


class JsonFormatter(logging.Formatter):
    """Structured JSON log formatter for production observability."""

    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "timestamp": self.formatTime(record, "%Y-%m-%dT%H:%M:%SZ"),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload)


def configure_logging(level: str = "INFO") -> logging.Logger:
    """Configure and return the package root logger."""
    logger = logging.getLogger("ltm_agent")
    logger.setLevel(getattr(logging, level.upper(), logging.INFO))
    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(JsonFormatter())
        logger.addHandler(handler)
    return logger
