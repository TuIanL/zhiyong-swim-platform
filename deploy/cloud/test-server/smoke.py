"""用虚构数据走一遍完整 HTTP 流程。只读取仓库里的合成视频和契约示例，不含真实学员数据。

分析结果取自契约示例文件，数值是编造的，只验证接口，不代表识别能力。
"""
import hashlib
import json
import os
import secrets
import sys
import time
import urllib.error
import urllib.request
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import httpx
from swimplatform.analysis_tasks import BASE, digest

src = Path(sys.argv[1])
video = (src / "services/cloud/tests/fixtures/synthetic-swim.mp4").read_bytes()
example = json.loads((src / "docs/contracts/analysis-gateway/v1/examples/valid/result--freestyle.json").read_bytes())
run = datetime.now(UTC).strftime("%m%d%H%M%S") + secrets.token_hex(2)
api = httpx.Client(base_url=os.getenv("SMOKE_URL", "http://127.0.0.1:18200"), timeout=30)
V = "/api/v1"


def call(method, path, headers=None, key=None, expect=None, **kw):
    headers = {**(headers or {}), **({"Idempotency-Key": f"{key}-{run}"} if key else {})}
    r = api.request(method, path, headers=headers, **kw)
    if (r.status_code != expect) if expect else (not r.is_success):
        sys.exit(f"失败：{method} {path} → {r.status_code} {r.text[:500]}")
    return r.json() if r.content else None


def step(text):
    print("通过：", text, flush=True)


def account(name):
    # 密码只在内存中使用，不输出、不落盘。
    login = {"email": f"{name}-{run}@example.test", "password": secrets.token_urlsafe(18) + "aA1!"}
    user = call("POST", V + "/auth/register", json={**login, "display_name": f"测试{name}"})
    token = call("POST", V + "/auth/login", json=login)["access_token"]
    return user, {"Authorization": "Bearer " + token}


assert call("GET", "/health")["status"] == "ok" and call("GET", "/ready")["status"] == "ready"
_, owner = account("owner")
coach_user, coach = account("coach")
_, outsider = account("outsider")
tenant = call("POST", V + "/tenants", owner, json={"name": "虚构俱乐部", "slug": "smoke-" + run})
t = f"{V}/tenants/{tenant['id']}"
site = call("POST", t + "/sites", owner, json={"name": "虚构场馆"})
base = f"{t}/sites/{site['id']}"
call("POST", t + "/members", owner, json={"user_id": coach_user["id"], "role": "coach"})
call("POST", base + "/members", owner, json={"user_id": coach_user["id"]})
step("注册、登录、俱乐部、场馆、教练授权")

node = call("POST", base + "/edge-nodes", owner, "node", json={"name": "虚构节点"})
call("PATCH", f"{base}/edge-nodes/{node['id']}", owner, json={"status": "active"})
edge = {"Authorization": "Bearer " + call("POST", f"{base}/edge-nodes/{node['id']}/credentials", owner, "cred", json={})["token"]}
device = call("POST", base + "/devices", owner, "device", json={"edge_node_id": node["id"], "name": "虚构摄像头"})
call("POST", V + "/edge/heartbeat", edge, json={})
session = call("POST", base + "/training-sessions", coach, "session", json={"title": "虚构训练"})
s = f"{base}/training-sessions/{session['id']}"
task = call("POST", base + "/training-tasks", owner, "assign",
            json={"session_id": session["id"], "edge_node_id": node["id"], "work_kind": "capture_demo"})
capture = str(uuid4())
for n, (kind, payload) in enumerate([("training_task.accepted", {}),
                                     ("capture.recorded", {"device_id": device["id"], "capture_id": capture})], 1):
    got = call("POST", V + "/edge/sync/events", edge, json={
        "tenant_id": tenant["id"], "site_id": site["id"], "edge_node_id": node["id"], "session_id": session["id"],
        "task_id": task["task_id"], "assignment_id": task["assignment_id"], "schema_version": 1, "task_version": 1,
        "sequence": n, "event_id": str(uuid4()), "type": kind, "payload": payload,
        "occurred_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")})
    assert got["disposition"] == "applied", got
