import hashlib
import json
import subprocess
import sys
from contextlib import closing
from http.client import HTTPConnection
from urllib.parse import urlencode

import pytest

from support import SCOPE, admit, cli_env, run, service_process, uid
from test_media import publish
from test_recovery import ready


DIRECTORY = "/v1/local/recordings"
TOKEN_ENV = "EDGE_LOCAL_MEDIA_TOKEN"
TOKEN = "synthetic-media-operator-token-1"
AUTH = f"Bearer {TOKEN}"


def request(port, path, *authorization, timeout=3, ranges=(), if_range=None):
    with closing(HTTPConnection("127.0.0.1", port, timeout=timeout)) as connection:
        connection.putrequest("GET", path)
        for value in authorization:
            connection.putheader("Authorization", value)
        for value in ranges:
            connection.putheader("Range", value)
        if if_range is not None:
            connection.putheader("If-Range", if_range)
        connection.endheaders()
        response = connection.getresponse()
        body = response.read()
        if response.headers.get_content_type() == "application/json":
            body = json.loads(body)
        return response.status, response.headers, body


def probe_ready(port, state):
    def probe(path):
        status, _, body = request(port, path)
        return status, body
    return ready(probe, state)


def test_media_http_is_disabled_by_default_and_preserves_diagnostics(root):
    with service_process(root, extra_env={TOKEN_ENV: TOKEN}) as (server, port):
        assert probe_ready(port, "ready")[0] == 200
        assert request(port, DIRECTORY, AUTH)[0] == 404
        assert request(port, "/healthz")[2] == {"alive": True}
        status, _, diagnostics = request(port, "/diagnostics")
        assert status == 200 and diagnostics["ready"] and diagnostics["sync"] == "paused"
    assert server.returncode == 0


@pytest.mark.parametrize(
    "token", [None, "", "invalid token".ljust(32, "x"), TOKEN[:-1]],
    ids=["missing", "empty", "invalid-alphabet", "31-characters"],
)
def test_media_http_refuses_to_start_without_valid_configuration(tmp_path, token):
    root = tmp_path / "uninitialized"
    env = cli_env(root)
    if token is None:
        env.pop(TOKEN_ENV, None)
    else:
        env[TOKEN_ENV] = token
    result = subprocess.run([sys.executable, "-m", "edge_runtime.cli", "serve", "--port", "0", "--local-media"],
                            env=env, capture_output=True, text=True, timeout=30)
    assert result.returncode == 1
    assert not result.stdout
    assert result.stderr.strip() == "Edge Runtime: invalid_local_media_token"
    assert not root.exists()


def test_media_http_authorizes_before_catalog_queries_and_returns_paginated_metadata(root):
    data = b"synthetic media"
    with run(root) as runtime:
        admit(runtime)
        published = {publish(runtime, ident, data=data): uid(ident) for ident in (101, 102)}
        publish(runtime, 103, recording=False)

    with service_process(root, arguments=("--local-media",), extra_env={TOKEN_ENV: TOKEN}) as (_, port):
        assert probe_ready(port, "ready")[0] == 200
        for values in ((), ("Bearer wrong-token",), ("Basic " + TOKEN,), (AUTH, AUTH), ("Bearer \xff",)):
            status, headers, body = request(port, DIRECTORY + "?limit=bad", *values)
            assert (status, body) == (401, {"error": "unauthorized"})
            assert headers["WWW-Authenticate"] == "Bearer"
            assert headers["Cache-Control"] == "no-store"

        status, headers, first = request(port, DIRECTORY + "?limit=1", f"bearer {TOKEN}")
        assert status == 200 and headers["Cache-Control"] == "no-store" and first["next_cursor"]
        query = urlencode({"limit": 1, "cursor": first["next_cursor"]})
        status, _, second = request(port, DIRECTORY + "?" + query, AUTH)
        assert status == 200 and second["next_cursor"] is None
        item_one, = first["items"]
        item_two, = second["items"]
        assert {item_one["file_id"], item_two["file_id"]} == published.keys()
        for item in (item_one, item_two):
            assert item == {
                "file_id": item["file_id"],
                "capture_id": published[item["file_id"]],
                "occurred_at": item["occurred_at"],
                "device_id": uid(70),
                "expected_size_bytes": len(data),
                "expected_sha256": hashlib.sha256(data).hexdigest(),
                "verification_url": f"{DIRECTORY}/{item['file_id']}/verification",
                "content_url": f"{DIRECTORY}/{item['file_id']}/content",
            }
            assert item["occurred_at"].endswith("Z")
        for suffix in ("verification", "content"):
            assert request(port, f"{DIRECTORY}/{uid(999)}/{suffix}", AUTH)[0] == 404
        assert TOKEN not in json.dumps([first, second]) and str(root) not in json.dumps([first, second])


def test_media_http_rejects_invalid_pagination_and_accepts_an_empty_catalog(root):
    with service_process(root, arguments=("--local-media",), extra_env={TOKEN_ENV: TOKEN}) as (_, port):
        assert probe_ready(port, "ready")[0] == 200
        for query in ("limit=0", "limit=51", "limit=1&limit=2", "limit=%2b1", "cursor=", "cursor=bad",
                      "limit=1&unknown=1", "limit=1&cursor=bad&extra=x", "limit=" + "1" * 256):
            status, _, body = request(port, DIRECTORY + "?" + query, AUTH)
            assert (status, body) == (400, {"error": "invalid_recording_query"})
        status, _, body = request(port, DIRECTORY, AUTH)
        assert (status, body) == (200, {"items": [], "next_cursor": None})


def test_media_http_rejects_a_runtime_with_identity_mismatch(root):
    wrong_scope = (*SCOPE[:2], uid(88))
    with service_process(root, wrong_scope, arguments=("--local-media",), extra_env={TOKEN_ENV: TOKEN}) as (_, port):
        assert probe_ready(port, "identity_mismatch")[0] == 503
        assert request(port, DIRECTORY)[0] == 401
        status, _, body = request(port, DIRECTORY, AUTH)
        assert (status, body) == (503, {"error": "recordings_unavailable"})
