"""Check from inside the lab and through the public edge. Retry repeated outages."""
import json
import subprocess
import time
import urllib.request
from pathlib import Path

base = Path.home() / "projects/cwnu-cse-ontology-v3/demo"
state_file = base / "private/health-state.json"
state = json.loads(state_file.read_text()) if state_file.exists() else {}
config = dict(line.split("=", 1) for line in (base / "private/ingress.env").read_text().splitlines() if "=" in line)
site = config.get("DEMO_SITE_URL", "https://cwnu-cse-demo.vercel.app")
expected = (base / "current").resolve().name
def reachable(origin):
    try:
        request = urllib.request.Request(origin + "/api/health", headers={"ngrok-skip-browser-warning":"health"})
        with urllib.request.urlopen(request, timeout=8) as response:
            data = json.load(response)
        return (data["build"] == expected and data["source_pages"] == 615
                and data.get("excerpt_pages") == 19 and data.get("university_offering_rows",0) > 4000)
    except (OSError, ValueError, KeyError):
        return False

local = reachable("http://127.0.0.1:19929")
public = reachable(site) if local else None
origin = (True if public else reachable(config["DEMO_PUBLIC_URL"])) if local else None
for unit, ok in (("web", local), ("ingress", origin), ("gateway", public if origin else None)):
    if ok is None:
        continue
    prev = state.get(unit, {})
    failures = 0 if ok else prev.get("failures", 0) + 1
    last = prev.get("restart", 0)
    if unit != "gateway" and failures >= 2 and time.time() - last >= 1800:
        subprocess.run(["systemctl","--user","restart","cwnu-demo-" + unit + ".service"], check=True)
        last = int(time.time())
    if failures:
        print(f"{unit}: {failures} consecutive failed checks", flush=True)
    state[unit] = {"failures":failures,"restart":last}
temp = state_file.with_suffix(".new")
temp.write_text(json.dumps(state))
temp.replace(state_file)
if any(v["failures"] for v in state.values()):
    raise SystemExit(1)
