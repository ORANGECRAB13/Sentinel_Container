"""
Sentinel — Model Download Script
Alternative to the shell script for Windows hosts or when running
directly on the host (outside Docker).

Usage:
    python scripts/download_model.py
    python scripts/download_model.py Qwen/Qwen2.5-3B-Instruct
"""

import os
import sys


def main():
    model = sys.argv[1] if len(sys.argv) > 1 else "NousResearch/Hermes-2-Pro-Llama-3-8B"

    try:
        from huggingface_hub import snapshot_download
    except ImportError:
        print("Installing huggingface_hub...")
        os.system(f"{sys.executable} -m pip install -q huggingface_hub[cli]")
        from huggingface_hub import snapshot_download

    cache_dir = os.environ.get("HF_HOME", os.path.expanduser("~/.cache/huggingface"))

    print(f"Downloading model : {model}")
    print(f"Cache directory   : {cache_dir}")
    print()

    path = snapshot_download(
        repo_id=model,
        cache_dir=os.path.join(cache_dir, "hub"),
    )

    print(f"\n✅  Model downloaded to: {path}")
    print("You can now run: docker compose up")


if __name__ == "__main__":
    main()
