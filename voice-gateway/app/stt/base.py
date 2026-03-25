"""Abstract base class for Speech-to-Text providers."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import AsyncIterator

from shared.models import AudioFormat, VADConfig


class STTProvider(ABC):
    """Base interface for all STT providers.

    Each provider declares its required input audio format and VAD strategy,
    allowing the ws_manager to handle audio conversion and voice activity
    detection appropriately.
    """

    @property
    @abstractmethod
    def input_format(self) -> AudioFormat:
        """The audio format this provider expects.

        Returns:
            AudioFormat.MULAW_8K if the provider accepts raw µ-law 8kHz,
            AudioFormat.PCM_16K if conversion is needed.
        """
        ...

    @property
    @abstractmethod
    def vad_config(self) -> VADConfig:
        """The VAD strategy for this provider.

        Returns:
            VADConfig.PROVIDER_NATIVE if the provider handles endpointing,
            VADConfig.CLIENT_SIDE if we must run local VAD (e.g. Silero).
        """
        ...

    @abstractmethod
    async def transcribe_stream(
        self, audio_stream: AsyncIterator[bytes]
    ) -> AsyncIterator[str]:
        """Stream audio to the provider and yield transcription results.

        Args:
            audio_stream: Async iterator of audio chunks in the format
                specified by ``input_format``.

        Yields:
            Final transcript strings as they become available.
        """
        ...

    @abstractmethod
    async def close(self) -> None:
        """Release resources held by the provider (WebSocket connections, etc.)."""
        ...
