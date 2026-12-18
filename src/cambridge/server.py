"""HTTPS server for the phone-facing pages.

Milestone 1 scope: serve the camera check page and a liveness endpoint.
Pairing, offers and tickets arrive in Milestone 2 — this module is already
structured so those become authenticated POST routes later.

Design notes:
- stdlib ``http.server`` for now: the page is static files plus one JSON
  endpoint, so an async framework would be weight without benefit. The
  handler class is small enough to swap for FastAPI later if needed.
- ThreadingHTTPServer: each phone request gets a thread; M1 has exactly one
  client, and threads keep blocking file I/O off each other later.
- No query strings or bodies are logged (F10: never log tickets/SDP later).
"""

from __future__ import annotations

import json
import ssl
from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

from .config import ServeConfig
from .hub import MAX_BODY_BYTES, HubError, StreamHub

WEB_ROOT = Path(__file__).resolve().parent / "web"

_CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".json": "application/json",
    ".png": "image/png",
    ".svg": "image/svg+xml",
}


class PhoneHandler(BaseHTTPRequestHandler):
    """Phone-facing routes: static shell + authenticated JSON API."""

    web_root: Path = WEB_ROOT
    hub: StreamHub | None = None
    server_version = "CamBridge/0.1"

    # ---- plumbing -----------------------------------------------------

    def log_message(self, fmt: str, *args) -> None:
        # Path only — never the query string (future tickets live there).
        print(f"{self.address_string()} {self.command} {self.path.split('?')[0]}")

    def _send(self, status: int, body: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, obj: dict, status: int = 200) -> None:
        self._send(status, json.dumps(obj).encode(), "application/json")

    # ---- routes --------------------------------------------------------

    def do_GET(self) -> None:  # noqa: N802 (stdlib naming)
        path = self.path.split("?", 1)[0]
        if path == "/api/ping":
            self._json({"ok": True, "service": "cambridge"})
            return
        if path == "/":
            path = "/app.html"
        self._serve_static(path)

    # ---- POST API (Milestone 2 contract) ----------------------------------

    def do_POST(self) -> None:  # noqa: N802
        path = self.path.split("?", 1)[0]
        if self.hub is None:
            self._json({"error": "pairing unavailable"}, status=503)
            return
        if not self._origin_ok():
            self._json({"error": "forbidden origin"}, status=403)
            return
        body = self._read_json_body()
        if body is None:
            return  # response already sent
        try:
            if path == "/api/pair":
                self._json(self.hub.pair(str(body.get("ticket", ""))))
            elif path == "/api/offer":
                self._json(self.hub.handle_offer(
                    self._bearer(), body))
            elif path == "/api/heartbeat":
                self._json(self.hub.heartbeat(self._bearer()))
            elif path == "/api/stop":
                self.hub.request_stop()
                self._json({"ok": True})
            else:
                self._json({"error": "not found"}, status=404)
        except HubError as exc:
            self._json({"error": exc.message}, status=exc.status)
        except Exception as exc:
            self.log_error("POST %s failed: %r", path, exc)
            self._json({"error": "internal error"}, status=500)

    def _origin_ok(self) -> bool:
        """If an Origin header is present it must match the Host we serve on.
        Browsers send Origin on POST fetch; its absence is allowed for
        non-browser clients but same-host pages always send it."""
        origin = self.headers.get("Origin")
        if origin is None:
            return True
        return urlparse(origin).netloc == self.headers.get("Host")

    def _bearer(self) -> str:
        auth = self.headers.get("Authorization", "")
        if auth.startswith("Bearer "):
            return auth[7:]
        return ""

    def _read_json_body(self) -> dict | None:
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            length = 0
        if length <= 0 or length > MAX_BODY_BYTES:
            self._json({"error": "bad request size"}, status=413)
            return None
        try:
            data = json.loads(self.rfile.read(length))
        except (json.JSONDecodeError, UnicodeDecodeError):
            self._json({"error": "invalid JSON"}, status=400)
            return None
        if not isinstance(data, dict):
            self._json({"error": "JSON object required"}, status=400)
            return None
        return data

    def _serve_static(self, url_path: str) -> None:
        # Normalize and confine to web_root — no directory traversal.
        rel = url_path.lstrip("/")
        candidate = (self.web_root / rel).resolve()
        if not candidate.is_relative_to(self.web_root.resolve()) or not candidate.is_file():
            self._json({"error": "not found"}, status=404)
            return
        content_type = _CONTENT_TYPES.get(candidate.suffix.lower(),
                                          "application/octet-stream")
        self._send(200, candidate.read_bytes(), content_type)


class _CamBridgeHTTPServer(ThreadingHTTPServer):
    # On Windows, SO_REUSEADDR lets a second process bind the same port and
    # silently steal connections. Refuse reuse so a duplicate CamBridge fails
    # loudly with "address already in use" instead.
    allow_reuse_address = False
    daemon_threads = True


def make_server(config: ServeConfig,
                hub: StreamHub | None = None) -> ThreadingHTTPServer:
    """Build (but do not start) the HTTP server for ``config``.

    TLS is applied here when certfile/keyfile are set; without them the
    server is plain HTTP — useful for layout tests, useless for the camera
    (secure context required). ``hub`` enables the pairing/streaming API.
    """
    handler = type("BoundPhoneHandler", (PhoneHandler,), {})
    handler.web_root = config.web_root or WEB_ROOT
    handler.hub = hub
    server = _CamBridgeHTTPServer((config.host, config.port), handler)
    if config.certfile and config.keyfile:
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(config.certfile, config.keyfile)
        server.socket = context.wrap_socket(server.socket, server_side=True)
    return server
