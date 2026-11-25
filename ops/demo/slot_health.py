"""Wait for the selected handbook, planner and student UI on a standby socket."""
import json
import os
from pathlib import Path
import re
import sys
import time

import httpx


def check(slot):
    if not re.fullmatch(r"(public|development)-(blue|green)", slot):
        raise ValueError("Unknown slot")
    state = Path.home() / "projects/cwnu-cse-ontology-v3/demo/private/university-2026/public-rollout"
    release = (state / "slots" / (slot + ".release")).resolve()
    adapter = json.loads((release / "lab/distilled/artifact/training.json").read_bytes())["adapter_sha256"]
    socket = Path(os.environ["XDG_RUNTIME_DIR"]) / f"cwnu-{slot}.sock"
    planner = "http://127.0.0.1:19984" if slot.startswith("public-") else "http://127.0.0.1:19804"
    with httpx.Client(transport=httpx.HTTPTransport(uds=str(socket)), base_url="http://slot", timeout=4) as web:
        with httpx.Client(base_url=planner, timeout=4, trust_env=False) as model:
            for _ in range(100):
                try:
                    h = web.get("/api/health").raise_for_status().json()
                    if (h["build"] == release.name and h["source_pages"] == 615 and h["answer_mode"] == "grounded_llm_stream"
                            and h["models"]["answer"] == "qwen3.8:27b-q4_K_M" and h["university_offering_rows"] > 4000
                            and model.get("/health").raise_for_status().json()["adapter"] == adapter
                            and 'id="q"' in web.get("/").raise_for_status().text):
                        return
                except httpx.HTTPError:
                    pass
                time.sleep(.5)
    raise RuntimeError("Standby did not serve the selected product and planner")


if __name__ == "__main__":
    check(sys.argv[1])
