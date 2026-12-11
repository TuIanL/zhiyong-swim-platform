import hashlib
import json
import subprocess
import sys
from pathlib import Path

from watchdog_smoke import recorder

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from support import admit, cli_env, command, initialize_runtime, pull, rows, run, uid


def main(protocol, source, workspace):
    root = initialize_runtime(Path(workspace) / f"{protocol}-ledger")
    scratch = Path(workspace) / f"{protocol}-publication"
    scratch.mkdir(mode=0o700)
    with run(root) as runtime:
        admit(runtime)
        run_id = rows(runtime, "assignment")[0]["run_id"]

    device_id = uid(99)
    env = {**cli_env(root), "EDGE_RECORD_SOURCE": source}
    invoke = [sys.executable, "-m", "edge_runtime.cli", "record", "--single-attempt", "--seconds", "14",
              "--scratch-dir", str(scratch), "--assignment-id", uid(1), "--run-id", run_id, "--device-id", device_id]
    with recorder(invoke, env) as process:
        first = json.loads(process.stdout.readline())
        assert first["event"] == "recording_started", first
        contender = subprocess.run(invoke, env=env, capture_output=True, text=True, timeout=8)
        assert contender.returncode == 1 and not contender.stdout, contender
        assert contender.stderr.strip() == "Edge Runtime: BlockingIOError", contender
        output, errors = process.communicate(timeout=55)
        assert process.returncode == 0 and not errors, (output, errors)
    assert not Path(f"/proc/{first['recorder_pid']}").exists()
    segments = [json.loads(line) for line in output.splitlines()]
    assert len(segments) == 2 and all(event["event"] == "segment_sealed" for event in segments), segments

    with run(root) as runtime:
        captures = {row["file_id"]: row for row in rows(runtime, "capture")}
        outbox = {row["event_id"]: row for row in rows(runtime, "outbox") if row["kind"] == "capture.recorded"}
        files = {row["file_id"]: row for row in rows(runtime, "file_record")}
        assert len(captures) == len(outbox) == len(files) == len(segments)
        for event in segments:
            file_id = event["file_id"]
            registered = files[file_id]
            fact = captures[file_id]
            message = outbox[event["event_id"]]
            assert registered["state"] == "available" and registered["expected_size"] == event["bytes"]
            assert registered["expected_hash"] == event["sha256"]
            assert fact["assignment_id"] == uid(1) and fact["capture_id"] == event["capture_id"]
            assert fact["event_id"] == event["event_id"] and message["sequence"] == event["sequence"]
            assert json.loads(message["envelope"])["payload"] == {"capture_id": event["capture_id"], "device_id": device_id}
            with runtime.files.reference(file_id) as reference:
                assert hashlib.file_digest(reference, "sha256").hexdigest() == event["sha256"]
            path = root / "files" / "objects" / f"{file_id}.media"
            subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-xerror", "-i", str(path), "-f", "null", "-"],
                           check=True, timeout=20)
            print(json.dumps({**event, "file_state": registered["state"]}), flush=True)
        evidence = {table: rows(runtime, table) for table in ("file_record", "capture", "outbox", "assignment")}
        (Path(workspace) / f"{protocol}-normal-ledger.json").write_text(json.dumps(evidence, indent=2) + "\n")
        assert pull(runtime, [command(2, cancel=True)], 2)

    revoked = subprocess.run(invoke, env=env, capture_output=True, text=True, timeout=10)
    assert revoked.returncode == 1 and not revoked.stdout, revoked
    assert revoked.stderr.strip() == "Edge Runtime: recording_assignment_ineligible", revoked
    with run(root) as runtime:
        assert {row["file_id"] for row in rows(runtime, "file_record")} == files.keys()
        assert {row["file_id"] for row in rows(runtime, "capture")} == captures.keys()
        assert {row["event_id"] for row in rows(runtime, "outbox") if row["kind"] == "capture.recorded"} == outbox.keys()
    print(json.dumps({"event": "publication_verified", "protocol": protocol, "files": len(files),
                      "same_directory_blocked": True, "revoked_recording_refused": True, "reaped": True}), flush=True)


if __name__ == "__main__":
    main(*sys.argv[1:])
