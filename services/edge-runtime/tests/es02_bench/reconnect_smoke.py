import hashlib
import json
import os
import signal
import sys
from pathlib import Path

from watchdog_smoke import paused, recorder


def main(protocol, source, scratch, publisher_pid):
    scratch = Path(scratch) / f"{protocol}-reconnect"
    scratch.mkdir(mode=0o700)
    command = [sys.executable, "-m", "edge_runtime.cli", "record", "--scratch-dir", str(scratch)]
    env = {**os.environ, "EDGE_PROFILE": "isolated", "EDGE_RECORD_SOURCE": source}
    events = []

    def expect(process, kind):
        for line in process.stdout:
            event = json.loads(line)
            events.append(event)
            print(json.dumps(event), flush=True)
            if event["event"] == kind:
                return event
        raise AssertionError(f"missing {kind}: {process.stderr.read()}")

    def retry(process, base):
        event = expect(process, "recording_retry_wait")
        assert event["base_seconds"] == base, event
        assert base / 2 <= event["delay_seconds"] <= base, event
        assert event["reason"] in {"recording_first_frame_timeout", "recording_stream_timeout",
                                   "recording_source_unavailable"}, event
        return event

    with recorder(command, env) as process:
        start = expect(process, "recording_started")
        first = expect(process, "segment_sealed")
        with paused(publisher_pid):
            first_wait = retry(process, 1)
            assert first_wait["reason"] == "recording_stream_timeout", first_wait
            retry(process, 2)

        resumed = expect(process, "recording_started")
        assert resumed["attempt"] == 3 and resumed["directory"] != start["directory"], resumed
        for _ in range(4):
            sealed = expect(process, "segment_sealed")
            assert sealed["attempt"] == resumed["attempt"], sealed
        with paused(publisher_pid):
            reset = expect(process, "recording_backoff_reset")
            assert reset["stable_seconds"] == 30
            retry(process, 1)
            process.send_signal(signal.SIGTERM)
            stopped = expect(process, "recording_stopped")
            assert stopped["reason"] == "recording_operator_stop" and stopped["attempt"] == 3, stopped
            output, errors = process.communicate(timeout=8)
            assert process.returncode == 0 and not output and not errors, (output, errors)

    with (Path(start["directory"]) / first["name"]).open("rb") as segment:
        assert hashlib.file_digest(segment, "sha256").hexdigest() == first["sha256"]
    starts = [event for event in events if event["event"] == "recording_started"]
    assert len(starts) == 3 and len({event["source_ref"] for event in events}) == 1, events
    assert not any(Path(f"/proc/{event['recorder_pid']}").exists() for event in starts)
    print(json.dumps({"event": "reconnect_verified", "protocol": protocol, "attempts": len(starts),
                      "retained_sha256": first["sha256"], "reaped": True}), flush=True)


if __name__ == "__main__":
    protocol, url, scratch, pid = sys.argv[1:]
    main(protocol, url, scratch, int(pid))
