"""HTTP-level tests for the Milestone 2 session API.

Uses a real StreamHub (its asyncio loop thread) behind plain HTTP — same
code path as production minus TLS.
"""

import http.client
import json
import threading

import pytest

from cambridge.config import ServeConfig
from cambridge.hub import StreamHub
from cambridge.server import make_server


@pytest.fixture
def api_server():
    hub = StreamHub()
    hub.start()
    config = ServeConfig(host="127.0.0.1", port=0)
    server = make_server(config, hub=hub)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield server, hub
    hub.request_stop()
    server.shutdown()
    server.server_close()
    thread.join(timeout=5)
    hub.shutdown()


def request(server, method, path, body=None, headers=None):
    port = server.server_address[1]
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    hdrs = {"Content-Type": "application/json"}
    if headers:
        hdrs.update(headers)
    conn.request(method, path,
                 body=json.dumps(body) if body is not None else None,
                 headers=hdrs)
    resp = conn.getresponse()
    data = resp.read()
    conn.close()
    try:
        parsed = json.loads(data)
    except json.JSONDecodeError:
        parsed = data
    return resp.status, parsed


def pair(server, hub):
    ticket = hub.issue_ticket()
    status, body = request(server, "POST", "/api/pair", {"ticket": ticket})
    assert status == 200, body
    return body["credential"]


def test_pair_rejects_bad_ticket(api_server):
    server, _ = api_server
    status, body = request(server, "POST", "/api/pair", {"ticket": "nope"})
    assert status == 403
    assert "error" in body


def test_pair_then_heartbeat_then_stop(api_server):
    server, hub = api_server
    cred = pair(server, hub)

    status, body = request(server, "POST", "/api/heartbeat", {},
                           {"Authorization": f"Bearer {cred}"})
    assert status == 200
    assert body["intent"] == "paired"
    assert body["generation"] == 0

    status, body = request(server, "POST", "/api/stop", {},
                           {"Authorization": f"Bearer {cred}"})
    assert status == 200

    # After stop, credentials are dead.
    status, _ = request(server, "POST", "/api/heartbeat", {},
                        {"Authorization": f"Bearer {cred}"})
    assert status == 401


def test_pair_ticket_is_single_use(api_server):
    server, hub = api_server
    ticket = hub.issue_ticket()
    s1, _ = request(server, "POST", "/api/pair", {"ticket": ticket})
    assert s1 == 200
    # Replay the same ticket — must fail even though a session exists.
    s2, _ = request(server, "POST", "/api/pair", {"ticket": ticket})
    assert s2 == 403


def test_offer_requires_auth(api_server):
    server, hub = api_server
    pair(server, hub)
    status, _ = request(server, "POST", "/api/offer",
                        {"generation": 1, "type": "offer", "sdp": "x"})
    assert status == 401


def test_offer_rejects_bad_sdp(api_server):
    server, hub = api_server
    cred = pair(server, hub)
    status, body = request(
        server, "POST", "/api/offer",
        {"generation": 1, "type": "offer", "sdp": "not an sdp"},
        {"Authorization": f"Bearer {cred}"})
    assert status == 400
    assert "error" in body


def test_offer_rejects_stale_generation(api_server):
    server, hub = api_server
    cred = pair(server, hub)
    status, _ = request(
        server, "POST", "/api/offer",
        {"generation": -5, "type": "offer", "sdp": "x"},
        {"Authorization": f"Bearer {cred}"})
    assert status == 409


def test_oversized_body_rejected(api_server):
    server, _ = api_server
    port = server.server_address[1]
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    conn.request("POST", "/api/pair", body="x" * (400 * 1024),
                 headers={"Content-Type": "application/json"})
    resp = conn.getresponse()
    assert resp.status == 413
    conn.close()


def test_origin_mismatch_rejected(api_server):
    server, hub = api_server
    status, _ = request(server, "POST", "/api/pair", {"ticket": "x"},
                        {"Origin": "https://evil.example.com"})
    assert status == 403


def test_get_root_serves_app_page(api_server):
    server, _ = api_server
    port = server.server_address[1]
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    conn.request("GET", "/")
    resp = conn.getresponse()
    body = resp.read()
    conn.close()
    assert resp.status == 200
    assert b"CamBridge" in body
    assert b"app.js" in body
