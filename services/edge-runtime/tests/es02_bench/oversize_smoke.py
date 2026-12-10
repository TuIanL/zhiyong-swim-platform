import hashlib
import json
import sys
from pathlib import Path

from edge_runtime.recording import MAX_SEGMENT_BYTES
from watchdog_smoke import recorder

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from support import cli_env, rows, run, uid


def main(protocol, source, workspace):
    workspace = Path(workspace)
    root = workspace / f"{protocol}-identity-ledger"
    scratch = workspace / f"{protocol}-oversize"
    scratch.mkdir(mode=0o700)
    tables = ("file_record", "capture", "outbox", "assignment")
    with run(root) as runtime:
        run_id = rows(runtime, "assignment")[0]["run_id"]
        before = {table: rows(runtime, table) for table in tables}
    assert before["file_record"] and all(row["state"] == "available" for row in before["file_record"])

    env = {**cli_env(root), "EDGE_RECORD_SOURCE": source}
    command = [sys.executable, "-m", "edge_runtime.cli", "record", "--seconds", "12",
               "--scratch-dir", str(scratch), "--assignment-id", uid(1), "--run-id", run_id, "--device-id", uid(99)]
    with recorder(command, env) as process:
        output, errors = process.communicate(timeout=40)
        assert process.returncode == 1 and errors.strip() == "Edge Runtime: segment_too_large", (output, errors)
    started, = [json.loads(line) for line in output.splitlines()]
    assert started["event"] == "recording_started"
    assert not Path(f"/proc/{started['recorder_pid']}").exists()
    unsealed, = Path(started["directory"]).glob("*.mp4")
    size = unsealed.stat().st_size
    assert size == MAX_SEGMENT_BYTES, size

    with run(root) as runtime:
        after = {table: rows(runtime, table) for table in tables}
        assert after == before
        for row in after["file_record"]:
            with runtime.files.reference(row["file_id"]) as reference:
                assert hashlib.file_digest(reference, "sha256").hexdigest() == row["expected_hash"]
    (workspace / f"{protocol}-oversize-ledger.json").write_text(json.dumps(after, indent=2) + "\n")
    (workspace / f"{protocol}-oversize.stderr").write_text(errors)
    print(json.dumps(started), flush=True)
    print(json.dumps({"event": "oversize_verified", "protocol": protocol, "reason": "segment_too_large",
                      "unsealed_path": str(unsealed), "bytes": size, "ledger_unchanged": True,
                      "retained_available": len(before["file_record"]), "reaped": True}), flush=True)


if __name__ == "__main__":
    main(*sys.argv[1:])
