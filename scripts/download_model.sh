#!/usr/bin/env bash
# ─────────────────────────────────────────────────────────────────────────────
# Download the Sentinel LLM weights into the Docker named volume.
# Run this ONCE on your ThunderCompute instance before `docker compose up`.
#
# Usage:
#   bash scripts/download_model.sh
#   bash scripts/download_model.sh Qwen/Qwen2.5-3B-Instruct   # alternative model
# ─────────────────────────────────────────────────────────────────────────────
set -euo pipefail

MODEL="${1:-NousResearch/Hermes-2-Pro-Llama-3-8B}"
VOLUME="sentinel_container_model-cache"   # Docker names it <project>_<volume>

echo "════════════════════════════════════════════════════════"
echo "  Sentinel — Model Download"
echo "  Model : $MODEL"
echo "  Volume: $VOLUME"
echo "════════════════════════════════════════════════════════"

# Check Docker is available
if ! command -v docker &>/dev/null; then
    echo "ERROR: Docker is not installed or not in PATH."
    exit 1
fi

# Pull a minimal python image and download the model into the named volume
docker run --rm \
    -v "${VOLUME}:/models" \
    -e HF_HOME=/models \
    python:3.12-slim \
    bash -c "
        pip install -q huggingface_hub[cli] &&
        python -c \"
from huggingface_hub import snapshot_download
import os
print('Downloading $MODEL ...')
path = snapshot_download(
    repo_id='$MODEL',
    cache_dir='/models/hub',
)
print('Downloaded to:', path)
\"
    "

echo ""
echo "✅  Model downloaded into Docker volume: ${VOLUME}"
echo "    You can now run: docker compose up"
