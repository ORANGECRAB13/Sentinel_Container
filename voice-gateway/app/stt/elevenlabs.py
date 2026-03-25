"""ElevenLabs Scribe v2 Speech-to-Text provider.

Streams PCM 16kHz audio to the ElevenLabs STT WebSocket API and yields
transcripts. Requires client-side VAD (Silero) since ElevenLabs Scribe
does not provide native endpointing over the streaming interface.
"""

from __future__ import annotations

import asyncio
import base64
import json
import os
from collections.abc import AsyncIterator

import websockets
from websockets.asyncio.client import ClientConnection

from shared.models import AudioFormat, VADConfig
from app.logging_config import logger
from app.stt.base import STTProvider

ELEVENLABS_API_KEY = os.environ.get("ELEVENLABS_API_KEY", "")
ELEVENLABS_STT_MODEL = os.environ.get("ELEVENLABS_STT_MODEL", "scribe_v2")
ELEVENLABS_STT_WS_URL = os.environ.get(
    "ELEVENLABS_STT_WS_URL",
    "wss://api.elevenlabs.io/v1/speech-to-text/stream",
)
ELEVENLABS_STT_LANGUAGE = os.environ.get("ELEVENLABS_STT_LANGUAGE", "en")


class ElevenLabsSTTProvider(STTProvider):
    """ElevenLabs Scribe v2 streaming STT provider.

    Expects PCM 16-bit 16kHz mono audio. The ws_manager must convert
    from Twilio's µ-law 8kHz format before sending.

    Uses CLIENT_SIDE VAD (Silero) since the ElevenLabs streaming STT
    API does not provide utterance endpointing.
    """

    def __init__(self) -> None:
        self._ws: ClientConnection | None = None
        self._closed = False

    @property
    def input_format(self) -> AudioFormat:
        return AudioFormat.PCM_16K

    @property
    def vad_config(self) -> VADConfig:
        return VADConfig.CLIENT_SIDE

    def _build_ws_url(self) -> str:
        """Construct the ElevenLabs STT WebSocket URL."""
        params = (
            f"model_id={ELEVENLABS_STT_MODEL}"
            f"&language_code={ELEVENLABS_STT_LANGUAGE}"
        )
        return f"{ELEVENLABS_STT_WS_URL}?{params}"

    async def _connect(self) -> ClientConnection:
        """Open a WebSocket connection to ElevenLabs STT."""
        url = self._build_ws_url()
        headers = {"xi-api-key": ELEVENLABS_API_KEY}

        ws = await websockets.connect(
            url,
            additional_headers=headers,
            ping_interval=20,
            ping_timeout=10,
            close_timeout=5,
        )

        # Send initial configuration message
        init_msg = json.dumps({
            "type": "config",
            "encoding": "pcm_16000",
            "sample_rate": 16000,
        })
        await ws.send(init_msg)

        logger.info(
            "ElevenLabs STT WebSocket connected",
            extra={"model": ELEVENLABS_STT_MODEL},
        )
        return ws

    async def transcribe_stream(
        self, audio_stream: AsyncIterator[bytes]
    ) -> AsyncIterator[str]:
        """Stream PCM 16kHz audio to ElevenLabs and yield transcripts.

        The audio_stream should yield chunks that have already been
        segmented by the client-side Silero VAD — each chunk represents
        a detected utterance.

        Args:
            audio_stream: Async iterator of PCM 16-bit 16kHz audio chunks.

        Yields:
            Transcript strings from ElevenLabs Scribe.
        """
        self._ws = await self._connect()

        transcript_queue: asyncio.Queue[str | None] = asyncio.Queue()

        async def _send_audio() -> None:
            """Forward audio chunks to ElevenLabs as base64-encoded messages."""
            try:
                async for chunk in audio_stream:
                    if self._closed or self._ws is None:
                        break

                    # ElevenLabs expects base64-encoded audio in JSON messages
                    msg = json.dumps({
                        "type": "audio",
                        "audio": base64.b64encode(chunk).decode("ascii"),
                    })
                    await self._ws.send(msg)

                # Signal end of audio
                if self._ws is not None and not self._closed:
                    eos_msg = json.dumps({"type": "eos"})
                    await self._ws.send(eos_msg)
            except websockets.ConnectionClosed:
                logger.warning("ElevenLabs STT WS closed during audio send")
            except Exception:
                logger.exception("Error sending audio to ElevenLabs STT")
            finally:
                await transcript_queue.put(None)

        async def _recv_transcripts() -> None:
            """Read messages from ElevenLabs and enqueue transcripts."""
            try:
                if self._ws is None:
                    return
                async for message in self._ws:
                    if self._closed:
                        break

                    data = json.loads(message)
                    msg_type = data.get("type", "")

                    if msg_type == "transcript":
                        text = data.get("text", "").strip()
                        is_final = data.get("is_final", False)
                        if text and is_final:
                            logger.debug(
                                "ElevenLabs STT transcript",
                                extra={"transcript": text[:100]},
                            )
                            await transcript_queue.put(text)

                    elif msg_type == "error":
                        error_msg = data.get("message", "Unknown error")
                        logger.error(
                            "ElevenLabs STT error",
                            extra={"error": error_msg},
                        )

            except websockets.ConnectionClosed as exc:
                logger.warning(
                    "ElevenLabs STT WS closed during receive",
                    extra={"code": exc.code, "reason": exc.reason},
                )
            except Exception:
                logger.exception("Error receiving from ElevenLabs STT")
            finally:
                await transcript_queue.put(None)

        send_task = asyncio.create_task(_send_audio())
        recv_task = asyncio.create_task(_recv_transcripts())

        try:
            while True:
                transcript = await transcript_queue.get()
                if transcript is None:
                    break
                yield transcript
        finally:
            send_task.cancel()
            recv_task.cancel()

            for task in (send_task, recv_task):
                try:
                    await task
                except (asyncio.CancelledError, Exception):
                    pass

    async def close(self) -> None:
        """Close the ElevenLabs STT WebSocket connection."""
        self._closed = True
        if self._ws is not None:
            try:
                await self._ws.close()
            except Exception:
                logger.debug("Error closing ElevenLabs STT WS (ignored)")
            finally:
                self._ws = None
        logger.info("ElevenLabs STT provider closed")
