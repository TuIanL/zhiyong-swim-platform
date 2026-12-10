import hashlib
import json
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

from watchdog_smoke import paused, recorder

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from support import admit, cli_env, initialize_runtime, rows, run, uid


def main(protocol, source, workspace, publisher_pid):
    root = initialize_runtime(Path(workspace) / f"{protocol}-identity-ledger")
    scratch = Path(workspace) / f"{protocol}-identity"
    scratch.mkdir(mode=0o700)
    with run(root) as runtime:
        admit(runtime)
        run_id = rows(runtime, "assignment")[0]["run_id"]

    env = {**cli_env(root), "EDGE_RECORD_SOURCE": source}
    command = [sys.executable, "-m", "edge_runtime.cli", "record", "--seconds", "28",
               "--scratch-dir", str(scratch), "--assignment-id", uid(1), "--run-id", run_id, "--device-id", uid(99)]

    def expect(process, kind):
        for line in process.stdout:
            event = json.loads(line)
            if event["event"] == kind:
                return event
        raise AssertionError(f"missing {kind}: {process.stderr.read()}")

    with recorder(command, env) as process:
        initial = expect(process, "recording_started")
        first = expect(process, "segment_sealed")
        with paused(publisher_pid):
            print(json.dumps({"event": "source_paused", "utc": datetime.now(UTC).isoformat(),
                              "protocol": protocol}), flush=True)
            waiting = expect(process, "recording_retry_wait")
            assert waiting["reason"] == "recording_stream_timeout", waiting
            print(json.dumps({**waiting, "utc": datetime.now(UTC).isoformat()}), flush=True)
        print(json.dumps({"event": "source_resumed", "utc": datetime.now(UTC).isoformat(),
                          "protocol": protocol}), flush=True)
        resumed = expect(process, "recording_started")
        next_segment = expect(process, "segment_sealed")
        assert resumed["attempt"] == next_segment["attempt"] == 2, (resumed, next_segment)
        assert first["name"] == next_segment["name"] and initial["directory"] != resumed["directory"]
        for key in ("segment_id", "capture_id", "file_id", "event_id"):
            assert first[key] != next_segment[key], key
        assert next_segment["sequence"] == first["sequence"] + 1
        output, errors = process.communicate(timeout=35)
        assert process.returncode == 0 and not errors, (output, errors)
    for attempt in (initial, resumed):
        assert not Path(f"/proc/{attempt['recorder_pid']}").exists()

    tables = ("file_record", "capture", "outbox", "assignment")
    with run(root) as runtime:
        before = {table: rows(runtime, table) for table in tables}
    original = Path(initial["directory"]) / first["name"]
    retry = subprocess.run([sys.executable, "-m", "edge_runtime.cli", "retry-segment", "--assignment-id", uid(1),
                            "--segment-id", first["segment_id"], "--file", str(original)], env=env,
                           check=True, capture_output=True, text=True, timeout=25)
    replayed = json.loads(retry.stdout)
    assert replayed["event"] == "segment_replayed"
    for key in ("segment_id", "capture_id", "file_id", "event_id", "sequence", "sha256", "bytes"):
        assert replayed[key] == first[key], key
    with run(root) as runtime:
        assert {table: rows(runtime, table) for table in tables} == before
        for event in (first, next_segment):
            with runtime.files.reference(event["file_id"]) as media:
                assert hashlib.file_digest(media, "sha256").hexdigest() == event["sha256"]
    (Path(workspace) / f"{protocol}-recovery-ledger.json").write_text(json.dumps(before, indent=2) + "\n")

    for event in (first, next_segment, replayed):
        print(json.dumps({**event, "protocol": protocol}), flush=True)
    print(json.dumps({"event": "segment_identity_verified", "protocol": protocol, "retry_reused": True,
                      "reconnect_used_new_identity": True, "ledger_unchanged_after_retry": True,
                      "first_sequence": first["sequence"], "resumed_sequence": next_segment["sequence"]}), flush=True)


if __name__ == "__main__":
    protocol, source, workspace, publisher_pid = sys.argv[1:]
    main(protocol, source, workspace, int(publisher_pid))
