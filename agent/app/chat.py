"""WebSocket chat endpoint for web-based call testing.

Provides a /ws/chat WebSocket endpoint that accepts text transcripts
and streams back InferEvent responses — bypassing STT/TTS so the
web frontend can test the full agent pipeline without API keys.
"""

from __future__ import annotations

import json
from uuid import uuid4

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from shared.models import CallSession
from app import session
from app.infer import _run_inference_loop
from app.logging_config import logger

router = APIRouter()


@router.websocket("/ws/chat")
async def websocket_chat(websocket: WebSocket):
    """WebSocket endpoint for web-based call simulation.

    Protocol (client → server):
        {"type": "start"}                         # initiate call
        {"type": "transcript", "text": "..."}     # user message
        {"type": "stop"}                          # end call

    Protocol (server → client):
        {"type": "call_started", "call_sid": "..."} # call accepted
        {"type": "delta", "text": "..."}            # streaming token
        {"type": "done", "action": null | {...}}    # response complete
        {"type": "error", "message": "..."}         # error
        {"type": "call_ended"}                      # call closed
    """
    await websocket.accept()

    call_sid = f"WEB-{uuid4().hex[:8].upper()}"
    sess: CallSession | None = None

    logger.info("Web chat connection opened", extra={"call_sid": call_sid})

    try:
        while True:
            raw = await websocket.receive_text()
            msg = json.loads(raw)
            msg_type = msg.get("type", "")

            if msg_type == "start":
                sess = CallSession(call_sid=call_sid)
                await session.save_session(sess)
                await websocket.send_text(json.dumps({
                    "type": "call_started",
                    "call_sid": call_sid,
                }))
                logger.info("Web call started", extra={"call_sid": call_sid})

            elif msg_type == "transcript":
                transcript = msg.get("text", "").strip()
                if not transcript:
                    continue
                if sess is None:
                    # Auto-start session if client skipped "start"
                    sess = CallSession(call_sid=call_sid)

                sess.messages.append({"role": "user", "content": transcript})
                await session.save_session(sess)

                logger.info(
                    "Web transcript received",
                    extra={"call_sid": call_sid, "transcript": transcript[:100]},
                )

                # Stream inference back over the WebSocket
                async for event_json in _run_inference_loop(call_sid, sess):
                    event = json.loads(event_json)
                    if event.get("delta"):
                        await websocket.send_text(json.dumps({
                            "type": "delta",
                            "text": event["delta"],
                        }))
                    if event.get("done"):
                        await websocket.send_text(json.dumps({
                            "type": "done",
                            "action": event.get("action"),
                        }))

            elif msg_type == "stop":
                await websocket.send_text(json.dumps({"type": "call_ended"}))
                logger.info("Web call stopped by client", extra={"call_sid": call_sid})
                break

    except WebSocketDisconnect:
        logger.info("Web chat disconnected", extra={"call_sid": call_sid})
    except Exception as exc:
        logger.exception("Error in web chat", extra={"call_sid": call_sid})
        try:
            await websocket.send_text(json.dumps({
                "type": "error",
                "message": str(exc),
            }))
        except Exception:
            pass
    finally:
        if sess is not None:
            await session.delete_session(call_sid)
        logger.info("Web chat cleaned up", extra={"call_sid": call_sid})
