import json
import logging
from typing import Any


_STANDARD_LOG_RECORD_ATTRS = frozenset({
    "args",
    "asctime",
    "created",
    "exc_info",
    "exc_text",
    "filename",
    "funcName",
    "levelname",
    "levelno",
    "lineno",
    "module",
    "msecs",
    "message",
    "msg",
    "name",
    "pathname",
    "process",
    "processName",
    "relativeCreated",
    "stack_info",
    "taskName",
    "thread",
    "threadName",
})


class StructuredLogFormatter(logging.Formatter):
    """Format log records with structured key-value context fields."""

    def format(self, record: logging.LogRecord) -> str:
        base_message = super().format(record)
        extra_fields: dict[str, Any] = {
            key: value
            for key, value in record.__dict__.items()
            if key not in _STANDARD_LOG_RECORD_ATTRS and not key.startswith("_")
        }
        if not extra_fields:
            return base_message

        serialized = json.dumps(extra_fields, default=str, ensure_ascii=False)
        return f"{base_message} | context={serialized}"


def configure_logging(level: int | str = logging.INFO) -> None:
    """Configure structured root logging if no handlers are attached yet."""
    root_logger = logging.getLogger()
    if not root_logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(
            StructuredLogFormatter(
                fmt="%(asctime)s %(levelname)s [%(name)s] %(message)s"
            )
        )
        root_logger.addHandler(handler)
    root_logger.setLevel(level)


def get_logger(name: str) -> logging.Logger:
    """Return an application logger for the given module name."""
    return logging.getLogger(name)
