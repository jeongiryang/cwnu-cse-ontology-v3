"""Serve the running public release and carry one student chat over one WebSocket."""
import asyncio
from contextlib import asynccontextmanager, suppress
import logging
import os
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from threading import Lock

import httpx
from starlette.applications import Starlette
from starlette.background import BackgroundTask
from starlette.requests import ClientDisconnect
from starlette.responses import FileResponse, HTMLResponse, JSONResponse, Response, StreamingResponse
from starlette.routing import Route, WebSocketRoute
from starlette.websockets import WebSocketDisconnect, WebSocketState

from ops.demo.student_site import StudentPage, render


DEMO = Path(os.environ.get("CWNU_EDGE_ROOT", Path.home() / "projects/cwnu-cse-ontology-v3/demo"))
STATE = DEMO / "private/university-2026/public-rollout/cloudflare"
ORIGIN = f"http://127.0.0.1:{int(os.getenv('CWNU_EDGE_BACKEND_PORT', '19929'))}"
TUNNEL_READY = f"http://127.0.0.1:{int(os.getenv('CWNU_EDGE_METRICS_PORT', '19947'))}/ready"
HEADERS = ("content-type", "x-cwnu-environment", "x-cwnu-build", "x-cwnu-request-id", "x-cwnu-slot")
BANNER = re.compile(rb"\|\s+(https://[a-z0-9-]+\.trycloudflare\.com)\s+\|")
ASSET = re.compile(r"(?:student-client|student-socket|answer-view)-[0-9a-f]{16}\.js")


def announced():
    try:
        with (STATE / "cloudflared.log").open("rb") as source:
            match = BANNER.search(source.read(65536))
    except FileNotFoundError:
        return None
    return match[1].decode("ascii") if match else None


class Screen:
    def __init__(self):
        self.lock = Lock()
        self.key = None
        self.pages = {}
        self.assets = STATE / "assets"
        self.assets.mkdir(parents=True, exist_ok=True, mode=0o700)

    def html(self, name):
        origin = announced()
        if not origin:
            return Response("공개 주소를 연결하고 있습니다.", status_code=503, headers={"Retry-After": "3"})
        with self.lock:
            release = (DEMO / "current").resolve(strict=True)
            key = (release, origin)
            if self.key != key:
                with TemporaryDirectory(dir=STATE) as tmp:
                    folder = Path(tmp)
                    render(release, folder, release.name, origin, websocket=True)
                    for script in folder.glob("*.js"):
                        if not ASSET.fullmatch(script.name):
                            raise ValueError("Unexpected student asset")
                        script.replace(self.assets / script.name)
                    self.pages = {file: (folder / file).read_text(encoding="utf8") for file in ("index.html", "source.html")}
                self.key = key
            return HTMLResponse(self.pages[name], headers={"Cache-Control": "no-store"})


def write_address(path, text):
    tmp = path.with_suffix(".pending")
    tmp.write_text(text + "\n", encoding="ascii")
    tmp.replace(path)


async def update_address(client):
    """Follow a restarted tunnel. Check its actual public UI and API before handing out its name."""
    verified = None
    while True:
        delay = 5
        try:
            origin = announced()
            if origin and origin != verified:
                ready = await client.get(TUNNEL_READY, timeout=4)
                ready.raise_for_status()
                health, home = await asyncio.gather(client.get(origin + "/api/health", timeout=8),
                                                    client.get(origin + "/", timeout=8))
                health.raise_for_status()
                home.raise_for_status()
                build = (DEMO / "current").resolve().name
                if (health.headers.get("x-cwnu-environment") != "public" or health.json().get("build") != build
                        or not StudentPage(home.text).matches(build, origin) or announced() != origin):
                    raise ValueError("Cloudflare has not served the selected public release yet")
                write_address(STATE / "url", origin)
                verified = origin
                logging.info("Verified public Cloudflare URL %s", origin)
        except (OSError, httpx.HTTPError, ValueError, RuntimeError) as exc:
            logging.warning("Updating the public demo address: %s", type(exc).__name__)
            delay = 12
        await asyncio.sleep(delay)


async def update_backup():
    while True:
        try:
            backup_configured = (STATE.parent / "student-site/enabled").is_file()
            if backup_configured and (STATE / "enabled").exists() and (STATE / "url").is_file():
                origin = (STATE / "url").read_text().strip()
                receipt = STATE / "published-alias"
                scripts = STATE.parent / "tools/ops/demo"
                if origin == announced() and (not receipt.is_file() or receipt.read_text().strip() != origin):
                    job = await asyncio.create_subprocess_exec("bash", str(scripts / "publish-cloudflare-alias.sh"), origin)
                    await job.wait()
                build = (DEMO / "current").resolve().name
                saved = STATE.parent / "student-site/published-build"
                if not saved.is_file() or saved.read_text().split()[:1] != [build]:
                    job = await asyncio.create_subprocess_exec("bash", str(scripts / "publish-student-site.sh"), build)
                    await job.wait()
        except OSError as exc:
            logging.warning("Updating the backup student link: %s", type(exc).__name__)
        await asyncio.sleep(30)


