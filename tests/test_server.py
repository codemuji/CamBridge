import http.client
import json
import threading

import pytest

from cambridge.config import ServeConfig, private_ipv4_addresses
from cambridge.server import make_server


@pytest.fixture
def http_server():
    """Plain-HTTP server on loopback, ephemeral port — no TLS needed for
    testing routing and content."""
    config = ServeConfig(host="127.0.0.1", port=0)
    server = make_server(config)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield server
    server.shutdown()
    server.server_close()
    thread.join(timeout=5)


def get(server, path):
    port = server.server_address[1]
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    conn.request("GET", path)
    resp = conn.getresponse()
    body = resp.read()
    conn.close()
    return resp.status, resp.getheader("Content-Type"), body


def test_root_serves_check_page(http_server):
    status, ctype, body = get(http_server, "/")
    assert status == 200
    assert "text/html" in ctype
    assert b"CamBridge" in body
    assert b"getUserMedia" not in body  # JS is a separate asset


def test_static_assets_served(http_server):
    for path, needle in (("/check.js", b"getUserMedia"),
                         ("/check.css", b"btn")):
        status, ctype, body = get(http_server, path)
        assert status == 200, path
        assert needle in body


def test_ping_endpoint(http_server):
    status, ctype, body = get(http_server, "/api/ping")
    assert status == 200
    assert json.loads(body) == {"ok": True, "service": "cambridge"}


def test_missing_and_traversal_404(http_server):
    for path in ("/nope", "/../pyproject.toml", "/%2e%2e/pyproject.toml"):
        status, _, body = get(http_server, path)
        assert status == 404, path


def test_security_headers(http_server):
    _, _, _ = get(http_server, "/api/ping")
    port = http_server.server_address[1]
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    conn.request("GET", "/api/ping")
    resp = conn.getresponse()
    resp.read()
    assert resp.getheader("Cache-Control") == "no-store"
    assert resp.getheader("Referrer-Policy") == "no-referrer"
    conn.close()


def test_post_without_hub_reports_unavailable(http_server):
    """Without a StreamHub (layout-test mode) the API reports 503."""
    port = http_server.server_address[1]
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    conn.request("POST", "/api/offer", body="{}",
                 headers={"Content-Type": "application/json"})
    resp = conn.getresponse()
    assert resp.status == 503
    conn.close()


def test_private_address_detection_is_sane():
    """Machine-dependent but must only ever return private IPv4 strings."""
    import ipaddress
    for addr in private_ipv4_addresses():
        ip = ipaddress.ip_address(addr)
        assert ip.version == 4
        assert ip.is_private and not ip.is_loopback and not ip.is_link_local
