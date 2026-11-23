"""Prepare the private, dedicated Neo4j instance once and run it under systemd."""
import json
import os
import secrets
import shutil
import subprocess
from pathlib import Path

base = Path.home() / "projects/cwnu-cse-ontology-v3/demo"
engine = base / "runtime/neo4j"
state = base / "graph"
conf = state / "conf"
os.umask(0o077)
conf.mkdir(parents=True, exist_ok=True)
credentials = base / "private/neo4j.json"
if not credentials.exists():
    payload = dict(uri="bolt://127.0.0.1:19787", username="neo4j",
                   password=secrets.token_urlsafe(36), database="neo4j")
    temp = credentials.with_suffix(".new")
    temp.write_text(json.dumps(payload))
    temp.replace(credentials)
for xml in (engine / "conf").glob("*.xml"):
    shutil.copyfile(xml, conf / xml.name)
settings = {
    "server.default_listen_address": "127.0.0.1",
    "server.bolt.listen_address": "127.0.0.1:19787",
    "server.bolt.advertised_address": "127.0.0.1:19787",
    "server.http.enabled": "false", "server.https.enabled": "false",
    "dbms.security.auth_enabled": "true",
    "server.memory.heap.initial_size": "256m", "server.memory.heap.max_size": "640m",
    "server.memory.pagecache.size": "128m",
}
for key, directory in (("data","data"), ("logs","logs"), ("run","run"), ("import","import"),
                       ("transaction.logs.root","transactions")):
    settings["server.directories." + key] = str(state / directory)
(conf / "neo4j.conf").write_text("".join(f"{key}={value}\n" for key, value in settings.items()))
env = dict(os.environ, JAVA_HOME=str(base / "runtime/jre"), NEO4J_CONF=str(conf))
if not (state / "data/dbms/auth.ini").exists() and not (state / "data/databases/system").exists():
    subprocess.run([engine / "bin/neo4j-admin", "dbms", "set-initial-password",
                    "--require-password-change=false", json.loads(credentials.read_text())["password"]],
                   env=env, stdout=subprocess.DEVNULL, check=True)
os.execve(engine / "bin/neo4j", ["neo4j", "console"], env)
