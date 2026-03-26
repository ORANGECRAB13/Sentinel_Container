"""Silero Voice Activity Detection wrapper.

Provides a lightweight VAD using the Silero VAD model (ONNX) for detecting
speech segments in audio. Used by STT providers that require client-side
voice activity detection (e.g. ElevenLabs Scribe).
"""

from __future__ import annotations

import os

import numpy as np

from app.logging_config import logger

VAD_THRESHOLD = float(os.environ.get("VAD_THRESHOLD", "0.5"))
VAD_MIN_SILENCE_MS = int(os.environ.get("VAD_MIN_SILENCE_MS", "300"))
VAD_SAMPLE_RATE = 16000
# Silero VAD expects 512 samples per chunk at 16kHz (32ms windows)
VAD_CHUNK_SAMPLES = 512


class SileroVAD:
    """Silero VAD wrapper for speech/non-speech classification.

    Loads the Silero VAD model and processes audio chunks to determine
    whether they contain speech. Tracks silence duration to detect
    utterance boundaries.

    Args:
        threshold: Speech probability threshold (0.0 - 1.0). Chunks with
            probability above this are classified as speech.
        min_silence_ms: Minimum silence duration in milliseconds before
            an utterance is considered finished.
        sample_rate: Audio sample rate in Hz (must be 16000 for Silero).
    """

    def __init__(
        self,
        threshold: float = VAD_THRESHOLD,
        min_silence_ms: int = VAD_MIN_SILENCE_MS,
        sample_rate: int = VAD_SAMPLE_RATE,
    ) -> None:
        self._threshold = threshold
        self._min_silence_ms = min_silence_ms
        self._sample_rate = sample_rate
        self._min_silence_samples = int(sample_rate * min_silence_ms / 1000)

        self._model, self._utils = self._load_model()
        self._silence_samples = 0
        self._is_speaking = False

        logger.info(
            "Silero VAD initialized",
            extra={
                "threshold": threshold,
                "min_silence_ms": min_silence_ms,
            },
        )

    @staticmethod
    def _load_model():
        """Load the Silero VAD model via torch hub."""
        import torch  # optional dependency — only needed for CLIENT_SIDE VAD
        model, utils = torch.hub.load(
            repo_or_dir="snakers4/silero-vad",
            model="silero_vad",
            force_reload=False,
            onnx=True,
        )
        logger.info("Silero VAD model loaded")
        return model, utils

    def reset(self) -> None:
        """Reset internal state for a new utterance / audio stream."""
        self._silence_samples = 0
        self._is_speaking = False
        self._model.reset_states()

    def process_chunk(self, audio_bytes: bytes) -> bool:
        """Process a chunk of PCM 16-bit 16kHz audio.

        Args:
            audio_bytes: Raw PCM 16-bit signed little-endian audio.
                Should be VAD_CHUNK_SAMPLES * 2 bytes (1024 bytes)
                for optimal performance, but larger chunks are split
                internally.

        Returns:
            True if the chunk contains speech, False otherwise.
        """
        import torch  # optional dependency
        # Convert bytes to float32 tensor normalized to [-1, 1]
        audio_int16 = np.frombuffer(audio_bytes, dtype=np.int16)
        audio_float = audio_int16.astype(np.float32) / 32768.0
        tensor = torch.from_numpy(audio_float)

        # Process in VAD_CHUNK_SAMPLES-sized windows
        is_speech = False

        for start in range(0, len(tensor), VAD_CHUNK_SAMPLES):
            window = tensor[start : start + VAD_CHUNK_SAMPLES]

            # Pad the last window if it's too short
            if len(window) < VAD_CHUNK_SAMPLES:
                padded = torch.zeros(VAD_CHUNK_SAMPLES)
                padded[: len(window)] = window
                window = padded

            speech_prob = self._model(window, self._sample_rate).item()

            if speech_prob >= self._threshold:
                is_speech = True
                self._silence_samples = 0
                self._is_speaking = True
            else:
                self._silence_samples += len(window)

        return is_speech

    def is_utterance_complete(self) -> bool:
        """Check whether the current utterance has ended.

        Returns True if the speaker was speaking and has now been silent
        for at least ``min_silence_ms`` milliseconds.
        """
        if not self._is_speaking:
            return False
        return self._silence_samples >= self._min_silence_samples

    @property
    def is_speaking(self) -> bool:
        """Whether the VAD currently detects ongoing speech."""
        return self._is_speaking and self._silence_samples < self._min_silence_samples
