"""Deepgram Nova 2 Speech-to-Text provider.

Streams raw µ-law 8kHz audio to Deepgram's real-time WebSocket API
and yields final transcripts. Uses Deepgram's native endpointing for
utterance boundary detection (no client-side VAD needed).
"""

from __future__ import annotations

import asyncio
import json
import os
from collections.abc import AsyncIterator

import websockets
from websockets.asyncio.client import ClientConnection

from shared.models import AudioFormat, VADConfig
from app.logging_config import logger
from app.stt.base import STTProvider

DEEPGRAM_API_KEY = os.environ.get("DEEPGRAM_API_KEY", "")
DEEPGRAM_ENDPOINTING_MS = int(os.environ.get("DEEPGRAM_ENDPOINTING_MS", "500"))
DEEPGRAM_MODEL = os.environ.get("DEEPGRAM_MODEL", "nova-2")
DEEPGRAM_LANGUAGE = os.environ.get("DEEPGRAM_LANGUAGE", "en-US")
DEEPGRAM_WS_URL = os.environ.get(
    "DEEPGRAM_WS_URL", "wss://api.deepgram.com/v1/listen"
)


class DeepgramSTTProvider(STTProvider):
    """Deepgram Nova 2 streaming STT provider.

    Sends µ-law 8kHz audio directly to Deepgram (no format conversion).
    Uses Deepgram's built-in endpointing for utterance segmentation.
    """

    def __init__(self) -> None:
        self._ws: ClientConnection | None = None
        self._closed = False

    @property
    def input_format(self) -> AudioFormat:
        return AudioFormat.MULAW_8K

    @property
    def vad_config(self) -> VADConfig:
        return VADConfig.PROVIDER_NATIVE

    def _build_ws_url(self) -> str:
        """Construct the Deepgram streaming WebSocket URL with query params."""
        params = (
            f"model={DEEPGRAM_MODEL}"
            f"&language={DEEPGRAM_LANGUAGE}"
            f"&encoding=mulaw"
            f"&sample_rate=8000"
            f"&channels=1"
            f"&endpointing={DEEPGRAM_ENDPOINTING_MS}"
            f"&interim_results=false"
            f"&utterance_end_ms=1500"
            f"&vad_events=true"
            f"&punctuate=true"
            f"&smart_format=true"
        )
        return f"{DEEPGRAM_WS_URL}?{params}"

    async def _connect(self) -> ClientConnection:
        """Open a WebSocket connection to Deepgram."""
        url = self._build_ws_url()
        headers = {"Authorization": f"Token {DEEPGRAM_API_KEY}"}

        ws = await websockets.connect(
            url,
            additional_headers=headers,
            ping_interval=20,
            ping_timeout=10,
            close_timeout=5,
        )
        logger.info(
            "Deepgram WebSocket connected",
            extra={"model": DEEPGRAM_MODEL, "endpointing_ms": DEEPGRAM_ENDPOINTING_MS},
        )
        return ws

    async def transcribe_stream(
        self, audio_stream: AsyncIterator[bytes]
    ) -> AsyncIterator[str]:
        """Stream µ-law audio to Deepgram and yield final transcripts.

        Args:
            audio_stream: Async iterator of µ-law 8kHz audio chunks.

        Yields:
            Final transcript strings from Deepgram.
        """
        self._ws = await self._connect()

        recv_task: asyncio.Task | None = None
        transcript_queue: asyncio.Queue[str | None] = asyncio.Queue()

        async def _send_audio() -> None:
            """Forward audio chunks to Deepgram, then send close signal."""
            try:
                async for chunk in audio_stream:
                    if self._closed or self._ws is None:
                        break
                    await self._ws.send(chunk)

                # Signal Deepgram that no more audio is coming
                if self._ws is not None and not self._closed:
                    close_msg = json.dumps({"type": "CloseStream"})
                    await self._ws.send(close_msg)
            except websockets.ConnectionClosed:
                logger.warning("Deepgram WS closed during audio send")
            except Exception:
                logger.exception("Error sending audio to Deepgram")
            finally:
                await transcript_queue.put(None)

        async def _recv_transcripts() -> None:
            """Read messages from Deepgram and enqueue final transcripts."""
            try:
                if self._ws is None:
                    return
                async for message in self._ws:
                    if self._closed:
                        break
                    data = json.loads(message)
                    msg_type = data.get("type", "")

                    if msg_type == "Results":
                        is_final = data.get("is_final", False)
                        if is_final:
                            channel = data.get("channel", {})
                            alternatives = channel.get("alternatives", [])
                            if alternatives:
                                transcript = alternatives[0].get("transcript", "").strip()
                                if transcript:
                                    logger.debug(
                                        "Deepgram final transcript",
                                        extra={"transcript": transcript[:100]},
                                    )
                                    await transcript_queue.put(transcript)

                    elif msg_type == "Metadata":
                        logger.debug(
                            "Deepgram metadata",
                            extra={"request_id": data.get("request_id")},
                        )

                    elif msg_type == "UtteranceEnd":
                        logger.debug("Deepgram utterance end event")

            except websockets.ConnectionClosed as exc:
                logger.warning(
                    "Deepgram WS closed during receive",
                    extra={"code": exc.code, "reason": exc.reason},
                )
            except Exception:
                logger.exception("Error receiving from Deepgram")
            finally:
                await transcript_queue.put(None)

        # Run sender and receiver concurrently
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
            if recv_task is not None:
                recv_task.cancel()

            # Suppress CancelledError from tasks
            for task in (send_task, recv_task):
                if task is not None:
                    try:
                        await task
                    except (asyncio.CancelledError, Exception):
                        pass

    async def close(self) -> None:
        """Close the Deepgram WebSocket connection."""
        self._closed = True
        if self._ws is not None:
            try:
                await self._ws.close()
            except Exception:
                logger.debug("Error closing Deepgram WS (ignored)")
            finally:
                self._ws = None
        logger.info("Deepgram STT provider closed")
