"""Per-call WebSocket handler — core orchestration for voice calls.

Manages the full lifecycle of a single Twilio Media Stream call:
Twilio audio -> STT -> Agent LLM (SSE) -> TTS -> Twilio audio.
"""

from __future__ import annotations

import asyncio
import base64
import json
import os
import re
from collections.abc import AsyncIterator

import httpx
from httpx_sse import aconnect_sse
from fastapi import WebSocket, WebSocketDisconnect

from shared.models import (
    Action,
    AudioFormat,
    InferEvent,
    InferRequest,
    VADConfig,
)
from app.audio import convert_mulaw_to_pcm16k, convert_pcm16k_to_mulaw
from app.fallback import get_please_hold, get_transfer
from app.logging_config import logger
from app.stt.base import STTProvider
from app.stt.deepgram import DeepgramSTTProvider
from app.stt.elevenlabs import ElevenLabsSTTProvider
from app.tts.pool import PoolExhaustedError, TTSPool
from app.tts.elevenlabs import TTSConnection
from app import actions as action_handler

# --- Configuration ---
STT_PROVIDER_NAME = os.environ.get("STT_PROVIDER", "deepgram")
STT_FALLBACK_PROVIDER_NAME = os.environ.get("STT_FALLBACK_PROVIDER", "")
AGENT_SERVICE_URL = os.environ.get("AGENT_SERVICE_URL", "http://agent:8081")
LLM_TIMEOUT_SECS = float(os.environ.get("LLM_TIMEOUT_SECS", "30.0"))

# Sentence boundary pattern: .!? followed by whitespace or end of string
_SENTENCE_BOUNDARY = re.compile(r"[.!?](?:\s|$)")


def _create_stt_provider(name: str) -> STTProvider:
    """Create an STT provider by name."""
    if name == "deepgram":
        return DeepgramSTTProvider()
    elif name == "elevenlabs":
        return ElevenLabsSTTProvider()
    else:
        raise ValueError(f"Unknown STT provider: {name}")


class _AudioStreamAdapter:
    """Adapts Twilio WebSocket audio messages into an async iterator of bytes.

    Optionally converts µ-law 8kHz to PCM 16kHz depending on the target
    format, and runs client-side VAD if required.
    """

    def __init__(
        self,
        target_format: AudioFormat,
        vad_config: VADConfig,
    ) -> None:
        self._target_format = target_format
        self._vad = None
        self._queue: asyncio.Queue[bytes | None] = asyncio.Queue()
        self._utterance_buffer = bytearray()
        self._use_vad = vad_config == VADConfig.CLIENT_SIDE

        if self._use_vad:
            try:
                from app.vad.silero import SileroVAD  # requires torch
                self._vad = SileroVAD()
            except ImportError:
                logger.warning(
                    "torch/silero-vad not installed; client-side VAD disabled — "
                    "falling back to raw audio passthrough"
                )
                self._use_vad = False

    def feed(self, mulaw_audio: bytes) -> None:
        """Feed raw µ-law audio from Twilio into the adapter.

        Handles format conversion and VAD segmentation.
        """
        if self._target_format == AudioFormat.PCM_16K:
            audio = convert_mulaw_to_pcm16k(mulaw_audio)
        else:
            audio = mulaw_audio

        if self._use_vad and self._vad is not None:
            is_speech = self._vad.process_chunk(audio)

            if is_speech or self._vad.is_speaking:
                self._utterance_buffer.extend(audio)
            elif self._vad.is_utterance_complete() and self._utterance_buffer:
                # Utterance finished — enqueue the complete utterance
                self._queue.put_nowait(bytes(self._utterance_buffer))
                self._utterance_buffer.clear()
                self._vad.reset()
        else:
            # No VAD — pass through directly
            self._queue.put_nowait(audio)

    def close(self) -> None:
        """Signal end of audio stream."""
        # Flush any remaining VAD buffer
        if self._utterance_buffer:
            self._queue.put_nowait(bytes(self._utterance_buffer))
            self._utterance_buffer.clear()
        self._queue.put_nowait(None)

    async def __aiter__(self) -> AsyncIterator[bytes]:
        while True:
            chunk = await self._queue.get()
            if chunk is None:
                break
            yield chunk


