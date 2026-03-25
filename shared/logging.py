"""Structured JSON logging for all Sentinel services."""

import logging
import sys

from pythonjsonlogger import jsonlogger


def setup_logging(service_name: str, level: str = "INFO") -> logging.Logger:
    """Configure structured JSON logging for a service.

    Args:
        service_name: Name of the service (voice-gateway, agent, llm, benchmark).
        level: Log level string.

    Returns:
        Configured logger instance.
    """
    logger = logging.getLogger(service_name)
    logger.setLevel(getattr(logging, level.upper(), logging.INFO))

    if logger.handlers:
        return logger

    handler = logging.StreamHandler(sys.stdout)

    class SentinelFormatter(jsonlogger.JsonFormatter):
        def add_fields(self, log_record, record, message_dict):
            super().add_fields(log_record, record, message_dict)
            log_record["service"] = service_name
            log_record["level"] = record.levelname
            if not log_record.get("timestamp"):
                log_record["timestamp"] = self.formatTime(record)

    formatter = SentinelFormatter(
        fmt="%(timestamp)s %(level)s %(service)s %(message)s",
        rename_fields={"message": "message"},
    )
    handler.setFormatter(formatter)
    logger.addHandler(handler)
    logger.propagate = False

    return logger
