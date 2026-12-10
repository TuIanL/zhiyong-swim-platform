import argparse
import json
import os
import signal
import sqlite3
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Event, Thread
from pathlib import Path

from .adapters import FakeNetwork, MockCloudAdapter, SystemClock, stamp
from .binding import IsolatedBindingRegistry
from .db import LedgerError, initialize, upgrade
from .protocol import uuid_value
from .recording import (DEFAULT_MAX_PENDING_SEGMENTS, DEFAULT_MAX_SCRATCH_BYTES, RecordingError, record_assignment,
                        record_segments, replay_assignment_segment)
from .runtime import Runtime


def config():
    if os.environ.get("EDGE_PROFILE") != "isolated":
        raise ValueError("isolated_profile_required")
    root = os.environ["EDGE_DATA_DIR"]
    binding = tuple(uuid_value(os.environ["EDGE_" + name]) for name in ("TENANT_ID", "SITE_ID", "NODE_ID"))
    return root, binding


def serve(root, binding, port):
    network = FakeNetwork(online=False)
    runtime = Runtime(root, binding, MockCloudAdapter(binding, network))
    stop = Event()
    snapshot = {"state": "recovering", "ready": False, "sync": "paused"}

    def coordinator():
        nonlocal snapshot
        try:
            with runtime:
                while not stop.is_set():
                    snapshot = runtime.diagnostics()
                    if snapshot["ready"]:
                        runtime.work_once()
                    stop.wait(0.2)
        except FileNotFoundError:
            has_ledger = (Path(root) / "db/edge-runtime.sqlite3").exists()
            state = "not_ready" if has_ledger else "recovery_required"
            snapshot = {"state": state, "ready": False, "sync": "paused"}
            if not has_ledger:
                snapshot["reason"] = "ledger_missing"
        except (OSError, sqlite3.Error, ValueError, LedgerError) as exc:
            state = "identity_mismatch" if isinstance(exc, LedgerError) and str(exc) == "identity_mismatch" else "not_ready"
            snapshot = {"state": state, "ready": False, "sync": "paused"}
            if isinstance(exc, LedgerError) and str(exc) == "upgrade_manifest_missing":
                snapshot["reason"] = "upgrade_manifest_missing"
            elif getattr(runtime, "db", None) and runtime.db.invalid:
                snapshot["reason"] = "active_ledger_invalid"

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_GET(self):
            if self.path not in ("/healthz", "/readyz", "/diagnostics"):
                self.send_error(404)
                return
            view = snapshot
            data = {"alive": True} if self.path == "/healthz" else view
            body = json.dumps(data).encode("utf-8")
            self.send_response(503 if self.path == "/readyz" and not view["ready"] else 200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    def shutdown(*_):
        stop.set()

    with HTTPServer(("127.0.0.1", port), Handler) as server:
        # Report the assigned port to support subprocess tests without port races.
        print(json.dumps({"host": "127.0.0.1", "port": server.server_port}), flush=True)
        for sig in (signal.SIGINT, signal.SIGTERM):
            signal.signal(sig, shutdown)
        server.timeout = 0.2
        thread = Thread(target=coordinator)
        thread.start()
        try:
            while not stop.is_set():
                server.handle_request()
        finally:
            stop.set()
            thread.join()


def main():
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("init")
    migrate = commands.add_parser("upgrade")
    migrate.add_argument("--retry-prepared", action="store_true")
    start = commands.add_parser("serve")
    start.add_argument("--port", type=int, default=8765)
    commands.add_parser("verify-files")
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
        if args.command == "retry-segment":
            with Runtime(root, binding, MockCloudAdapter(binding, FakeNetwork(False))) as runtime:
                print(json.dumps(replay_assignment_segment(runtime, args.assignment_id, args.segment_id, args.file)))
        elif args.command == "init":
            registry_path = os.environ.get("EDGE_ISOLATED_BINDING_REGISTRY")
            registry = IsolatedBindingRegistry(registry_path) if registry_path else None
            initialize(root, binding, stamp(SystemClock()), binding_registry=registry)
        elif args.command == "upgrade":
            upgrade(root, binding, retry_prepared=args.retry_prepared)
        elif args.command == "serve":
            serve(root, binding, args.port)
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
