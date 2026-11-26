"""Check from inside the lab and through the public edge. Retry repeated outages."""
import argparse
from contextlib import closing
import json
import sqlite3
import subprocess
import time
import urllib.request
from pathlib import Path

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--dependencies", action="store_true")
parser.add_argument("--check-only", action="store_true")
parser.add_argument("--demonstration", type=Path, help="Directory of the separately hosted public demonstration")
args = parser.parse_args()
demo = args.demonstration
base = demo / "site" if demo else Path.home() / "projects/cwnu-cse-ontology-v3/demo"
state_file = demo / "health-state.json" if demo else base / "private/health-state.json"
state = json.loads(state_file.read_text()) if state_file.exists() else {}
static_site = base / "private/university-2026/public-rollout/student-site/enabled"
cloudflare = static_site.parents[1] / "cloudflare"
cloudflare_primary = (cloudflare / "enabled").is_file()
expected = (base / "current").resolve().name
web_port, edge_port, metrics_port = (20029, 20049, 20047) if demo else (19929, 19949, 19947)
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
                if args.check_only:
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
        path = demo / "neo4j.json" if demo else base / "private/handbook-neo4j.json"
        config=json.loads(path.read_bytes())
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

def student_request_in_progress(directory):
    try:
        uri = (directory / "traffic/traffic.sqlite3").resolve().as_uri() + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True, timeout=2)) as db:
            return db.execute("""SELECT 1 FROM requests WHERE finished_utc IS NULL
                AND received_utc >= strftime('%Y-%m-%dT%H:%M:%fZ', 'now', '-1 minute') LIMIT 1""").fetchone() is not None
    except sqlite3.Error:
        return True

demo_graph = graph_available() if demo and args.dependencies else None
local = reachable(f"http://127.0.0.1:{web_port}") if demo_graph is not False else None
checks = [("web", local)]
if not demo:
    config = dict(line.split("=", 1) for line in (base / "private/ingress.env").read_text().splitlines() if "=" in line)
    site = config.get("DEMO_SITE_URL", config["DEMO_PUBLIC_URL"]).rstrip("/")
    origin_url = config["DEMO_PUBLIC_URL"].rstrip("/")
    origin = reachable(origin_url) if local else None
    public = (page_available(site, origin_url) if static_site.is_file() else (origin if site == origin_url else reachable(site))) if local else None
    checks.extend([("ingress", origin), ("gateway", public if origin else None)])
backup = {"ingress", "gateway"} if cloudflare_primary else set()
if cloudflare_primary or demo:
    edge = reachable(f"http://127.0.0.1:{edge_port}") if local else None
    try:
        ready = bool(get_json(f"http://127.0.0.1:{metrics_port}/ready").get("readyConnections", 0))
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
if args.dependencies:
    checks.append(("handbook-graph", demo_graph if demo else graph_available()))
    if not demo:
        checks.extend([("live-writer",model_available("writer")),("live-planner",model_available("planner"))])
if args.check_only:
    print(json.dumps(dict(checks)))
    raise SystemExit(0 if all(ok for name,ok in checks if name not in backup) else 1)
for unit, ok in checks:
    if ok is None:
        continue
    prev = state.get(unit, {})
    failures = 0 if ok else prev.get("failures", 0) + 1
    last = prev.get("restart", 0)
    if unit != "gateway" and failures >= 2 and time.time() - last >= 1800 and not (demo and student_request_in_progress(demo)):
        service = "cloudflare" if unit == "cloudflare-public" else unit
        if demo:
            name = {"web": "student", "cloudflare-edge": "edge", "cloudflare": "tunnel", "handbook-graph": "catalog"}[service]
            target = f"cwnu-rehearsal-{name}.service"
        else:
            target = f"cwnu-demo-{service}.service"
        if unit == "web" and demo:
            active = (Path.home() / ".local/state/cwnu-demo/demonstration.sock").resolve().name
            if active in ("cwnu-demonstration-blue.sock", "cwnu-demonstration-green.sock"):
                slot = active.removeprefix("cwnu-demonstration-").removesuffix(".sock")
                subprocess.run(["systemctl", "--user", "restart", f"cwnu-rehearsal-origin@{slot}.service"], check=True)
        if unit == "web" and not demo:
            active = (Path.home()/".local/state/cwnu-demo/public.sock").resolve().name
            if active in ("cwnu-public-blue.sock", "cwnu-public-green.sock"):
                slot = active.removeprefix("cwnu-").removesuffix(".sock")
                subprocess.run(["systemctl","--user","restart",f"cwnu-demo-slot@{slot}.service"], check=True)
        subprocess.run(["systemctl","--user","restart",target], check=True)
        last = int(time.time())
    if failures:
        print(f"{unit}: {failures} consecutive failed checks", flush=True)
    state[unit] = {"failures":failures,"restart":last}
temp = state_file.with_suffix(".new")
temp.write_text(json.dumps(state))
temp.replace(state_file)
if any(state[name]["failures"] for name,ok in checks if ok is not None and name not in backup):
    raise SystemExit(1)
