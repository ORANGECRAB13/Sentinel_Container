"""Audio conversion utilities for the Voice Gateway.

Handles conversion between Twilio's µ-law 8kHz format and PCM 16-bit 16kHz
used by some STT providers.
"""

from __future__ import annotations

import audioop


def convert_mulaw_to_pcm16k(data: bytes) -> bytes:
    """Convert µ-law 8kHz mono audio to PCM 16-bit signed LE 16kHz mono.

    Steps:
        1. Decode µ-law to 16-bit PCM (8kHz)
        2. Resample from 8kHz to 16kHz

    Args:
        data: Raw µ-law encoded audio bytes at 8kHz sample rate.

    Returns:
        PCM 16-bit signed little-endian audio at 16kHz.
    """
    # Decode µ-law to 16-bit linear PCM (sample width = 2 bytes)
    pcm_8k = audioop.ulaw2lin(data, 2)

    # Resample from 8kHz to 16kHz (ratio 2:1 upsampling)
    # ratecv state is None for a fresh conversion
    pcm_16k, _ = audioop.ratecv(pcm_8k, 2, 1, 8000, 16000, None)

    return pcm_16k


def convert_pcm16k_to_mulaw(data: bytes) -> bytes:
    """Convert PCM 16-bit signed LE 16kHz mono to µ-law 8kHz mono.

    Steps:
        1. Resample from 16kHz to 8kHz
        2. Encode as µ-law

    Args:
        data: PCM 16-bit signed little-endian audio at 16kHz.

    Returns:
        µ-law encoded audio bytes at 8kHz sample rate.
    """
    # Resample from 16kHz to 8kHz (ratio 1:2 downsampling)
    pcm_8k, _ = audioop.ratecv(data, 2, 1, 16000, 8000, None)

    # Encode to µ-law
    mulaw_data = audioop.lin2ulaw(pcm_8k, 2)

    return mulaw_data
