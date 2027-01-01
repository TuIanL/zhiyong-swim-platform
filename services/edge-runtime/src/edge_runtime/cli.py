import argparse
import json
import os
import random
import re
import signal
import sqlite3
import sys
import time
from concurrent.futures import Future
from hmac import compare_digest
from http.server import BaseHTTPRequestHandler
from threading import BoundedSemaphore, Event, Lock, Thread
from pathlib import Path
from urllib.parse import parse_qs

from .adapters import FakeNetwork, IsolatedTiming, MockCloudAdapter, SystemClock, stamp
from .binding import IsolatedBindingRegistry
from .cloud_http import LoopbackCloudAdapter
from .db import LedgerError, initialize, upgrade
from .files import FileIntegrityError
from .local_http import BoundedHTTPServer, send_stream_chunk
from .media import RecordingProbeTimeout, RecordingQueryError, checked_recording, list_recordings, verify_recording
from .media_upload import POLL_SECONDS, UploadRetry, storage_port, sync_one
from .mp4_import import import_mp4
from .protocol import ContractError, uuid_value
from .recording import (DEFAULT_MAX_PENDING_SEGMENTS, DEFAULT_MAX_SCRATCH_BYTES, RecordingError, record_assignment,
                        record_segments, replay_assignment_segment)
from .runtime import Runtime


MAX_MEDIA_HANDLERS = 2
OTHER_HTTP_HANDLERS = 4


def config():
    if os.environ.get("EDGE_PROFILE") != "isolated":
        raise ValueError("isolated_profile_required")
    root = os.environ["EDGE_DATA_DIR"]
    binding = tuple(uuid_value(os.environ["EDGE_" + name]) for name in ("TENANT_ID", "SITE_ID", "NODE_ID"))
    return root, binding


def _recording_params(query):
    try:
        if len(query) > 256:
            raise ValueError
        fields = parse_qs(query, keep_blank_values=True, strict_parsing=True, max_num_fields=2, errors="strict")
        if fields.keys() - {"limit", "cursor"} or any(len(values) != 1 for values in fields.values()):
            raise ValueError
        limit, = fields.get("limit", ["20"])
        if not re.fullmatch(r"[0-9]{1,2}", limit):
            raise ValueError
        cursor, = fields.get("cursor", [None])
        return {"limit": int(limit), "cursor": cursor}
    except ValueError:
        raise RecordingQueryError("invalid_recording_query") from None


def _range_number(digits, size):
    # Larger values only distinguish a rejected start from a clipped end or suffix.
    significant = digits.lstrip("0")
    return min(int(significant or "0"), size) if len(significant) <= len(str(size)) else size


def _byte_range(value, size):
    match = re.fullmatch(r"bytes=([0-9]*)-([0-9]*)", value.strip(), re.IGNORECASE)
    if match is None:
        return None
    first, last = match.groups()
    if not first:
        suffix = _range_number(last, size)
        return (size - suffix, size - 1) if suffix else None
    start = _range_number(first, size)
    end = min(_range_number(last, size), size - 1) if last else size - 1
    return (start, end) if start <= end else None


