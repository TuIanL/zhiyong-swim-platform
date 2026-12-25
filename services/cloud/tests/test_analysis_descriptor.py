import hashlib
import json
from uuid import uuid4

import pytest
from alembic import command
from fastapi.testclient import TestClient
from jsonschema import ValidationError
from referencing.exceptions import NoSuchResource

from swimplatform import analysis_contract as contract, jcs
from swimplatform.config import ROOT
from swimplatform.models import AnalysisMediaDescriptor
from test_media_edge_intent import activate_node
from test_media_migration_guards import alembic_config
from test_media_sync_requests import count
from test_postgresql_inbox import assigned
from test_postgresql_task_control import controlled
from test_sync_inbox import flow, send
from test_task_control import auth, cancel

DOC = ROOT / "docs/contracts/analysis-gateway/v1"


def test_runtime_contract():
    for path in [*DOC.glob("*.schema.json"), DOC / "profiles.json"]:
        assert contract.ROOT.joinpath(path.name).read_bytes() == path.read_bytes()
    for path in (DOC / "examples/valid").glob("*.json"):
        contract.validate(path.name.split("--")[0], json.loads(path.read_bytes()))
    result = json.loads((DOC / "examples/valid/result--freestyle.json").read_bytes())
    contract.validate("common", result["version_manifest"], "#/$defs/version_manifest")
    for key in ("utc_timestamp", "id"):
        with pytest.raises(ValidationError):
            contract.validate("common", "2026-02-30T00:00:00Z", "#/$defs/" + key)
    with pytest.raises(NoSuchResource):
        contract.REGISTRY.get_or_retrieve("https://unknown.invalid/schema")


def test_jcs_vectors():
    vectors = json.loads((DOC / "jcs-vectors.json").read_bytes())
    for row in vectors["valid"]:
        data = jcs.canonicalize(jcs.parse(row["raw"].encode()))
        assert data.hex() == row["utf8_hex"]
        assert hashlib.sha256(data).hexdigest() == row["sha256"]
    for raw in vectors["reject"]:
        with pytest.raises(ValueError):
            jcs.parse(raw.encode())


def descriptor(c):
    path = "/api/v1/edge/analysis/captures/" + c["payload"]["capture_id"] + "/media-descriptor"
    return path, dict(session_id=c["session_id"], device_id=c["payload"]["device_id"],
                      sha256="a"*64, size_bytes=123, container="mp4", video_codec="h264",
                      duration_ms=1000, frame_rate=dict(num=30, den=1), width=1920, height=1080)


def test_auth_and_envelope(client, flow):
    org, _, token, *_, (_, c, _) = flow
    path, body = descriptor(c)
    for headers in ({}, org["oh"], auth("invalid")):
        response = client.put(path, headers=headers, content=b"/secret{")
        assert response.status_code == 401
        assert response.json()["detail"]["code"] == "edge_unauthorized"
    for raw in [b"/secret", b"{}", b'{"x":1,"x":2}', json.dumps(body).encode().ljust(65537),
                json.dumps(dict(body, result="/secret")).encode(),
                json.dumps(dict(body, width=0)).encode()]:
        response = client.put(path, headers=auth(token), content=raw)
        assert response.status_code == 422
        assert response.json() == {"detail": dict(code="validation_failed", retryable=False,
                                                  message="分析请求不符合契约")}


@pytest.mark.parametrize("conflict", [True, False])
def test_projection(client, flow, app, conflict):
    org, _, token, _, _, task, (a, c, _) = flow
    path, body = descriptor(c)

    def put(key=token, **changes):
        return client.put(path, headers=auth(key), json={**body, **changes})

    assert put().status_code == 404
    if conflict:
        assert cancel(client, org, task).is_success
    assert send(client, token, a).is_success
    assert send(client, token, c).is_success
    if conflict:
        assert put().status_code == 404
        assert count(app, AnalysisMediaDescriptor) == 0
        return
    other = activate_node(client, org["oh"], org["base"], name="N2", key="second-node")[1]
    sites = f"/api/v1/tenants/{org['tenant']['id']}/sites"
    site = client.post(sites, headers=org["oh"], json={"name": "S2"}).json()
    foreign = activate_node(client, org["oh"], sites + "/" + site["id"], key="foreign-node")[1]
    for response in (put(foreign), put(other), put(session_id=str(uuid4())), put(device_id=str(uuid4()))):
        assert response.status_code == 404
    first = put()
    assert first.status_code == 201
    assert first.json() == dict(body, capture_id=c["payload"]["capture_id"])
    different = put(width=720)
    assert different.status_code == 409
    assert different.json()["detail"]["code"] == "idempotency_conflict"
    replay = put()
    assert replay.status_code == 200 and replay.json() == first.json()
    assert count(app, AnalysisMediaDescriptor) == 1


@pytest.mark.postgresql
@pytest.mark.parametrize("reverse", [False, True])
def test_pg_descriptor(controlled, assigned, reverse):
    app, ordered, _, _, token, *_, database = controlled
    a, c, _ = assigned[1]
    with TestClient(app) as client:
        assert send(client, token, a).is_success
        assert send(client, token, c).is_success
    path, body = descriptor(c)
    left, right = ordered(lambda client: client.put(path, json=body, headers=auth(token)),
                          lambda client: client.put(path, json=dict(body, width=720), headers=auth(token)),
                          reverse)
    winner, loser = (right, left) if reverse else (left, right)
    assert winner.status_code == 201 and loser.status_code == 409
    assert loser.json()["detail"]["code"] == "idempotency_conflict"
    with pytest.raises(RuntimeError, match="analysis_media_descriptors"):
        command.downgrade(alembic_config(database.migration_url), "20261220_0007")
    assert count(app, AnalysisMediaDescriptor) == 1


@pytest.mark.sqlite
def test_sqlite_descriptor_downgrade(client, flow, app):
    _, _, token, *_, (a, c, _) = flow
    for item in (a, c):
        assert send(client, token, item).is_success
    path, body = descriptor(c)
    raw = json.dumps(body).encode().ljust(65536)
    assert client.put(path, headers=auth(token), content=iter([raw, b" "])).status_code == 422
    assert client.put(path, headers=auth(token), content=raw).status_code == 201
    with pytest.raises(RuntimeError, match="analysis_media_descriptors"):
        command.downgrade(alembic_config(str(app.state.engine.url)), "20261220_0007")
    assert count(app, AnalysisMediaDescriptor) == 1


def test_analysis_outside_sync(app):
    schema = app.openapi()
    sync = schema["paths"]["/api/v1/edge/sync/events"]["post"]
    body = sync["requestBody"]["content"]["application/json"]["schema"]
    assert set(body["discriminator"]["mapping"]) == {
        "training_task.accepted", "training_task.finished", "capture.recorded"
    }
    registration = schema["paths"]["/api/v1/edge/analysis/captures/{capture_id}/media-descriptor"]["put"]
    assert registration["security"] == [{"EdgeCredential": []}]
    assert registration["operationId"] == "registerEdgeCaptureMediaDescriptor"
    assert set(registration["responses"]) == {"200", "201", "401", "404", "409", "422", "429"}
