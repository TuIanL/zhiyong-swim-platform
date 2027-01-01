"""Isolated, Cloud-authorized multipart upload of a published Edge capture."""

import http.client
import os
import re
import time
from datetime import UTC, datetime
from threading import Timer
from urllib.parse import parse_qs, urlsplit

from .adapters import Response
from .cloud_http import interrupt
from .db import LedgerError, canonical
from .protocol import capture_payload, parse, utc_value, uuid_value
from .recording import _snapshot


PART_BYTES = 16 * 1024 * 1024
MAX_OBJECT_BYTES = 2 * 1024 * 1024 * 1024
POLL_SECONDS = 30
EDGE_API = "/api/v1/edge"
CAPTURE_METADATA = {
    "device_time_basis": "unknown", "video_timebase_kind": "relative", "device_clock_source": "unknown",
}


class UploadRetry(LedgerError):
    def __init__(self, code, delay=0):
        super().__init__(code)
        self.delay = delay


def _expires(value):
    return datetime.fromisoformat(utc_value(value))


def _require_current(expiry):
    if datetime.now(UTC) >= expiry:
        raise LedgerError("media_sync_request_expired")


def _part_length(size, number):
    return min(PART_BYTES, size - (number - 1) * PART_BYTES)


class UploadAPI:
    def __init__(self, runtime, cloud):
        self.runtime = runtime
        self.cloud = cloud

    def call(self, method, route, data=None, key=None):
        request = self.runtime._request()
        if request is None:
            raise LedgerError("cloud_binding_paused")

        def send(current):
            status, raw, retry_after = self.cloud._exchange(
                method, EDGE_API + route, None if data is None else canonical(data).encode("utf-8"),
                current.connect_timeout, current.total_timeout, idempotency_key=key,
            )
            return Response(current.request_id, current.scope, status, self.cloud._decode(raw), retry_after)

        result = self.runtime._call(request, send)
        if not self.runtime._authenticated(request, result):
            raise LedgerError("cloud_binding_paused")
        if result.status == 429 or result.status >= 500:
            raise UploadRetry("media_upload_cloud_unavailable", result.retry_after or 0)
        return result


def _body(response, *statuses):
    if response.status not in statuses or not isinstance(response.body, dict):
        raise LedgerError("media_upload_request_rejected")
    return response.body


def _error_code(response):
    detail = response.body.get("detail") if isinstance(response.body, dict) else None
    return detail.get("code") if isinstance(detail, dict) else None


def _local_file(runtime, session, capture, device):
    with runtime.db.read() as db:
        rows = db.execute("""SELECT f.file_id, f.expected_size, f.expected_hash, c.payload
            FROM capture AS c
            JOIN file_record AS f ON f.file_id=c.file_id AND f.assignment_id=c.assignment_id AND f.capture_id=c.capture_id
            JOIN assignment AS a ON a.assignment_id=c.assignment_id
            JOIN task AS t ON t.task_id=a.task_id
            WHERE t.session_id=? AND c.capture_id=? AND f.state='available'""", (session, capture)).fetchall()
    if len(rows) != 1 or capture_payload(parse(rows[0]["payload"]))["device_id"] != device:
        return None
    return rows[0]


def _file_unchanged(source, snapshot):
    if _snapshot(os.fstat(source.fileno())) != snapshot:
        raise LedgerError("media_upload_file_changed")


def _part_chunks(source, size, snapshot):
    while size:
        _file_unchanged(source, snapshot)
        chunk = source.read(min(size, 1024 * 1024))
        if not chunk:
            raise LedgerError("media_upload_file_changed")
        size -= len(chunk)
        yield chunk
    _file_unchanged(source, snapshot)


def storage_port(origin):
    match = re.fullmatch(r"http://127\.0\.0\.1:([0-9]{1,5})", origin)
    if not match or not 1 <= int(match[1]) <= 65535:
        raise LedgerError("isolated_storage_origin_required")
    return int(match[1])


