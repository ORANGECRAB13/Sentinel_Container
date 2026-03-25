"""Logging configuration for the Voice Gateway service."""

import os

from shared.logging import setup_logging

LOG_LEVEL = os.environ.get("LOG_LEVEL", "INFO")

logger = setup_logging("voice-gateway", level=LOG_LEVEL)
