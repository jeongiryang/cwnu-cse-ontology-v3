"""Reuse the lab's resident process and take over its loopback port when it exits."""
import json
import os
import socket
import sys
import time
from pathlib import Path

home = Path.home()
project = home / "projects/cwnu-cse-ontology-v3"
demo = project / "demo"
runtime = demo / "runtime"
env = os.environ.copy()
if sys.argv[1] == "writer":
    port = int(env.get("DEMO_OLLAMA_PORT", "18986"))
    model_dir = runtime / "models"
    model_name = "manifests/registry.ollama.ai/library/qwen3.8/27b-q4_K_M"
    manifest = json.loads((model_dir / model_name).read_text())
    for layer in [manifest["config"], *manifest["layers"]]:
        if (model_dir / "blobs" / layer["digest"].replace(":", "-")).stat().st_size != layer["size"]:
            raise RuntimeError("Incomplete local Ollama model")
    command = [str(home / "wave-naru/runtime/bin/ollama"), "serve"]
    env.update(OLLAMA_HOST=f"127.0.0.1:{port}", OLLAMA_MODELS=str(model_dir),
               OLLAMA_NUM_PARALLEL="1", OLLAMA_MAX_LOADED_MODELS="1", OLLAMA_KEEP_ALIVE="-1",
               OLLAMA_CONTEXT_LENGTH="65536", OLLAMA_SCHED_SPREAD="1")
else:
    port = 19804
    release = demo / "current"
    os.chdir(release)
    command = [str(home / "venvs/kg-model-benchmark/bin/python"), "-m", "lab.distilled.serve",
               str(project / "distill/base"), str(release / "lab/distilled/artifact"), "--port", str(port)]
    env.update(CUDA_VISIBLE_DEVICES="0", OMP_NUM_THREADS="2")
while True:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=1):
            pass
    except ConnectionRefusedError:
        break
    time.sleep(3)
os.execve(command[0], command, env)