def serve(root, binding, port, *, local_media_token=None, cloud=None):
    if local_media_token is not None and (
        len(local_media_token) < 32 or not re.fullmatch(r"[A-Za-z0-9._~+/-]+=*", local_media_token)
    ):
        raise LedgerError("invalid_local_media_token")
    media_token = local_media_token.encode("ascii") if local_media_token is not None else None
    runtime = Runtime(root, binding, cloud if cloud is not None else MockCloudAdapter(binding, FakeNetwork(False)))
    stop = Event()
    sync_stop = Event()
    media_slots = BoundedSemaphore(MAX_MEDIA_HANDLERS)
    snapshot_lock = Lock()
    snapshot = {"state": "recovering", "ready": False, "sync": "paused"}

    def publish_snapshot(value):
        nonlocal snapshot
        with snapshot_lock:
            snapshot = value

    def read_snapshot():
        with snapshot_lock:
            return snapshot

    def is_stopping():
        return shutting_down

    def publish_failure(exc):
        if isinstance(exc, FileNotFoundError):
            has_ledger = (Path(root) / "db/edge-runtime.sqlite3").exists()
            state = "not_ready" if has_ledger else "recovery_required"
            view = {"state": state, "ready": False, "sync": "paused"}
            if not has_ledger:
                view["reason"] = "ledger_missing"
        else:
            state = "identity_mismatch" if isinstance(exc, LedgerError) and str(exc) == "identity_mismatch" else "not_ready"
            view = {"state": state, "ready": False, "sync": "paused"}
            if isinstance(exc, LedgerError) and str(exc) == "upgrade_manifest_missing":
                view["reason"] = "upgrade_manifest_missing"
            elif getattr(runtime, "db", None) and runtime.db.invalid:
                view["reason"] = "active_ledger_invalid"
        publish_snapshot(view)

    def coordinator():
        try:
            with runtime:
                fault = Future()
                sync_thread = None

                def sync():
                    try:
                        run_cloud_sync(runtime, cloud, sync_stop)
                    except Exception as exc:
                        fault.set_exception(exc)

                try:
                    if cloud is not None and runtime.state == "ready":
                        sync_thread = Thread(target=sync, name="edge-runtime-cloud-sync")
                        sync_thread.start()
                    while not stop.is_set():
                        if fault.done():
                            fault.result()
                        view = runtime.diagnostics()
                        publish_snapshot(view)
                        if view["ready"]:
                            runtime.work_once()
                        stop.wait(0.2)
                except Exception as exc:
                    sync_stop.set()
                    if cloud is not None:
                        cloud.close()
                    try:
                        publish_failure(exc)
                        if runtime.db.invalid:
                            runtime._stop_detached_workers()
                    finally:
                        # Keep directory and ledger descriptors alive until HTTP handlers exit.
                        stop.wait()
                    # Unwind Runtime as a failure so the next startup verifies file digests.
                    raise
                finally:
                    sync_stop.set()
                    if cloud is not None:
                        cloud.close()
                    if sync_thread is not None and sync_thread.ident is not None:
                        sync_thread.join()
                if fault.done():
                    fault.result()
        except Exception as exc:
            publish_failure(exc)

    class Handler(BaseHTTPRequestHandler):
        timeout = 5 if media_token is not None else None

        def log_message(self, *_):
            pass

        def _json(self, status, data, *, media=False, content_range=None):
            body = json.dumps(data).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            if media:
                self.send_header("Cache-Control", "no-store")
                if status == 401:
                    self.send_header("WWW-Authenticate", "Bearer")
            if content_range is not None:
                self.send_header("Content-Range", content_range)
            self.end_headers()
            self.wfile.write(body)

        def _media_allowed(self):
            if media_token is None:
                self._json(404, {"error": "not_found"}, media=True)
                return False
            headers = self.headers.get_all("Authorization", [])
            scheme, _, offered = headers[0].partition(" ") if len(headers) == 1 else ("", "", "")
            if scheme.lower() != "bearer" or not compare_digest(offered.lstrip(" ").encode("latin-1"), media_token):
                self._json(401, {"error": "unauthorized"}, media=True)
                return False
            if not read_snapshot()["ready"]:
                self._json(503, {"error": "recordings_unavailable"}, media=True)
                return False
            return True

        def _media(self, handler, *args):
            if not self._media_allowed():
                return
            if not media_slots.acquire(blocking=False):
                self._json(503, {"error": "media_busy"}, media=True)
                return
            try:
                handler(*args)
            finally:
                media_slots.release()

        def _recordings(self, query):
            try:
                page = list_recordings(runtime, **_recording_params(query))
            except RecordingQueryError:
                self._json(400, {"error": "invalid_recording_query"}, media=True)
            except (LedgerError, OSError, sqlite3.Error, ValueError):
                self._json(503, {"error": "recordings_unavailable"}, media=True)
            else:
                for item in page["items"]:
                    resource = f"/v1/local/recordings/{item['file_id']}"
                    item["verification_url"] = f"{resource}/verification"
                    item["content_url"] = f"{resource}/content"
                self._json(200, page, media=True)

        def _verification(self, file_id, query):
            if query:
                self._json(400, {"error": "invalid_recording_query"}, media=True)
                return
            try:
                uuid_value(file_id)
            except ContractError:
                self._json(404, {"error": "not_found"}, media=True)
                return
            try:
                evidence = verify_recording(runtime, file_id)
            except FileIntegrityError as error:
                self._json(409, {"error": str(error)}, media=True)
            except RecordingProbeTimeout:
                self._json(503, {"error": "recording_probe_timeout"}, media=True)
            except (LedgerError, OSError, sqlite3.Error, ValueError):
                self._json(503, {"error": "recordings_unavailable"}, media=True)
            else:
                if evidence is None:
                    self._json(404, {"error": "not_found"}, media=True)
                else:
                    self._json(200, evidence, media=True)

        def _content(self, file_id, query):
            if query:
                self._json(400, {"error": "invalid_recording_query"}, media=True)
                return
            try:
                uuid_value(file_id)
            except ContractError:
                self._json(404, {"error": "not_found"}, media=True)
                return
            streaming = False
            try:
                with checked_recording(runtime, file_id) as recording:
                    if recording is None:
                        self._json(404, {"error": "not_found"}, media=True)
                        return
                    size = recording.size_bytes
                    ranges = self.headers.get_all("Range", [])
                    if self.headers.get("If-Range") is not None:
                        # No validator is advertised for this local representation.
                        ranges = []
                    elif len(ranges) == 1:
                        unit, separator, _ = ranges[0].partition("=")
                        if separator and unit.strip().lower() != "bytes":
                            ranges = []
                    if ranges:
                        interval = _byte_range(ranges[0], size) if len(ranges) == 1 else None
                        if interval is None:
                            self._json(416, {"error": "range_not_satisfiable"}, media=True,
                                       content_range=f"bytes */{size}")
                            return
                        first, last = interval
                    else:
                        first, last = 0, size - 1
                    recording.handle.seek(first)
                    remaining = last - first + 1
                    streaming = True
                    deadline = time.monotonic() + 10
                    self.send_response(206 if ranges else 200)
                    self.send_header("Content-Type", "video/mp4")
                    self.send_header("Accept-Ranges", "bytes")
                    self.send_header("Content-Length", str(remaining))
                    self.send_header("Cache-Control", "no-store")
                    if ranges:
                        self.send_header("Content-Range", f"bytes {first}-{last}/{size}")
                    self.end_headers()
                    self.connection.setblocking(False)
                    while remaining:
                        if shutting_down:
                            self.close_connection = True
                            return
                        chunk = recording.read(min(remaining, 64 * 1024))
                        send_stream_chunk(self.connection, chunk, min(deadline, time.monotonic() + self.timeout),
                                          is_stopping)
                        remaining -= len(chunk)
            except (ConnectionError, TimeoutError):
                self.close_connection = True
            except FileIntegrityError as error:
                if streaming:
                    self.close_connection = True
                else:
                    self._json(409, {"error": str(error)}, media=True)
            except (LedgerError, OSError, sqlite3.Error, ValueError):
                if streaming:
                    self.close_connection = True
                else:
                    self._json(503, {"error": "recordings_unavailable"}, media=True)

        def do_GET(self):
            path, _, query = self.path.partition("?")
            if path == "/v1/local/recordings":
                self._media(self._recordings, query)
                return
            match = re.fullmatch(r"/v1/local/recordings/([^/]+)/(verification|content)", path)
            if match is not None:
                handler = self._verification if match[2] == "verification" else self._content
                self._media(handler, match[1], query)
                return
            if self.path not in ("/healthz", "/readyz", "/diagnostics"):
                self.send_error(404)
                return
            view = read_snapshot()
            data = {"alive": True} if self.path == "/healthz" else view
            self._json(503 if self.path == "/readyz" and not view["ready"] else 200, data)

    shutting_down = False

    def shutdown(*_):
        nonlocal shutting_down
        shutting_down = True

    thread = Thread(target=coordinator, name="edge-runtime-coordinator")
    try:
        with BoundedHTTPServer(("127.0.0.1", port), Handler,
                               max_handlers=MAX_MEDIA_HANDLERS + OTHER_HTTP_HANDLERS) as server:
            # Report the assigned port to support subprocess tests without port races.
            print(json.dumps({"host": "127.0.0.1", "port": server.server_port}), flush=True)
            for sig in (signal.SIGINT, signal.SIGTERM):
                signal.signal(sig, shutdown)
            server.timeout = 0.2
            thread.start()
            try:
                while not shutting_down:
                    server.handle_request()
            finally:
                sync_stop.set()
                if cloud is not None:
                    cloud.close()
    finally:
        # The server has already closed active sockets and joined all request threads.
        stop.set()
        if thread.ident is not None:
            thread.join()


