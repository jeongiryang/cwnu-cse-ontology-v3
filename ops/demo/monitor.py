"""Check from inside the lab and through the public edge. Retry repeated outages."""
import json
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

base = Path.home() / "projects/cwnu-cse-ontology-v3/demo"
state_file = base / "private/health-state.json"
state = json.loads(state_file.read_text()) if state_file.exists() else {}
config = dict(line.split("=", 1) for line in (base / "private/ingress.env").read_text().splitlines() if "=" in line)
site = config.get("DEMO_SITE_URL", config["DEMO_PUBLIC_URL"]).rstrip("/")
origin_url = config["DEMO_PUBLIC_URL"].rstrip("/")
static_site = base / "private/university-2026/public-rollout/student-site/enabled"
cloudflare = static_site.parents[1] / "cloudflare"
cloudflare_primary = (cloudflare / "enabled").is_file()
expected = (base / "current").resolve().name
def get_json(url):
    request=urllib.request.Request(url,headers={"ngrok-skip-browser-warning":"health"})
    with urllib.request.urlopen(request,timeout=8) as response:
        return json.load(response)

def reachable(origin):
    try:
        data = get_json(origin + "/api/health")
        return (data["build"] == expected and data["source_pages"] == 615
                and data.get("excerpt_pages") == 19 and data.get("university_offering_rows",0) > 4000)
    except (OSError, ValueError, KeyError):
        return False

def model_available(role):
    import httpx
    from resident_writer import resident, warm
    try:
        if role=="writer":
            with httpx.Client(base_url="http://127.0.0.1:19986", timeout=httpx.Timeout(90,connect=3), trust_env=False) as client:
                if "--check-only" in sys.argv:
                    return resident(client)
                warm(client)
                return True
        spec=json.loads((base/"current/lab/distilled/artifact/training.json").read_bytes())
        return get_json("http://127.0.0.1:19984/health")["adapter"]==spec["adapter_sha256"]
    except (OSError,ValueError,KeyError,RuntimeError,httpx.HTTPError):
        return False

def graph_available():
    from neo4j import GraphDatabase
    from neo4j.exceptions import DriverError, Neo4jError
    try:
        config=json.loads((base/"private/handbook-neo4j.json").read_bytes())
        with GraphDatabase.driver(config["uri"],auth=(config["username"],config["password"]),connection_timeout=4,
                                  connection_acquisition_timeout=6,max_transaction_retry_time=0) as driver:
            with driver.session(database=config["database"]) as session:
                return bool(session.run("MATCH (d:UniversityDoc {ready:true}) RETURN d.id LIMIT 1").single())
    except (OSError,ValueError,KeyError,DriverError,Neo4jError):
        return False

def page_available(address, api):
    from student_site import StudentPage
    try:
        request = urllib.request.Request(address + "/", headers={"User-Agent": "CWNU-public-page-monitor"})
        with urllib.request.urlopen(request,timeout=8) as response:
            return StudentPage(response.read(150000).decode()).matches(expected, api)
    except (OSError, ValueError):
        return False

local = reachable("http://127.0.0.1:19929")
origin = reachable(origin_url) if local else None
public = (page_available(site, origin_url) if static_site.is_file() else (origin if site == origin_url else reachable(site))) if local else None
checks=[("web",local),("ingress",origin),("gateway",public if origin else None)]
backup = {"ingress", "gateway"} if cloudflare_primary else set()
if cloudflare_primary:
    edge = reachable("http://127.0.0.1:19949") if local else None
    try:
        ready = bool(get_json("http://127.0.0.1:19947/ready").get("readyConnections", 0))
    except (OSError, ValueError):
        ready = False
    outside = None
    if edge and ready:
        from student_site import quick_origin
        try:
            address = quick_origin((cloudflare / "url").read_text().strip())
            outside = bool(address and reachable(address) and page_available(address, address))
        except OSError:
            outside = False
    checks.extend([("cloudflare-edge",edge),("cloudflare",ready),("cloudflare-public",outside)])
if "--dependencies" in sys.argv:
    checks.extend([("handbook-graph",graph_available()),("live-writer",model_available("writer")),
                   ("live-planner",model_available("planner"))])
if "--check-only" in sys.argv:
    print(json.dumps(dict(checks)))
    raise SystemExit(0 if all(ok for name,ok in checks if name not in backup) else 1)
for unit, ok in checks:
    if ok is None:
        continue
    prev = state.get(unit, {})
    failures = 0 if ok else prev.get("failures", 0) + 1
    last = prev.get("restart", 0)
    if unit != "gateway" and failures >= 2 and time.time() - last >= 1800:
        if unit == "web":
            active = (Path.home()/".local/state/cwnu-demo/public.sock").resolve().name
            if active in ("cwnu-public-blue.sock", "cwnu-public-green.sock"):
                slot = active.removeprefix("cwnu-").removesuffix(".sock")
                subprocess.run(["systemctl","--user","restart",f"cwnu-demo-slot@{slot}.service"], check=True)
        service = "cloudflare" if unit == "cloudflare-public" else unit
        subprocess.run(["systemctl","--user","restart","cwnu-demo-" + service + ".service"], check=True)
        last = int(time.time())
    if failures:
        print(f"{unit}: {failures} consecutive failed checks", flush=True)
    state[unit] = {"failures":failures,"restart":last}
temp = state_file.with_suffix(".new")
temp.write_text(json.dumps(state))
temp.replace(state_file)
if any(state[name]["failures"] for name,ok in checks if ok is not None and name not in backup):
    raise SystemExit(1)
