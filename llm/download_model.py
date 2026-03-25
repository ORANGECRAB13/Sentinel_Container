"""Pre-download the Hermes-2-Pro model during Docker build."""

import os

from huggingface_hub import snapshot_download

model_name = os.environ.get(
    "SGLANG_MODEL", "NousResearch/Hermes-2-Pro-Llama-3-8B"
)

print(f"Downloading model: {model_name}")
snapshot_download(repo_id=model_name)
print(f"Model {model_name} downloaded successfully.")
