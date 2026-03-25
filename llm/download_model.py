"""
Sentinel LLM — Model download helper.

Used by scripts/download_model.sh (runs in a container against the
named volume) and optionally by the llm container on first startup
if the model is not already cached.
"""

import os
import sys


def is_model_cached(model_id: str, cache_dir: str) -> bool:
    """Return True if the model snapshot already exists in the cache."""
    hub_dir = os.path.join(cache_dir, "hub")
    if not os.path.isdir(hub_dir):
        return False
    # HuggingFace stores snapshots under models--<org>--<name>/snapshots/
    slug = "models--" + model_id.replace("/", "--")
    snapshots_dir = os.path.join(hub_dir, slug, "snapshots")
    if not os.path.isdir(snapshots_dir):
        return False
    # At least one snapshot must exist and be non-empty
    for entry in os.scandir(snapshots_dir):
        if entry.is_dir() and any(os.scandir(entry.path)):
            return True
    return False


def main():
    model = os.environ.get("SGLANG_MODEL", "NousResearch/Hermes-2-Pro-Llama-3-8B")
    hf_home = os.environ.get("HF_HOME", "/models")
    cache_dir = os.path.join(hf_home, "hub")

    if is_model_cached(model, hf_home):
        print(f"Model already cached: {model}")
        print(f"Cache location: {hf_home}")
        return

    print(f"Downloading model: {model}")
    print(f"Cache location:    {hf_home}")

    try:
        from huggingface_hub import snapshot_download
    except ImportError:
        os.system(f"{sys.executable} -m pip install -q huggingface_hub[cli]")
        from huggingface_hub import snapshot_download

    path = snapshot_download(
        repo_id=model,
        cache_dir=cache_dir,
    )
    print(f"Model downloaded to: {path}")


if __name__ == "__main__":
    main()