async def _stream_agent_response(
    call_sid: str,
    transcript: str,
    http_client: httpx.AsyncClient,
) -> AsyncIterator[InferEvent]:
    """POST transcript to agent /infer as SSE and yield InferEvents.

    Args:
        call_sid: The Twilio Call SID.
        transcript: The user's speech transcript.
        http_client: Shared HTTP client.

    Yields:
        InferEvent objects parsed from the SSE stream.
    """
    request = InferRequest(call_sid=call_sid, transcript=transcript, stream=True)

    async with aconnect_sse(
        http_client,
        "POST",
        f"{AGENT_SERVICE_URL}/infer",
        json=request.model_dump(),
        headers={"Accept": "text/event-stream"},
    ) as event_source:
        async for sse in event_source.aiter_sse():
            if sse.data:
                try:
                    event = InferEvent.model_validate_json(sse.data)
                    yield event
                except Exception:
                    logger.warning(
                        "Failed to parse SSE event",
                        extra={"data": sse.data[:200]},
                    )


def _extract_sentences(buffer: str) -> tuple[list[str], str]:
    """Split accumulated text into complete sentences and a remainder.

    A sentence ends at a '.', '!' or '?' that is followed by whitespace
    or is at the end of the buffer.

    Returns:
        (list_of_complete_sentences, remaining_text)
    """
    sentences: list[str] = []
    last_end = 0

    for match in _SENTENCE_BOUNDARY.finditer(buffer):
        end_pos = match.end()
        sentence = buffer[last_end:end_pos].strip()
        if sentence:
            sentences.append(sentence)
        last_end = end_pos

    remainder = buffer[last_end:].strip()
    return sentences, remainder


async def _send_mulaw_to_twilio(
    websocket: WebSocket,
    audio_bytes: bytes,
    stream_sid: str,
) -> None:
    """Send µ-law audio back to Twilio via the Media Stream WebSocket.

    Args:
        websocket: The Twilio WebSocket connection.
        audio_bytes: Raw µ-law 8kHz audio bytes.
        stream_sid: The Twilio Stream SID for the media event.
    """
    # Twilio expects base64-encoded audio in media messages
    payload = base64.b64encode(audio_bytes).decode("ascii")
    media_msg = json.dumps({
        "event": "media",
        "streamSid": stream_sid,
        "media": {
            "payload": payload,
        },
    })
    await websocket.send_text(media_msg)


async def handle_call(websocket: WebSocket, app_state: dict) -> None:
    """Handle a single Twilio Media Stream call.

    This is the main orchestration function for one call. It:
    1. Accepts the Twilio WS and extracts call metadata
    2. Selects STT provider, acquires TTS connection
    3. Runs the audio -> STT -> Agent -> TTS -> audio pipeline
    4. Handles errors, fallbacks, and cleanup

    Args:
        websocket: The FastAPI WebSocket from the /ws/call endpoint.
        app_state: Application state containing the TTS pool.
    """
    await websocket.accept()

    tts_pool: TTSPool = app_state["tts_pool"]
    call_sid: str | None = None
    stream_sid: str | None = None
    stt_provider: STTProvider | None = None
    tts_conn: TTSConnection | None = None
    http_client: httpx.AsyncClient | None = None

    try:
        # ---- Phase 1: Wait for Twilio 'connected' and 'start' events ----
        call_sid, stream_sid = await _wait_for_call_start(websocket)

        logger.info(
            "Call started",
            extra={"call_sid": call_sid, "stream_sid": stream_sid},
        )

        # ---- Phase 2: Initialize providers ----
        stt_provider = _create_stt_provider(STT_PROVIDER_NAME)

        try:
            tts_conn = await tts_pool.acquire()
        except PoolExhaustedError:
            logger.warning(
                "TTS pool exhausted, playing hold audio",
                extra={"call_sid": call_sid},
            )
            hold_audio = get_please_hold()
            await _send_mulaw_to_twilio(websocket, hold_audio, stream_sid)
            # Try once more after a brief wait
            await asyncio.sleep(2.0)
            try:
                tts_conn = await tts_pool.acquire()
            except PoolExhaustedError:
                logger.error(
                    "TTS pool still exhausted after retry",
                    extra={"call_sid": call_sid},
                )
                return

        http_client = httpx.AsyncClient(timeout=httpx.Timeout(LLM_TIMEOUT_SECS))

        # ---- Phase 3: Run the main audio pipeline ----
        await _run_pipeline(
            websocket=websocket,
            call_sid=call_sid,
            stream_sid=stream_sid,
            stt_provider=stt_provider,
            tts_conn=tts_conn,
            tts_pool=tts_pool,
            http_client=http_client,
        )

    except WebSocketDisconnect:
        logger.info("Call disconnected (hangup)", extra={"call_sid": call_sid})
    except Exception:
        logger.exception("Unhandled error in call handler", extra={"call_sid": call_sid})
    finally:
        # ---- Cleanup ----
        if stt_provider is not None:
            try:
                await stt_provider.close()
            except Exception:
                pass

        if tts_conn is not None:
            try:
                await tts_pool.release(tts_conn)
            except Exception:
                pass

        if http_client is not None:
            try:
                await http_client.aclose()
            except Exception:
                pass

        logger.info("Call handler cleanup complete", extra={"call_sid": call_sid})


