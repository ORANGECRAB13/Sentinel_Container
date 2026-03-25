"""Logging configuration for the Agent service."""

import os

from shared.logging import setup_logging

LOG_LEVEL = os.environ.get("LOG_LEVEL", "INFO")

logger = setup_logging(service_name="agent", level=LOG_LEVEL)
