"""Canned audio asset manager for fallback scenarios.

Loads and caches pre-recorded µ-law audio files from the assets/ directory
for use when TTS is unavailable or on specific call events.
"""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

from app.logging_config import logger

ASSETS_DIR = Path(os.environ.get("ASSETS_DIR", "/app/assets"))


class AssetNotFoundError(Exception):
    """Raised when a requested audio asset cannot be found."""


@lru_cache(maxsize=32)
def load_asset(name: str) -> bytes:
    """Load a raw audio asset from the assets directory.

    Assets are cached in memory after first load.

    Args:
        name: Filename of the asset (e.g. 'please_hold.raw').

    Returns:
        Raw audio bytes.

    Raises:
        AssetNotFoundError: If the asset file does not exist.
    """
    asset_path = ASSETS_DIR / name

    if not asset_path.is_file():
        raise AssetNotFoundError(f"Audio asset not found: {asset_path}")

    data = asset_path.read_bytes()
    logger.info("Loaded audio asset", extra={"asset": name, "size_bytes": len(data)})
    return data


def get_please_hold() -> bytes:
    """Return the 'please hold' canned audio (µ-law 8kHz).

    Played when the TTS pool is exhausted and the caller must wait.
    """
    return load_asset("please_hold.raw")


def get_transfer() -> bytes:
    """Return the 'transferring your call' canned audio (µ-law 8kHz).

    Played when the call is being transferred to a human agent.
    """
    return load_asset("transfer.raw")
