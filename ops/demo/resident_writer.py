"""Load the public 27B runner before the first student request after a restart."""
import argparse
from pathlib import Path
from time import monotonic, sleep

import httpx


MODEL = "qwen3.8:27b-q4_K_M"
ORIGIN = "http://127.0.0.1:18986"


def resident(client):
    active = client.get("/api/ps").raise_for_status().json()["models"]
    return any(model.get("name") == MODEL and model.get("size_vram", 0) > 0 for model in active)


def warm(client):
    if resident(client):
        return "resident"
    # Match the context and runner settings used by evaluation.rc12_app.
    request = {"model": MODEL, "stream": False, "keep_alive": -1,
               "options": {"num_ctx": 65536, "num_thread": 2, "num_batch": 128}}
    result = client.post("/api/generate", json=request).raise_for_status().json()
    if not result.get("done") or result.get("response") or not resident(client):
        raise RuntimeError("The public 27B model did not become GPU-resident")
    return "loaded"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--when-qualified", type=Path)
    parser.add_argument("--check-only", action="store_true")
    parser.add_argument("--origin", choices=(ORIGIN, "http://127.0.0.1:19986"), default=ORIGIN)
    args = parser.parse_args()
    if args.when_qualified and not args.when_qualified.is_file():
        raise SystemExit(0)
    with httpx.Client(base_url=args.origin, timeout=httpx.Timeout(90, connect=3), trust_env=False) as client:
        if args.check_only:
            raise SystemExit(0 if resident(client) else 1)
        deadline = monotonic() + 30
        while True:
            try:
                print(MODEL, warm(client), flush=True)
                break
            except (httpx.ConnectError, httpx.ConnectTimeout):
                if monotonic() >= deadline:
                    raise
                sleep(1)
