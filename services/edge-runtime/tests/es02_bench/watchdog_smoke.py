import hashlib
import json
import os
import signal
import subprocess
import sys
import time
from contextlib import contextmanager, suppress
from pathlib import Path


@contextmanager
def paused(pid):
    os.kill(pid, signal.SIGSTOP)
    try:
        yield
    finally:
        with suppress(ProcessLookupError):
            os.kill(pid, signal.SIGCONT)


@contextmanager
def recorder(command, env):
    with subprocess.Popen(command, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as process:
        try:
            yield process
        finally:
            if process.poll() is None:
                process.terminate()
                process.communicate(timeout=10)


def finish(process, reason, started):
    output, diagnostic = process.communicate(timeout=16)
    assert process.returncode == 1 and diagnostic.strip() == f"Edge Runtime: {reason}", (output, diagnostic)
    assert not Path(f"/proc/{started['recorder_pid']}").exists(), started
    return output


def wait_for_pending_term(pid):
    status = Path(f"/proc/{pid}/status")
    mask = 1 << (signal.SIGTERM - 1)
    deadline = time.monotonic() + 9
    while time.monotonic() < deadline:
        fields = dict(line.split(":", 1) for line in status.read_text().splitlines() if ":" in line)
        if (int(fields["SigPnd"], 16) | int(fields["ShdPnd"], 16)) & mask:
            return time.monotonic()
        time.sleep(0.04)
    raise AssertionError("no SIGTERM during watchdog grace period")


def main(protocol, source, scratch, publisher_pid):
    scratch = Path(scratch)
    first_root = scratch / f"{protocol}-first"
    second_root = scratch / f"{protocol}-second"
    first_root.mkdir(mode=0o700)
    second_root.mkdir(mode=0o700)
    command = [sys.executable, "-m", "edge_runtime.cli", "record", "--single-attempt", "--seconds", "35", "--scratch-dir"]
    env = {**os.environ, "EDGE_PROFILE": "isolated", "EDGE_RECORD_SOURCE": source}
    with paused(publisher_pid), recorder([*command, str(first_root)], env) as process:
        started = json.loads(process.stdout.readline())
        then = time.monotonic()
        duplicate = subprocess.run([*command, str(second_root)], env=env, capture_output=True, text=True, timeout=6)
        assert duplicate.returncode == 1 and not duplicate.stdout, duplicate
        assert duplicate.stderr.strip() == "Edge Runtime: recording_source_in_use", duplicate
        assert not any(second_root.iterdir()), second_root
        assert not finish(process, "recording_first_frame_timeout", started)
        elapsed = time.monotonic() - then
        assert 9.5 <= elapsed <= 15, elapsed
    print(json.dumps({"protocol": protocol, "reason": "recording_first_frame_timeout",
                      "elapsed_seconds": round(elapsed, 3), "duplicate_blocked": True, "reaped": True}), flush=True)

    # Wait for the publisher to resume before opening a fresh subscription.
    time.sleep(2)
    with recorder([*command, str(second_root)], env) as process:
        started = json.loads(process.stdout.readline())
        first = json.loads(process.stdout.readline())
        assert first["event"] == "segment_sealed" and first["duration_seconds"] >= 8, first
        retained = Path(started["directory"]) / first["name"]
        then = time.monotonic()
        with paused(publisher_pid):
            if protocol == "srt":
                # A stopped recorder cannot act on SIGTERM, so its pending signal exposes the grace period.
                with paused(started["recorder_pid"]):
                    term_at = wait_for_pending_term(started["recorder_pid"])
                    output = finish(process, "recording_stream_timeout", started)
                    grace = time.monotonic() - term_at
                assert 1.8 <= grace <= 3, grace
            else:
                output = finish(process, "recording_stream_timeout", started)
                grace = None
        elapsed = time.monotonic() - then
        assert 3.5 <= elapsed <= 11, elapsed
        assert not output, output
        with retained.open("rb") as media:
            assert hashlib.file_digest(media, "sha256").hexdigest() == first["sha256"]
        print(json.dumps({"protocol": protocol, "reason": "recording_stream_timeout",
                          "elapsed_seconds": round(elapsed, 3), "retained_sha256": first["sha256"],
                          "forced_exit_grace_seconds": None if grace is None else round(grace, 3),
                          "reaped": True}), flush=True)


if __name__ == "__main__":
    protocol, source, scratch, publisher_pid = sys.argv[1:]
    main(protocol, source, scratch, int(publisher_pid))