def put_part(port, signed, number, source, length, snapshot, request_expiry):
    target = urlsplit(signed["url"])
    if (target.scheme != "http" or target.netloc != f"127.0.0.1:{port}" or target.fragment
            or not target.path.startswith("/") or parse_qs(target.query).get("partNumber") != [str(number)]
            or signed["required_headers"] != {}):
        raise LedgerError("unsafe_media_part_url")
    expiry = _expires(signed["expires_at"])
    deadline = time.monotonic() + 30

    def remaining():
        now = datetime.now(UTC)
        authorized = (request_expiry - now).total_seconds()
        if authorized <= 0:
            raise LedgerError("media_sync_request_expired")
        available = (expiry - now).total_seconds()
        if available <= 0:
            raise UploadRetry("media_part_url_expired")
        budget = min(deadline - time.monotonic(), available, authorized)
        if budget <= 0:
            raise UploadRetry("media_part_transport_unavailable")
        return budget

    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=min(2, remaining()))
    timer = None
    try:
        connection.connect()
        timeout = remaining()
        connection.sock.settimeout(timeout)
        timer = Timer(timeout, interrupt, args=(connection.sock,))
        timer.daemon = True
        timer.start()
        connection.request("PUT", f"{target.path}?{target.query}", body=_part_chunks(source, length, snapshot),
                           headers={"Content-Length": str(length)})
        with connection.getresponse() as response:
            tag = response.getheader("ETag")
            if response.status != 200 or not isinstance(tag, str) or not 1 <= len(tag) <= 512:
                raise UploadRetry("media_part_put_rejected")
            return tag
    except (OSError, http.client.HTTPException):
        raise UploadRetry("media_part_transport_unavailable") from None
    finally:
        if timer is not None:
            timer.cancel()
        connection.close()


def _begin(api, request_id, session, capture, device, size, digest):
    reply = api.call("POST", f"/sessions/{session}/upload-sessions", {
        "media_sync_request_id": request_id, "capture_id": capture, "device_id": device,
        "expected_size_bytes": size, "expected_sha256": digest, "media_type": "video/mp4",
        "capture_metadata": CAPTURE_METADATA,
    }, key="edge-intent-" + request_id)
    if reply.status == 409:
        code = _error_code(reply)
        if code in {"sync_request_fulfilled", "capture_upload_in_progress"}:
            return None, {"status": code}
    body = _body(reply, 201)
    if body["asset"]["source_capture_id"] != capture or body["asset"]["session_id"] != session:
        raise LedgerError("media_upload_capture_mismatch")
    return uuid_value(body["upload_session"]["id"]), None


def _confirmed(api, path, count, size):
    page = _body(api.call("GET", path + "/parts?limit=128"), 200)
    if page.get("next_cursor") is not None or not isinstance(page["items"], list):
        raise LedgerError("unexpected_media_part_list")
    parts = {}
    for row in page["items"]:
        number, tag = row["part_number"], row["etag"]
        if (type(number) is not int or not 1 <= number <= count or number in parts
                or row["size_bytes"] != _part_length(size, number) or not isinstance(tag, str)
                or not 1 <= len(tag) <= 512 or row["state"] != "confirmed"):
            raise LedgerError("unexpected_media_part_receipt")
        parts[number] = tag
    return parts