async def _wait_for_call_start(websocket: WebSocket) -> tuple[str, str]:
    """Wait for Twilio's 'connected' and 'start' events.

    Returns:
        (call_sid, stream_sid) extracted from the start event.
    """
    call_sid = ""
    stream_sid = ""

    # Twilio sends 'connected' then 'start' at the beginning of a stream
    for _ in range(10):  # guard against unexpected messages
        raw = await asyncio.wait_for(websocket.receive_text(), timeout=15.0)
        msg = json.loads(raw)
        event = msg.get("event", "")

        if event == "connected":
            logger.debug("Twilio connected event received")

        elif event == "start":
            start_data = msg.get("start", {})
            call_sid = start_data.get("callSid", "")
            stream_sid = msg.get("streamSid", "")
            return call_sid, stream_sid

    raise RuntimeError("Did not receive Twilio 'start' event within expected messages")


async def _run_pipeline(
    websocket: WebSocket,
    call_sid: str,
    stream_sid: str,
    stt_provider: STTProvider,
    tts_conn: TTSConnection,
    tts_pool: TTSPool,
    http_client: httpx.AsyncClient,
) -> None:
    """Run the main audio processing pipeline for a call.

    Receives audio from Twilio, transcribes via STT, sends to agent,
    synthesizes responses via TTS, and streams audio back.
    """
    audio_adapter = _AudioStreamAdapter(
        target_format=stt_provider.input_format,
        vad_config=stt_provider.vad_config,
    )

    # Task: receive audio from Twilio and feed to adapter
    recv_task = asyncio.create_task(
        _receive_twilio_audio(websocket, audio_adapter, call_sid)
    )

    # Task: run STT and process transcripts
    process_task = asyncio.create_task(
        _process_transcripts(
            stt_provider=stt_provider,
            audio_adapter=audio_adapter,
            websocket=websocket,
            call_sid=call_sid,
            stream_sid=stream_sid,
            tts_conn=tts_conn,
            tts_pool=tts_pool,
            http_client=http_client,
        )
    )

    # Wait for either task to finish (hangup or error)
    done, pending = await asyncio.wait(
        {recv_task, process_task},
        return_when=asyncio.FIRST_COMPLETED,
    )

    for task in pending:
        task.cancel()
        try:
            await task
        except (asyncio.CancelledError, Exception):
            pass

    # Re-raise exceptions from completed tasks
    for task in done:
        if task.exception() is not None:
            exc = task.exception()
            if not isinstance(exc, (WebSocketDisconnect, asyncio.CancelledError)):
                raise exc


async def _receive_twilio_audio(
    websocket: WebSocket,
    audio_adapter: _AudioStreamAdapter,
    call_sid: str,
) -> None:
    """Receive audio events from the Twilio WebSocket.

    Extracts base64-encoded µ-law audio from 'media' events and feeds
    it to the audio adapter. Exits on 'stop' event or disconnect.
    """
    try:
        while True:
            raw = await websocket.receive_text()
            msg = json.loads(raw)
            event = msg.get("event", "")

            if event == "media":
                payload = msg.get("media", {}).get("payload", "")
                if payload:
                    audio_bytes = base64.b64decode(payload)
                    audio_adapter.feed(audio_bytes)

            elif event == "stop":
                logger.info("Twilio stop event received", extra={"call_sid": call_sid})
                break

            elif event == "mark":
                # Acknowledgement of a mark we sent — no action needed
                pass

    except WebSocketDisconnect:
        logger.info("Twilio WS disconnected", extra={"call_sid": call_sid})
    finally:
        audio_adapter.close()


