"""ElevenLabs WebSocket Text-to-Speech client.

Wraps a single persistent WebSocket connection to the ElevenLabs
text-to-speech streaming API. Designed to be managed by the TTSPool
for connection reuse and lifecycle management.
"""

from __future__ import annotations

import asyncio
import base64
import json
import os
import time
from collections.abc import AsyncIterator

from websockets.asyncio.client import ClientConnection, connect as ws_connect
from websockets.exceptions import ConnectionClosed

from app.logging_config import logger

ELEVENLABS_API_KEY = os.environ.get("ELEVENLABS_API_KEY", "")
ELEVENLABS_VOICE_ID = os.environ.get("ELEVENLABS_VOICE_ID", "21m00Tcm4TlvDq8ikWAM")
ELEVENLABS_MODEL_ID = os.environ.get("ELEVENLABS_TTS_MODEL_ID", "eleven_turbo_v2_5")
ELEVENLABS_TTS_WS_URL = os.environ.get(
    "ELEVENLABS_TTS_WS_URL",
    "wss://api.elevenlabs.io/v1/text-to-speech/{voice_id}/stream-input",
)
ELEVENLABS_OUTPUT_FORMAT = os.environ.get("ELEVENLABS_TTS_OUTPUT_FORMAT", "pcm_16000")
ELEVENLABS_OPTIMIZE_LATENCY = int(os.environ.get("ELEVENLABS_TTS_OPTIMIZE_LATENCY", "3"))


class TTSConnection:
    """A single WebSocket connection to ElevenLabs TTS.

    Manages the lifecycle of one persistent WebSocket. The TTSPool
    holds multiple instances of this class for concurrent use.

    Attributes:
        created_at: Unix timestamp when the connection was opened.
        is_alive: Whether the underlying WebSocket is open.
    """

    def __init__(self) -> None:
        self._ws: ClientConnection | None = None
        self.created_at: float = 0.0
        self._closed = False

    @property
    def is_alive(self) -> bool:
        """Check if the WebSocket connection is open."""
        if self._ws is None or self._closed:
            return False
        # Check actual WebSocket state — close_code is set when connection closes
        try:
            return self._ws.close_code is None
        except Exception:
            return False

    def _build_ws_url(self) -> str:
        """Construct the ElevenLabs TTS WebSocket URL."""
        base = ELEVENLABS_TTS_WS_URL.format(voice_id=ELEVENLABS_VOICE_ID)
        params = (
            f"model_id={ELEVENLABS_MODEL_ID}"
            f"&output_format={ELEVENLABS_OUTPUT_FORMAT}"
            f"&optimize_streaming_latency={ELEVENLABS_OPTIMIZE_LATENCY}"
        )
        return f"{base}?{params}"

    async def connect(self) -> None:
        """Open a WebSocket connection to ElevenLabs TTS.

        Sends the initial BOS (beginning of stream) message to prime
        the connection for text input.
        """
        url = self._build_ws_url()
        headers = {"xi-api-key": ELEVENLABS_API_KEY}

        self._ws = await ws_connect(
            url,
            additional_headers=headers,
            ping_interval=20,
            ping_timeout=10,
            close_timeout=5,
        )
        self.created_at = time.monotonic()
        self._closed = False
        await self._send_bos()

        logger.info(
            "ElevenLabs TTS WebSocket connected",
            extra={"voice_id": ELEVENLABS_VOICE_ID, "model": ELEVENLABS_MODEL_ID},
        )

    async def _send_bos(self) -> None:
        """Send beginning-of-stream message to prime the connection."""
        bos_msg = json.dumps({
            "text": " ",
            "voice_settings": {
                "stability": 0.5,
                "similarity_boost": 0.75,
                "use_speaker_boost": True,
            },
            "generation_config": {
                "chunk_length_schedule": [120, 160, 250, 290],
            },
            "xi_api_key": ELEVENLABS_API_KEY,
        })
        await self._ws.send(bos_msg)

    async def send_text(self, text: str) -> AsyncIterator[bytes]:
        """Send text and yield audio chunks from ElevenLabs.

        Sends the text in a single message and then sends a flush signal.
        Yields raw audio chunks (PCM 16kHz by default) as they arrive.

        Args:
            text: The text to synthesize.

        Yields:
            Raw audio bytes in the configured output format.
        """
        if self._ws is None or self._closed:
            raise RuntimeError("TTS connection is not open")

        # Send text chunk
        text_msg = json.dumps({
            "text": text,
            "try_trigger_generation": True,
        })
        await self._ws.send(text_msg)

        # Send flush signal to force generation of remaining audio
        flush_msg = json.dumps({
            "text": "",
            "flush": True,
        })
        await self._ws.send(flush_msg)

        # Receive audio chunks until generation is complete
        error = None
        try:
            async for message in self._ws:
                if self._closed:
                    break

                data = json.loads(message)

                if data.get("error"):
                    logger.error("ElevenLabs TTS error", extra={"error": data["error"]})
                    break

                audio_b64 = data.get("audio")
                if audio_b64:
                    audio_bytes = base64.b64decode(audio_b64)
                    if audio_bytes:
                        yield audio_bytes

                if data.get("isFinal", False):
                    break

                if data.get("normalizedAlignment") and not audio_b64:
                    break

        except ConnectionClosed as exc:
            self._closed = True
            error = exc

        if error is not None:
            raise error

        # Re-prime the connection for the next synthesis
        if not self._closed:
            try:
                await self._send_bos()
            except Exception as bos_exc:
                logger.warning(
                    "ElevenLabs TTS WS closed during re-prime",
                    extra={"error": str(bos_exc)},
                )
                self._closed = True

    async def ping(self) -> None:
        """Send a WebSocket ping for keepalive.

        Raises:
            RuntimeError: If the connection is not open.
            websockets.ConnectionClosed: If the connection dropped.
        """
        if self._ws is None or self._closed:
            raise RuntimeError("TTS connection is not open")

        pong = await self._ws.ping()
        await asyncio.wait_for(pong, timeout=5.0)

    async def close(self) -> None:
        """Close the WebSocket connection gracefully.

        Sends the EOS (end of stream) message before closing.
        """
        self._closed = True
        if self._ws is not None:
            try:
                # Send EOS to signal we're done
                eos_msg = json.dumps({"text": ""})
                await self._ws.send(eos_msg)
            except Exception:
                pass
            try:
                await self._ws.close()
            except Exception:
                logger.debug("Error closing ElevenLabs TTS WS (ignored)")
            finally:
                self._ws = None
        logger.debug("ElevenLabs TTS connection closed")