def configured_cloud(scope):
    generation = os.environ["EDGE_CLOUD_CREDENTIAL_GENERATION"]
    if not re.fullmatch(r"[0-9]{1,16}", generation):
        raise LedgerError("invalid_cloud_credential_generation")
    return LoopbackCloudAdapter(
        os.environ["EDGE_CLOUD_ORIGIN"], scope, int(generation),
        os.environ["EDGE_CLOUD_TOKEN"], os.environ["EDGE_CLOUD_CA_FILE"],
    )


def run_cloud_sync(runtime, cloud, stop):
    failures = 0
    while not stop.is_set():
        if cloud.binding() is None:
            # Persist detachment and invalidate the in-memory catch-up gate
            # before trying to reauthenticate after a transport interruption.
            runtime.sync_once()
            try:
                verified = cloud.verify_node(runtime.timing)
            except TimeoutError:
                failures += 1
                stop.wait(runtime.timing.delay(failures, runtime.rng))
                continue
            if not verified:
                sys.stderr.write("Edge Runtime: cloud_node_verification_failed\n")
                return
            failures = 0
        if not stop.is_set():
            runtime.sync_once()
        stop.wait(0.2)


def sync_local_cloud(root, scope):
    cloud = configured_cloud(scope)
    # Open the bound ledger first. A missing or mismatched volume must not make
    # requests on behalf of the supplied credential.
    with Runtime(root, scope, cloud) as runtime:
        if not cloud.verify_node(runtime.timing):
            raise LedgerError("cloud_node_verification_failed")
        runtime.sync_once()
        view = runtime.diagnostics()
        print(json.dumps({
            "command_applied": runtime.position()["applied"],
            "caught_up": runtime.caught_up_binding == cloud.binding(),
            "pending": view["pending"],
        }))


