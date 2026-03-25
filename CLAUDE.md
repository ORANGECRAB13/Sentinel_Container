# Sentinel — AI Call Centre Prototype

## Overview
Local-first, GPU-accelerated AI call centre for UNSW pilot. Phone calls via Twilio → WebSocket → STT → LLM → TTS → back to caller.

## Architecture
- **voice-gateway** (port 8080): Twilio WS, STT (Deepgram/ElevenLabs), TTS (ElevenLabs warm pool), audio conversion
- **agent** (port 8081): SSE streaming /infer, Redis sessions, tool calling, UNSW FAQ system prompt
- **llm** (port 8000): SGLang + Hermes-2-Pro-Llama-3-8B, prefix caching
- **redis**: Sessions, cache, bookings
- **benchmark**: Latency/throughput scenarios (profile: benchmark)

## Commands
```bash
# Start all services
docker compose up

# Start with remote GPU
docker compose -f docker-compose.yml -f docker-compose.remote-gpu.yml up

# Run benchmarks
docker compose --profile benchmark up benchmark

# Validate compose file
docker compose config
```

## Key Technical Decisions
- **Hermes-2-Pro** (not base Llama 3 8B) — fine-tuned for tool calling
- **SGLANG_MEM_FRACTION=0.75** — leaves 2GB VRAM headroom
- **Warm TTS pool** — avoids 400ms WS handshake per request
- **Conditional audio conversion** — Deepgram accepts µ-law natively
- **SSE streaming /infer** — TTS starts on sentence boundary
- **audioop-lts** — drop-in for audioop removed in Python 3.13

## Shared Code
`shared/models.py` and `shared/logging.py` are copied into each container. Import as `from shared.models import ...`.

## Environment
Copy `.env.example` to `.env` and fill in API keys. All services read from `.env`.