step("Edge 心跳、训练任务下发、采集事件同步")

sha = hashlib.sha256(video).hexdigest()
sync = call("POST", s + "/media-sync-requests", owner, json={
    "capture_id": capture, "target_edge_node_id": node["id"], "target_device_id": device["id"], "purpose": "coach_review"})
intent = call("POST", f"{V}/edge/sessions/{session['id']}/upload-sessions", edge, "intent", json={
    "device_id": device["id"], "expected_size_bytes": len(video), "expected_sha256": sha, "media_type": "video/mp4",
    "capture_metadata": {"device_time_basis": "unknown", "video_timebase_kind": "relative", "device_clock_source": "unknown"},
    "media_sync_request_id": sync["id"], "capture_id": capture})
up = f"{V}/edge/upload-sessions/{intent['upload_session']['id']}"
for _ in range(30):
    signed = call("POST", up + "/part-urls", edge, json={"part_numbers": [1]})
    if signed.get("items"):
        break
    time.sleep(1)
with urllib.request.urlopen(urllib.request.Request(signed["items"][0]["url"], data=video, method="PUT"), timeout=30) as r:
    etag = r.headers["ETag"]
call("PUT", up + "/parts/1", edge, json={"etag": etag, "size_bytes": len(video)})
call("POST", up + "/complete", edge, "complete", json={"parts": [{"part_number": 1, "etag": etag}]})
asset = f"{base}/video-assets/{intent['asset']['id']}"
for _ in range(60):
    state = call("GET", asset, owner)
    if state["status"] != "pending_upload":
        break
    time.sleep(1)
assert state["status"] == "ready" and state["checksum_sha256"] == sha, state
step("分片上传、后台校验（ffprobe）、视频就绪")

url = call("POST", asset + "/playback-url", owner)["url"]
with urllib.request.urlopen(urllib.request.Request(url, headers={"Range": "bytes=0-63"}), timeout=30) as r:
    assert r.status == 206 and r.read() == video[:64]
try:
    urllib.request.urlopen(url.split("?")[0], timeout=30)
    sys.exit("失败：未签名地址竟能读取视频")
except urllib.error.HTTPError as e:
    assert e.code in (401, 403)
call("POST", asset + "/playback-url", outsider, expect=404)
step("签名播放地址可用；无签名、外部账号都读不到")

E = V + "/edge/analysis"
call("PUT", f"{E}/captures/{capture}/media-descriptor", edge, json={
    "session_id": session["id"], "device_id": device["id"], "sha256": sha, "size_bytes": len(video), "container": "mp4",
    "video_codec": "h264", "duration_ms": 1000, "frame_rate": {"num": 30, "den": 1}, "width": 1920, "height": 1080})
created = call("POST", s + "/analysis-tasks", owner, "analysis", json={"capture_id": capture})["task"]
tid = created["analysis_task_id"]
polled = call("GET", E + "/assignments", edge)["assignments"]
assert tid in json.dumps(polled), polled
example.update(analysis_task_id=tid, input=created["input"])
attempt = {"analysis_run_id": str(uuid4()), "attempt": 1}
events = f"{E}/tasks/{tid}/events"
call("POST", events, edge, "start", json={**attempt, "type": "run_started", "version_manifest": example["version_manifest"]})
body = {**BASE, **attempt, **created["input"], "analysis_task_id": tid, "analysis_profile": example["analysis_profile"],
        "result_digest": digest(example), "result": example}
receipt = call("POST", f"{E}/tasks/{tid}/result", edge, "result", json=body)
assert call("POST", f"{E}/tasks/{tid}/result", edge, "result", json=body) == receipt
end = call("POST", events, edge, "finish", json={**attempt, "type": "run_finished", "state": "succeeded"})
assert end["task"]["state"] == "succeeded", end
step("分析任务创建、Edge 领取、结果入库（契约示例数据）、重复提交不重复入库")
print("全部通过，批次", run)