async def _process_transcripts(
    stt_provider: STTProvider,
    audio_adapter: _AudioStreamAdapter,
    websocket: WebSocket,
    call_sid: str,
    stream_sid: str,
    tts_conn: TTSConnection,
    tts_pool: TTSPool,
    http_client: httpx.AsyncClient,
) -> None:
    """Consume STT transcripts and run the agent + TTS pipeline.

    For each transcript:
    1. Stream it to the agent service as SSE
    2. Accumulate deltas until sentence boundaries
    3. Send complete sentences to TTS
    4. Convert TTS audio to µ-law and send to Twilio
    5. Handle any actions from the agent
    """
    fallback_attempted = False

    try:
        async for transcript in stt_provider.transcribe_stream(audio_adapter):
            if not transcript:
                continue

            logger.info(
                "Transcript received",
                extra={"call_sid": call_sid, "transcript": transcript[:200]},
            )

            await _handle_transcript(
                transcript=transcript,
                websocket=websocket,
                call_sid=call_sid,
                stream_sid=stream_sid,
                tts_conn=tts_conn,
                http_client=http_client,
            )

    except Exception as exc:
        logger.error(
            "STT provider error",
            extra={"call_sid": call_sid, "provider": STT_PROVIDER_NAME, "error": str(exc)},
        )

        # STT failed — play transfer audio and initiate transfer
        # NOTE: A full fallback would require re-wiring the audio receive
        # task to feed a new adapter. For the MVP, we gracefully transfer.
        if STT_FALLBACK_PROVIDER_NAME and not fallback_attempted:
            fallback_attempted = True
            logger.warning(
                "STT failed, triggering graceful transfer",
                extra={"call_sid": call_sid, "provider": STT_PROVIDER_NAME},
            )

        try:
            transfer_audio = get_transfer()
            await _send_mulaw_to_twilio(websocket, transfer_audio, stream_sid)
            from app import actions as action_mod
            timeout_action = Action(
                type="transfer",
                department="General Enquiries",
                reason=f"STT provider failure ({STT_PROVIDER_NAME})",
            )
            await action_mod.handle_action(
                action=timeout_action,
                call_sid=call_sid,
                http_client=http_client,
            )
        except Exception:
            logger.exception(
                "Failed to execute STT fallback transfer",
                extra={"call_sid": call_sid},
            )


async def _handle_transcript(
    transcript: str,
    websocket: WebSocket,
    call_sid: str,
    stream_sid: str,
    tts_conn: TTSConnection,
    http_client: httpx.AsyncClient,
) -> None:
    """Process a single transcript through the agent -> TTS pipeline."""
    text_buffer = ""
    pending_action: Action | None = None

    try:
        async for event in _stream_agent_response(call_sid, transcript, http_client):
            if event.delta:
                text_buffer += event.delta

                # Check for sentence boundaries
                sentences, text_buffer = _extract_sentences(text_buffer)

                for sentence in sentences:
                    await _synthesize_and_send(
                        sentence=sentence,
                        tts_conn=tts_conn,
                        websocket=websocket,
                        stream_sid=stream_sid,
                        call_sid=call_sid,
                    )

            if event.action is not None:
                pending_action = event.action

            if event.done:
                break

        # Flush any remaining text in the buffer
        if text_buffer.strip():
            await _synthesize_and_send(
                sentence=text_buffer.strip(),
                tts_conn=tts_conn,
                websocket=websocket,
                stream_sid=stream_sid,
                call_sid=call_sid,
            )

        # Execute any pending action
        if pending_action is not None:
            if pending_action.type == "transfer":
                # Play transfer audio before executing
                transfer_audio = get_transfer()
                await _send_mulaw_to_twilio(websocket, transfer_audio, stream_sid)

            await action_handler.handle_action(
                action=pending_action,
                call_sid=call_sid,
                http_client=http_client,
            )

    except httpx.TimeoutException:
        logger.error(
            "Agent service timeout",
            extra={"call_sid": call_sid, "timeout_secs": LLM_TIMEOUT_SECS},
        )
        # Play transfer audio and initiate transfer
        transfer_audio = get_transfer()
        await _send_mulaw_to_twilio(websocket, transfer_audio, stream_sid)

        timeout_action = Action(
            type="transfer",
            department="default",
            reason="LLM timeout",
        )
        await action_handler.handle_action(
            action=timeout_action,
            call_sid=call_sid,
            http_client=http_client,
        )

    except PoolExhaustedError:
        logger.warning(
            "TTS pool exhausted during synthesis",
            extra={"call_sid": call_sid},
        )
        hold_audio = get_please_hold()
        await _send_mulaw_to_twilio(websocket, hold_audio, stream_sid)


async def _synthesize_and_send(
    sentence: str,
    tts_conn: TTSConnection,
    websocket: WebSocket,
    stream_sid: str,
    call_sid: str,
) -> None:
    """Synthesize a sentence via TTS and send the audio to Twilio.

    ElevenLabs TTS outputs PCM 16kHz, which must be converted to µ-law
    8kHz for Twilio.
    """
    logger.debug(
        "Synthesizing sentence",
        extra={"call_sid": call_sid, "sentence": sentence[:100]},
    )

    try:
        async for audio_chunk in tts_conn.send_text(sentence):
            # TTS output is PCM 16kHz — convert to µ-law 8kHz for Twilio
            mulaw_chunk = convert_pcm16k_to_mulaw(audio_chunk)
            await _send_mulaw_to_twilio(websocket, mulaw_chunk, stream_sid)
    except Exception:
        logger.exception(
            "Error during TTS synthesis",
            extra={"call_sid": call_sid},
        )
        raise