def upload_local_cloud(root, binding, *, watch):
    cloud = configured_cloud(binding)
    port = storage_port(os.environ["EDGE_STORAGE_ORIGIN"])
    timing, rng = IsolatedTiming(), random.Random()
    failures = 0
    while True:
        try:
            with Runtime(root, binding, cloud, recover_files=False) as runtime:
                if not runtime._binding_allowed((binding, cloud.generation)):
                    raise LedgerError("cloud_binding_paused")
                try:
                    verified = cloud.verify_node(runtime.timing)
                except TimeoutError:
                    raise UploadRetry("media_upload_cloud_unavailable") from None
                if not verified:
                    raise LedgerError("cloud_node_verification_failed")
                result = sync_one(runtime, cloud, port)
            print(json.dumps(result), flush=True)
            if not watch:
                return
            failures = 0
            delay = max(POLL_SECONDS, result.get("retry_after", 0))
        except UploadRetry as exc:
            if not watch:
                raise
            failures += 1
            print(json.dumps({"status": "retrying", "reason": str(exc)}), flush=True)
            delay = max(exc.delay, POLL_SECONDS + timing.delay(failures, rng))
        time.sleep(delay)


def main():
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("init")
    migrate = commands.add_parser("upgrade")
    migrate.add_argument("--retry-prepared", action="store_true")
    start = commands.add_parser("serve")
    start.add_argument("--port", type=int, default=8765)
    start.add_argument("--local-media", action="store_true", help="enable authenticated loopback media endpoints")
    start.add_argument("--local-cloud-sync", action="store_true", help="enable background sync over isolated loopback HTTPS")
    commands.add_parser("verify-files")
    commands.add_parser("sync-local-cloud", help="run one Cloud sync pass against an isolated loopback HTTPS service")
    upload = commands.add_parser("upload-local-cloud", help="advance one authorized upload against isolated local services")
    upload.add_argument("--watch", action="store_true", help="poll every 30 seconds, backing off on transient errors")
    import_command = commands.add_parser("import-mp4", help="import an already-composed MP4 into an isolated ledger")
    import_command.add_argument("--file", required=True)
    import_command.add_argument("--assignment-id", required=True)
    import_command.add_argument("--run-id", required=True)
    import_command.add_argument("--device-id", required=True)
    import_command.add_argument("--capture-id", required=True, help="stable capture UUID for this import and its retries")
    import_command.add_argument("--max-bytes", type=int, required=True, help="explicit local trial byte limit")
    record = commands.add_parser("record", help="record an isolated RTSP or SRT source from EDGE_RECORD_SOURCE")
    record.add_argument("--scratch-dir", required=True)
    record.add_argument("--seconds", type=int, help="stop after this many seconds of input video")
    record.add_argument("--single-attempt", action="store_true", help="exit after the first recording attempt")
    record.add_argument("--max-pending", type=int, default=DEFAULT_MAX_PENDING_SEGMENTS,
                        help="maximum number of recording or pending segments")
    record.add_argument("--max-scratch-bytes", type=int, default=DEFAULT_MAX_SCRATCH_BYTES,
                        help="stop capture when the session's temporary media reaches this many bytes")
    record.add_argument("--assignment-id", help="publish against this authorized Assignment")
    record.add_argument("--run-id", help="current run of the Assignment")
    record.add_argument("--device-id", help="device identity for the capture facts")
    replay = commands.add_parser("retry-segment", help="retry publication of a previously reserved recording segment")
    replay.add_argument("--assignment-id", required=True)
    replay.add_argument("--segment-id", required=True)
    replay.add_argument("--file", required=True, help="path to the sealed local MP4")
    args = parser.parse_args()
    try:
        if args.command == "record":
            if os.environ.get("EDGE_PROFILE") != "isolated":
                raise RecordingError("isolated_profile_required")
            source = os.environ.get("EDGE_RECORD_SOURCE", "")
            options = {"reconnect": not args.single_attempt, "max_pending": args.max_pending,
                       "max_scratch_bytes": args.max_scratch_bytes}

            def report(event):
                print(json.dumps(event), flush=True)

            ids = (args.assignment_id, args.run_id, args.device_id)
            if any(value is not None for value in ids):
                if None in ids:
                    raise RecordingError("recording_binding_required")
                root, binding = config()
                with Runtime(root, binding, MockCloudAdapter(binding, FakeNetwork(False))) as runtime:
                    record_assignment(runtime, source, args.scratch_dir, args.seconds, report,
                                      assignment_id=args.assignment_id, run_id=args.run_id, device_id=args.device_id,
                                      **options)
            else:
                record_segments(source, args.scratch_dir, args.seconds, report, **options)
            return 0
        root, binding = config()
        if args.command == "import-mp4":
            with Runtime(root, binding, MockCloudAdapter(binding, FakeNetwork(False))) as runtime:
                evidence = import_mp4(runtime, args.file, assignment_id=args.assignment_id, run_id=args.run_id,
                                      device_id=args.device_id, capture_id=args.capture_id, max_bytes=args.max_bytes)
                print(json.dumps(evidence))
        elif args.command == "retry-segment":
            with Runtime(root, binding, MockCloudAdapter(binding, FakeNetwork(False))) as runtime:
                print(json.dumps(replay_assignment_segment(runtime, args.assignment_id, args.segment_id, args.file)))
        elif args.command == "init":
            registry_path = os.environ.get("EDGE_ISOLATED_BINDING_REGISTRY")
            registry = IsolatedBindingRegistry(registry_path) if registry_path else None
            initialize(root, binding, stamp(SystemClock()), binding_registry=registry)
        elif args.command == "upgrade":
            upgrade(root, binding, retry_prepared=args.retry_prepared)
        elif args.command == "serve":
            token = os.environ.get("EDGE_LOCAL_MEDIA_TOKEN", "") if args.local_media else None
            cloud = configured_cloud(binding) if args.local_cloud_sync else None
            serve(root, binding, args.port, local_media_token=token, cloud=cloud)
        elif args.command == "sync-local-cloud":
            sync_local_cloud(root, binding)
        elif args.command == "upload-local-cloud":
            try:
                upload_local_cloud(root, binding, watch=args.watch)
            except KeyboardInterrupt:
                return 130
        else:
            with Runtime(root, binding, MockCloudAdapter(binding, FakeNetwork(False)),
                         recover_files=False) as runtime:
                print(json.dumps(runtime.files.scan(False, exhaustive=True, recover=False)))
        return 0
    except (LedgerError, RecordingError) as exc:
        print(f"Edge Runtime: {exc}", file=sys.stderr)
    except (KeyError, OSError, sqlite3.Error, ValueError) as exc:
        print(f"Edge Runtime: {type(exc).__name__}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
