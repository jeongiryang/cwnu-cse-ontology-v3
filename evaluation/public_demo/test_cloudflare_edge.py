import asyncio
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
import unittest
from unittest.mock import patch

import httpx
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from ops.demo import cloudflare_edge as edge


class CloudflareStudentStream(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(TemporaryDirectory())
        self.enterContext(patch.object(edge, "STATE", Path(directory)))
        self.origin = "https://test-school.trycloudflare.com"
        (edge.STATE / "cloudflared.log").write_text(f"INF |  {self.origin}  |\n", encoding="ascii")
        self.app = edge.create()
        # The ASGI socket handler uses only the student's public HTTP backend.
        # These component tests do not start the tunnel readiness watcher.
        self.browser = TestClient(self.app)

    def socket(self, origin):
        return self.browser.websocket_connect("/api/chat/ws", headers={"origin": origin})

    def test_error_status_and_body_reach_the_existing_room_ui(self):
        async def upstream(request):
            self.assertEqual(str(request.url), edge.ORIGIN + "/api/chat")
            self.assertEqual(await request.aread(), b'{"question":"q"}')
            return httpx.Response(410, json={"detail": {"code": "room_expired"}},
                                  headers={"x-cwnu-request-id": "observed", "x-private": "internal"})
        self.app.state.client = httpx.AsyncClient(transport=httpx.MockTransport(upstream))
        with self.socket(self.origin) as socket:
            socket.send_text('{"question":"q"}')
            meta = socket.receive_json()
            self.assertEqual(meta["status"], 410)
            self.assertEqual(meta["headers"]["x-cwnu-request-id"], "observed")
            self.assertNotIn("x-private", meta["headers"])
            self.assertIn(b"room_expired", socket.receive_bytes())
            self.assertEqual(socket.receive()["code"], 1000)

    def test_closing_tab_releases_incomplete_upstream_stream(self):
        released = Event()

        class PendingAnswer(httpx.AsyncByteStream):
            async def __aiter__(self):
                yield "첫".encode()
                await asyncio.Event().wait()

            async def aclose(self):
                released.set()

        self.app.state.client = httpx.AsyncClient(transport=httpx.MockTransport(
            lambda req: httpx.Response(200, stream=PendingAnswer())))
        with self.socket(self.origin) as socket:
            socket.send_text("{}")
            self.assertEqual(socket.receive_json()["status"], 200)
            self.assertEqual(socket.receive_bytes(), "첫".encode())
        self.assertTrue(released.wait(2))

    def test_other_browser_origin_cannot_open_student_socket(self):
        with self.assertRaises(WebSocketDisconnect) as closed:
            with self.socket("https://another.example"):
                self.fail("Unexpected connection")
        self.assertEqual(closed.exception.code, 1008)
