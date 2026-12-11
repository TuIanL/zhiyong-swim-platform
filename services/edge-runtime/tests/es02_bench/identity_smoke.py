import json
import subprocess
import sys
import time
from contextlib import ExitStack
from datetime import UTC, datetime
from pathlib import Path

from edge_runtime.recording import SEGMENT_SECONDS, read_sealed_segment
from watchdog_smoke import paused, recorder

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from support import admit, cli_env, initialize_runtime, rows, run, uid


def main(protocol, source, workspace, publisher):
    restart_publisher = publisher == "--restart-publisher"
    scenario = "eof-recovery" if restart_publisher else "recovery"
    identity = "eof" if restart_publisher else "identity"
    root = initialize_runtime(workspace / f"{protocol}-{identity}-ledger")
    scratch = workspace / f"{protocol}-{identity}"
    scratch.mkdir(mode=0o700)
    with run(root) as runtime:
        admit(runtime)
        run_id = rows(runtime, "assignment")[0]["run_id"]

    env = {**cli_env(root), "EDGE_RECORD_SOURCE": source}
    command = [sys.executable, "-m", "edge_runtime.cli", "record", "--seconds", "28",
               "--scratch-dir", str(scratch), "--assignment-id", uid(1), "--run-id", run_id, "--device-id", uid(99)]
    observed = []

    def expect(process, kind):
        for line in process.stdout:
            event = json.loads(line)
            observed.append(event)
            if event["event"] == kind:
                return event
        raise AssertionError(f"missing {kind}: {process.stderr.read()}")

    def source_event(name, **details):
        observed.append({"event": name, "utc": datetime.now(UTC).isoformat(), **details})

    with ExitStack() as stack:
        if restart_publisher:
            publish = ["bash", str(Path(__file__).with_name("bench.sh")), "publish", str(workspace / "source.mp4")]
            original_source = stack.enter_context(recorder(publish, env))
            time.sleep(2)
            assert original_source.poll() is None
        process = stack.enter_context(recorder(command, env))
        initial = expect(process, "recording_started")
        first = expect(process, "segment_sealed")

        if restart_publisher:
            original_source.terminate()
            source_event("source_exited", exit_code=original_source.wait(timeout=8))
            waiting = expect(process, "recording_retry_wait")
            assert waiting["reason"] == "recording_source_eof", waiting
            stack.enter_context(recorder(publish, env))
        else:
            with paused(int(publisher)):
                source_event("source_paused")
                waiting = expect(process, "recording_retry_wait")
                assert waiting["reason"] == "recording_stream_timeout", waiting
        waiting["utc"] = datetime.now(UTC).isoformat()
        source_event("source_resumed")

        # Continue reading through the same buffered stream to retain final closed segments.
        observed.extend(json.loads(line) for line in process.stdout)
        errors = process.stderr.read()
        assert process.wait(timeout=8) == 0 and not errors, (observed, errors)

        attempts = {event["attempt"]: event for event in observed if event["event"] == "recording_started"}
        sealed = [event for event in observed if event["event"] == "segment_sealed"]
        successors = [event for event in sealed if event["attempt"] > initial["attempt"]]
        assert len(successors) >= 2 and 0 < successors[-1]["duration_seconds"] < SEGMENT_SECONDS, successors
        next_segment = successors[0]
        resumed = attempts[next_segment["attempt"]]
        if not restart_publisher:
            assert resumed["attempt"] == 2, resumed
        assert first["name"] == next_segment["name"] and initial["directory"] != resumed["directory"]
        for key in ("segment_id", "capture_id", "file_id", "event_id"):
            assert first[key] != next_segment[key], key
    for attempt in attempts.values():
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
        assert runtime.recording_allowed(uid(1), run_id)
        files = {entry["file_id"]: entry for entry in before["file_record"]}
        captures = {entry["capture_id"]: entry for entry in before["capture"]}
        outbox = {entry["event_id"]: entry for entry in before["outbox"] if entry["kind"] == "capture.recorded"}
        for key, ledger in (("file_id", files), ("capture_id", captures), ("event_id", outbox)):
            assert len(sealed) == len(ledger) and {event[key] for event in sealed} == ledger.keys()
        assert [event["sequence"] for event in sealed] == list(range(first["sequence"], first["sequence"] + len(sealed)))
        for event in sealed:
            file_id = event["file_id"]
            stored, capture, fact = files[file_id], captures[event["capture_id"]], outbox[event["event_id"]]
            assert stored["state"] == "available" and stored["capture_id"] == capture["capture_id"]
            assert json.loads(stored["payload"])["recording_segment_id"] == event["segment_id"]
            assert capture["file_id"] == file_id and capture["event_id"] == fact["event_id"]
            assert fact["sequence"] == event["sequence"]
            assert (stored["expected_size"], stored["expected_hash"]) == (event["bytes"], event["sha256"])
            media, _ = read_sealed_segment(root / "files" / "objects" / f"{file_id}.media")
            for key in ("duration_seconds", "frame_rate", "bytes", "sha256"):
                assert media[key] == event[key], (key, media, event)
            assert event["frame_rate"] == "25", event
    (workspace / f"{protocol}-{scenario}-ledger.json").write_text(json.dumps(before, indent=2) + "\n")

    for event in (*observed, replayed):
        print(json.dumps({**event, "protocol": protocol}), flush=True)
    print(json.dumps({"event": "segment_identity_verified", "protocol": protocol, "retry_reused": True,
                      "reconnect_used_new_identity": True, "ledger_unchanged_after_retry": True,
                      "first_sequence": first["sequence"], "resumed_sequence": next_segment["sequence"],
                      "sealed_ledger_matches": len(sealed)}), flush=True)


if __name__ == "__main__":
    protocol, source, workspace, publisher = sys.argv[1:]
    main(protocol, source, Path(workspace), publisher)