def _transfer(api, port, upload_id, source, snapshot, size, digest, expiry):
    path = "/upload-sessions/" + upload_id
    upload = _body(api.call("GET", path), 200)
    if (upload["id"], upload["initiator_edge_node_id"], upload["expected_size_bytes"], upload["expected_sha256"]) != (
            upload_id, api.runtime.scope[2], size, digest):
        raise LedgerError("media_upload_binding_mismatch")
    if upload["status"] in {"completing", "completed"}:
        return {"status": upload["status"]}
    if upload["status"] != "uploading":
        raise LedgerError("media_upload_not_open")
    count = (size + PART_BYTES - 1) // PART_BYTES
    if upload["part_size_bytes"] is None:
        _require_current(expiry)
        reply = api.call("POST", path + "/part-urls", {"part_numbers": [1]})
        _body(reply, 200, 202)
        return {"status": "preparing", "retry_after": reply.retry_after or 0}
    if upload["part_size_bytes"] != PART_BYTES or upload["part_count"] != count:
        raise LedgerError("unexpected_media_part_layout")
    parts = _confirmed(api, path, count, size)
    uploaded = []
    for number in range(1, count + 1):
        if number in parts:
            continue
        _require_current(expiry)
        reply = api.call("POST", path + "/part-urls", {"part_numbers": [number]})
        result = _body(reply, 200, 202)
        if reply.status == 202:
            return {"status": "preparing", "retry_after": reply.retry_after or 0}
        signed, = result["items"]
        length = _part_length(size, number)
        if signed["part_number"] != number or signed["expected_size_bytes"] != length:
            raise LedgerError("unexpected_media_part_layout")
        _require_current(expiry)
        source.seek((number - 1) * PART_BYTES)
        etag = put_part(port, signed, number, source, length, snapshot, expiry)
        receipt = _body(api.call("PUT", path + f"/parts/{number}", {"etag": etag, "size_bytes": length}), 200)
        if (receipt["part_number"] != number or receipt["size_bytes"] != length
                or receipt["etag"].strip('"') != etag.strip('"') or receipt["state"] != "confirmed"):
            raise LedgerError("unexpected_media_part_receipt")
        parts[number] = receipt["etag"]
        uploaded.append(number)
    _require_current(expiry)
    _file_unchanged(source, snapshot)
    complete = api.call("POST", path + "/complete", {"parts": [
        {"part_number": number, "etag": parts[number]} for number in sorted(parts)
    ]}, key="edge-complete-" + upload_id)
    _body(complete, 200, 202)
    return {"status": "completed" if complete.status == 200 else "completing",
            "uploaded_parts": uploaded, "retry_after": complete.retry_after or 0}


def _sync_one(runtime, cloud, port):
    api = UploadAPI(runtime, cloud)
    page = _body(api.call("GET", "/media-sync-requests?limit=1"), 200)
    items = page["items"]
    if not isinstance(items, list) or len(items) > 1:
        raise LedgerError("invalid_pending_media_list")
    if not items:
        return {"status": "idle"}
    request = items[0]
    request_id, session, capture, device = (uuid_value(request[key]) for key in (
        "media_sync_request_id", "session_id", "capture_id", "device_id",
    ))
    expiry = _expires(request["expires_at"])
    _require_current(expiry)
    row = _local_file(runtime, session, capture, device)
    if row is None:
        return {"status": "local_capture_unavailable"}
    size, digest = row["expected_size"], row["expected_hash"]
    if not 0 < size <= MAX_OBJECT_BYTES:
        raise LedgerError("media_upload_size_limit")
    source = runtime.files.reference(row["file_id"], max_bytes=MAX_OBJECT_BYTES, report_integrity=True)
    if source is None:
        return {"status": "local_capture_unavailable"}
    with source:
        snapshot = _snapshot(os.fstat(source.fileno()))
        if snapshot[2] != size or runtime.files._digest(source.fileno(), size) != digest:
            raise LedgerError("media_upload_file_mismatch")
        _file_unchanged(source, snapshot)
        _require_current(expiry)
        upload_id = request["upload_session_id"]
        if upload_id is None:
            upload_id, skipped = _begin(api, request_id, session, capture, device, size, digest)
            if skipped:
                return skipped
        return _transfer(api, port, uuid_value(upload_id), source, snapshot, size, digest, expiry)


def sync_one(runtime, cloud, port):
    try:
        return _sync_one(runtime, cloud, port)
    except TimeoutError:
        raise UploadRetry("media_upload_transport_unavailable") from None
    except (KeyError, TypeError, ValueError, AttributeError):
        # Provider URLs, response bodies and credentials are never part of diagnostics.
        raise LedgerError("invalid_media_upload_response") from None
