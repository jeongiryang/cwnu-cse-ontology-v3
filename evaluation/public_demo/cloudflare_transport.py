"""Read the same Cloudflare WebSocket frames used by the student's browser."""
import json
from urllib.parse import urlsplit

import httpx
from ops.demo.student_site import quick_origin


class SocketBytes(httpx.SyncByteStream):
    def __init__(self, socket):
        self.socket = socket

    def __iter__(self):
        from websockets.exceptions import ConnectionClosedOK, WebSocketException
        try:
            while True:
                chunk = self.socket.recv(timeout=48)
                if not isinstance(chunk, bytes):
                    raise httpx.ReadError("Unexpected public chat frame")
                yield chunk
        except ConnectionClosedOK:
            return
        except (OSError, TimeoutError, WebSocketException) as exc:
            raise httpx.ReadError("Public chat stream was interrupted") from exc

    def close(self):
        self.socket.close()


class StudentTransport(httpx.BaseTransport):
    def __init__(self, site):
        self.origin = quick_origin(site)
        if not self.origin:
            raise ValueError("A verified Cloudflare Quick Tunnel origin is required")
        self.http = httpx.HTTPTransport(trust_env=False)

    def handle_request(self, request):
        if request.method != "POST" or str(request.url) != self.origin + "/api/chat":
            return self.http.handle_request(request)
        from websockets.sync.client import connect
        from websockets.exceptions import WebSocketException
        socket = None
        try:
            socket = connect("wss://" + urlsplit(self.origin).netloc + "/api/chat/ws", origin=self.origin, proxy=None,
                             open_timeout=12, close_timeout=2, compression=None, max_size=8 * 1024 * 1024)
            socket.send(request.read().decode("utf8"))
            headers = json.loads(socket.recv(timeout=48))
            return httpx.Response(headers["status"], headers=headers["headers"], stream=SocketBytes(socket))
        except (OSError, TimeoutError, ValueError, KeyError, WebSocketException) as exc:
            if socket is not None:
                socket.close()
            raise httpx.ConnectError("Cannot open the public student stream", request=request) from exc

    def close(self):
        self.http.close()