def create():
    screen = Screen()

    @asynccontextmanager
    async def lifespan(app):
        # The public gateway chooses a rollout slot at TCP accept. Each new question
        # must reach the current slot while an earlier socket finishes its own stream.
        limits = httpx.Limits(max_connections=100, max_keepalive_connections=0)
        async with httpx.AsyncClient(timeout=httpx.Timeout(48, connect=4), limits=limits, trust_env=False) as client:
            app.state.client = client
            tasks = [asyncio.create_task(update_address(client)), asyncio.create_task(update_backup())]
            try:
                yield
            finally:
                for task in tasks:
                    task.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)

    async def home(request):
        return await asyncio.to_thread(screen.html, "source.html" if request.url.path == "/source.html" else "index.html")

    async def static(request):
        name = request.path_params["name"]
        if name in ("source.pdf", "university-source.pdf"):
            filename = "curriculum-2026-full.pdf" if name.startswith("university-") else "curriculum-2026.pdf"
            return FileResponse(DEMO / "current/sources" / filename, media_type="application/pdf")
        if ASSET.fullmatch(name) and (screen.assets / name).is_file():
            return FileResponse(screen.assets / name, media_type="text/javascript",
                                headers={"Cache-Control": "public, max-age=31536000, immutable"})
        return Response(status_code=404)

    async def http_api(request):
        client = request.app.state.client
        headers = {k: request.headers[k] for k in ("content-type", "content-length") if k in request.headers}
        headers["accept-encoding"] = "identity"
        body = request.stream() if request.method == "POST" else None
        pending = client.build_request(request.method, ORIGIN + request.url.path, headers=headers, content=body)
        try:
            upstream = await client.send(pending, stream=True)
        except (httpx.HTTPError, ClientDisconnect):
            return JSONResponse({"detail": "운영 서버에 연결하지 못했습니다."}, status_code=502)
        visible = {k: upstream.headers[k] for k in HEADERS if k in upstream.headers}
        visible["cache-control"] = "no-store"
        return StreamingResponse(upstream.aiter_bytes(), status_code=upstream.status_code, headers=visible,
                                 background=BackgroundTask(upstream.aclose))

    async def chat(ws):
        origin = ws.headers.get("origin")
        if not origin or origin != announced():
            await ws.close(code=1008)
            return
        await ws.accept()

        async def forward(body):
            client = ws.app.state.client
            async with client.stream("POST", ORIGIN + "/api/chat", content=body.encode("utf8"),
                                     headers={"content-type": "application/json", "accept-encoding": "identity"}) as upstream:
                visible = {k: upstream.headers[k] for k in HEADERS if k in upstream.headers}
                await ws.send_json({"status": upstream.status_code, "headers": visible})
                async for chunk in upstream.aiter_bytes():
                    await ws.send_bytes(chunk)

        async def disconnected():
            await ws.receive()

        tasks = []
        try:
            async with asyncio.timeout(50):
                event = await asyncio.wait_for(ws.receive(), timeout=8)
                if event["type"] == "websocket.disconnect":
                    return
                body = event.get("text")
                if not isinstance(body, str) or len(body.encode("utf8")) > 65536:
                    await ws.close(code=1009)
                    return
                response = asyncio.create_task(forward(body))
                stop = asyncio.create_task(disconnected())
                tasks = [response, stop]
                finished, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
                if response in finished:
                    await response
                    await ws.close(code=1000)
                elif ws.client_state != WebSocketState.DISCONNECTED:
                    await ws.close(code=1008)
        except (WebSocketDisconnect, OSError, httpx.HTTPError, TimeoutError):
            with suppress(WebSocketDisconnect, RuntimeError, OSError):
                await ws.close(code=1011)
        finally:
            for task in tasks:
                task.cancel()
            if tasks:
                await asyncio.gather(*tasks, return_exceptions=True)

    return Starlette(routes=[
        Route("/", home), Route("/source.html", home),
        Route("/api/health", http_api), Route("/api/audit", http_api, methods=["POST"]),
        Route("/api/chat", http_api, methods=["POST"]), WebSocketRoute("/api/chat/ws", chat),
        Route("/{name}", static)
    ], lifespan=lifespan)
