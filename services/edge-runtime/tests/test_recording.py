import hashlib
import json
import os
import shutil
import signal
import struct
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import Mock

import pytest

from edge_runtime import recording
from edge_runtime.db import LedgerError
from edge_runtime.recording import (MAX_SEGMENT_BYTES, RecordingError, read_sealed_segment, record_assignment,
                                    record_segments, replay_assignment_segment)
from support import admit, command, pull, rows, run, uid


@pytest.fixture
def sealed_mp4(tmp_path):
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        pytest.skip("FFmpeg and ffprobe are required for MP4 validation")
    path = tmp_path / "segment-000000.mp4"
    subprocess.run(
        ["ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=160x120:rate=4",
         "-t", "1", "-c:v", "mpeg4", str(path)],
        check=True, timeout=30,
    )
    path.chmod(0o600)
    return path


def pad_to_size_limit(path):
    # A valid MP4 can carry a free box without altering the video track.
    padding = MAX_SEGMENT_BYTES - path.stat().st_size
    with path.open("r+b") as file:
        file.seek(0, 2)
        file.write(struct.pack(">I4s", padding, b"free"))
        file.truncate(MAX_SEGMENT_BYTES)


def test_segment_size_limit_is_inclusive(sealed_mp4):
    pad_to_size_limit(sealed_mp4)
    result, content = read_sealed_segment(sealed_mp4)
    with sealed_mp4.open("rb") as file:
        assert result["sha256"] == hashlib.file_digest(file, "sha256").hexdigest()
    assert hashlib.sha256(content).hexdigest() == result["sha256"]
    assert type(content) is bytes and len(content) == MAX_SEGMENT_BYTES
    assert result["bytes"] == MAX_SEGMENT_BYTES
    assert result["frame_rate"] == "4"
    assert result["duration_seconds"] == 1

    with sealed_mp4.open("ab") as file:
        file.write(b"\0")
    with pytest.raises(RecordingError, match="^segment_too_large$"):
        read_sealed_segment(sealed_mp4)


@pytest.mark.parametrize("at_limit, reason", [(False, "segment_changed"), (True, "segment_too_large")])
def test_segment_growing_during_read_is_rejected(sealed_mp4, monkeypatch, at_limit, reason):
    if at_limit:
        pad_to_size_limit(sealed_mp4)
    original_size = sealed_mp4.stat().st_size
    actual_fdopen = os.fdopen
    sizes = []

    @contextmanager
    def growing_fdopen(*args, **kwargs):
        with actual_fdopen(*args, **kwargs) as media:
            def read(size):
                chunk = media.read(size)
                sizes.append(size)
                if len(sizes) == 1:
                    with sealed_mp4.open("ab") as writer:
                        writer.write(b"\0")
                return chunk

            yield Mock(read=read)

    monkeypatch.setattr(recording.os, "fdopen", growing_fdopen)
    with pytest.raises(RecordingError, match=f"^{reason}$"):
        read_sealed_segment(sealed_mp4)
    assert sizes == [original_size, 1]


def test_unsealed_segment_is_rejected(sealed_mp4):
    data = sealed_mp4.read_bytes()
    trailer = data.rindex(b"moov") - 4
    sealed_mp4.write_bytes(data[:trailer])
    with pytest.raises(RecordingError, match="^segment_invalid_mp4$"):
        read_sealed_segment(sealed_mp4)


def test_mp4_with_valid_metadata_and_corrupt_frames_is_rejected(sealed_mp4):
    data = bytearray(sealed_mp4.read_bytes())
    box = data.index(b"mdat") - 4
    end = box + int.from_bytes(data[box:box + 4], "big")
    data[box + 8:end] = bytes(end - box - 8)
    sealed_mp4.write_bytes(data)
    subprocess.run(["ffprobe", "-v", "quiet", "-show_entries", "format=duration", str(sealed_mp4)],
                   stdout=subprocess.DEVNULL, check=True, timeout=30)
    with pytest.raises(RecordingError, match="^segment_invalid_mp4$"):
        read_sealed_segment(sealed_mp4)


@pytest.mark.parametrize("oversized, reason", [(False, "segment_unsealed"), (True, "segment_too_large")])
def test_rejected_output_preserves_previous_handoff(sealed_mp4, tmp_path, monkeypatch, oversized, reason):
    muxer = """
from pathlib import Path
import shutil
import sys

original, size_limit = sys.argv[1:]
first = Path('segment-000000.mp4')
second = Path('segment-000001.mp4')
shutil.copyfile(original, first)
print(first.name, flush=True)
if size_limit:
    with second.open('wb') as media:
        media.truncate(int(size_limit) + 1)
    print(second.name, flush=True)
else:
    second.write_bytes(Path(original).read_bytes())
"""
    popen = subprocess.Popen

    def use_test_muxer(command, *args, **kwargs):
        if command[0] == "prlimit":
            command = [sys.executable, "-c", muxer, str(sealed_mp4), str(MAX_SEGMENT_BYTES) if oversized else ""]
        return popen(command, *args, **kwargs)

    monkeypatch.setattr(recording.subprocess, "Popen", use_test_muxer)
    events, accepted = [], []

    def accept(evidence, content):
        assert type(content) is bytes
        accepted.append((evidence["name"], hashlib.sha256(content).hexdigest()))

    with pytest.raises(RecordingError, match=f"^{reason}$"):
        record_segments("rtsp://127.0.0.1/test", tmp_path, None, events.append, accept=accept)
    started, completed = events
    retained = Path(started["directory"]) / completed["name"]
    assert completed["event"] == "segment_sealed"
    assert retained.read_bytes() == sealed_mp4.read_bytes()
    assert accepted == [(retained.name, completed["sha256"])]


def test_segment_cannot_point_outside_recording_directory(tmp_path):
    source = tmp_path / "outside.mp4"
    source.touch(mode=0o600)
    run = tmp_path / "private"
    run.mkdir(mode=0o700)
    segment = run / "segment-000000.mp4"
    segment.symlink_to(source)
    with pytest.raises(RecordingError, match="^unsafe_segment$"):
        read_sealed_segment(segment)


def test_first_frame_deadline_and_exit_grace():
    clock = Mock(return_value=0)
    recorder = Mock()
    watchdog = recording._Watchdog(clock)
    for second in (1, 5, 9.99):
        clock.return_value = second
        watchdog.progress(b"frame=0")
        watchdog.progress(b"out_time_us=N/A")
        watchdog.progress(b"progress=continue")
        watchdog.check(recorder, False, None)
    recorder.terminate.assert_not_called()
    clock.return_value = 10
    watchdog.check(recorder, False, None)
    recorder.terminate.assert_called_once_with()
    assert watchdog.reason == "recording_first_frame_timeout"
    clock.return_value = 11.99
    watchdog.check(recorder, False, None)
    recorder.kill.assert_not_called()
    for second in (12, 13):
        clock.return_value = second
        watchdog.check(recorder, False, None)
    recorder.kill.assert_called_once_with()


def test_only_advancing_video_progress_extends_stream_deadline():
    clock = Mock(return_value=0)
    recorder = Mock()
    watchdog = recording._Watchdog(clock)

    def sample(second, frame, video_time):
        clock.return_value = second
        watchdog.progress(f"frame={frame}".encode())
        watchdog.progress(f"out_time_us={video_time}".encode())
        watchdog.progress(b"progress=continue")
        watchdog.check(recorder, False, None)

    sample(3, 1, 0)
    sample(7, 1, 200000)
    sample(11, 2, 200000)
    sample(12, 2, 200000)
    sample(15.99, 1, 100000)
    recorder.terminate.assert_not_called()
    sample(16, 2, 200000)
    assert watchdog.reason == "recording_stream_timeout"
    recorder.terminate.assert_called_once_with()


def test_operator_stop_uses_grace_without_timeout_diagnostic():
    clock = Mock(return_value=0)
    recorder = Mock()
    watchdog = recording._Watchdog(clock)
    clock.return_value = 9
    watchdog.check(recorder, True, None)
    clock.return_value = 11
    watchdog.check(recorder, True, None)
    recorder.terminate.assert_called_once_with()
    recorder.kill.assert_called_once_with()
    assert watchdog.reason is None


def test_abnormal_exit_is_reaped_and_same_source_can_start_again(tmp_path, monkeypatch):
    popen = subprocess.Popen

    def start_abnormal(command, *args, **kwargs):
        if command[0] == "prlimit":
            command = [sys.executable, "-c", "raise SystemExit(42)"]
        return popen(command, *args, **kwargs)

    monkeypatch.setattr(recording.subprocess, "Popen", start_abnormal)
    for _ in range(2):
        events = []
        with pytest.raises(RecordingError, match="^recording_process_failed$"):
            record_segments("rtsp://127.0.0.1/test", tmp_path, None, events.append)
        started, = events
        assert not Path(f"/proc/{started['recorder_pid']}").exists()


class MonotonicClock:
    def __init__(self):
        self.now = 0

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


@pytest.mark.parametrize("endpoint", [0, 1])
def test_retry_jitter_cap_and_reset_after_stable_video(tmp_path, monkeypatch, endpoint):
    clock = MonotonicClock()
    rng = Mock()
    rng.uniform.side_effect = lambda lower, upper: [lower, upper][endpoint]
    started = []

    def failing_attempt(args, directory, claim, watchdog, cancelled, report, accept, pending, remaining):
        started.append((clock(), directory))
        if len(started) in (8, 9):
            for second in range(30):
                watchdog.progress(f"frame={second + 1}".encode())
                watchdog.progress(b"progress=continue")
                clock.sleep(1)
            assert not watchdog.stable
            if len(started) == 9:
                watchdog.progress(b"frame=31")
                watchdog.progress(b"progress=continue")
                assert watchdog.stable
        if len(started) < 10:
            raise RecordingError("recording_stream_timeout")

    monkeypatch.setattr(recording, "_record_attempt", failing_attempt)
    events = []
    record_segments("rtsp://user:secret@127.0.0.1/a?token=secret", tmp_path, None, events.append,
                    reconnect=True, clock=clock, sleep=clock.sleep, rng=rng)
    retries = [event for event in events if event["event"] == "recording_retry_wait"]
    bases = [1, 2, 4, 8, 16, 30, 30, 30, 1]
    assert [event["base_seconds"] for event in retries] == bases
    assert [event["delay_seconds"] for event in retries] == [base * (1 + endpoint) / 2 for base in bases]
    for (first, _), (next_start, _), event in zip(started, started[1:], retries):
        assert next_start - first >= event["delay_seconds"] - 1e-8
    assert len({directory for _, directory in started}) == 10
    assert [event["attempt"] for event in events if event["event"] == "recording_backoff_reset"] == [9]
    assert len({event["source_ref"] for event in events}) == 1
    assert "secret" not in str(events)


@pytest.mark.parametrize("cancel_assignment", [False, True])
def test_wait_is_cancelled_by_operator_or_runtime_assignment(root, tmp_path, monkeypatch, cancel_assignment):
    clock = MonotonicClock()
    rng = Mock()
    rng.uniform.side_effect = lambda lower, upper: upper
    failure = Mock(side_effect=RecordingError("recording_source_unavailable"))
    monkeypatch.setattr(recording, "_record_attempt", failure)
    events = []

    with run(root) as runtime:
        admit(runtime)
        run_id = rows(runtime, "assignment")[0]["run_id"]

        def eligible():
            return runtime.recording_allowed(uid(1), run_id)

        def cancel_in_wait(delay):
            clock.sleep(delay)
            if cancel_assignment:
                assert pull(runtime, [command(2, cancel=True)], 2)
                assert not eligible()
            else:
                os.kill(os.getpid(), signal.SIGTERM)

        record_segments("srt://127.0.0.1:18890?streamid=read:fixture", tmp_path, None, events.append,
                        reconnect=True, eligible=eligible, rng=rng, clock=clock, sleep=cancel_in_wait)
    failure.assert_called_once()
    assert clock() == pytest.approx(0.1)
    waiting, stopped = events
    assert waiting["event"] == "recording_retry_wait"
    assert stopped["event"] == "recording_stopped"
    assert stopped["reason"] == ("recording_assignment_ineligible" if cancel_assignment else "recording_operator_stop")


@pytest.mark.parametrize("message, reason", [
    (b"[rtsp @ address] [error] method DESCRIBE failed: 404 Not Found", "recording_source_unavailable"),
    (b"[srt @ address] [error] Connection failed: Input/output error", "recording_source_unavailable"),
    (b"[error] method DESCRIBE failed: 401 Unauthorized", "recording_source_rejected"),
    (b"[fatal] No space left on device", "recording_storage_failed"),
    (b"[in#0/rtsp @ address] [verbose] input title: [error] 404 Not Found", None),
])
def test_ffmpeg_failures_are_classified_without_raw_details(message, reason):
    watchdog = recording._Watchdog(MonotonicClock())
    watchdog.progress(message)
    assert watchdog.input_failure == reason


@pytest.mark.parametrize("duration", [None, 8])
def test_clean_demux_eof_reconnects_with_remaining_media_budget(tmp_path, monkeypatch, duration):
    clock = MonotonicClock()
    popen = subprocess.Popen
    limits = []
    events = []

    def start(command, **options):
        stderr = "out_time_us=4000000\nprogress=end\n"
        if not limits:
            stderr += "[in#0/rtsp @ address] [verbose] EOF while reading input\n"
        limits.append(command[command.index("-t") + 1] if "-t" in command else None)
        return popen([sys.executable, "-c", f"import sys; sys.stderr.write({stderr!r})"], **options)

    monkeypatch.setattr(recording.subprocess, "Popen", start)
    record_segments("rtsp://127.0.0.1/fixture", tmp_path, duration, events.append,
                    reconnect=True, clock=clock, sleep=clock.sleep)

    first, retry, second = events
    assert first["event"] == second["event"] == "recording_started"
    assert retry["event"] == "recording_retry_wait" and retry["reason"] == "recording_source_eof"
    assert (first["attempt"], second["attempt"]) == (1, 2)
    assert first["directory"] != second["directory"]
    assert not any(Path(f"/proc/{item['recorder_pid']}").exists() for item in (first, second))
    assert limits == ([None, None] if duration is None else ["8000000us", "4000000us"])


def test_reconnect_respects_shared_scratch_and_media_limits(tmp_path, monkeypatch):
    clock = MonotonicClock()
    attempts = []

    def attempt(args, directory, claim, watchdog, cancelled, report, accept, pending, remaining):
        attempts.append((args[args.index("-t") + 1], remaining))
        (directory / "segment-000000.mp4").write_bytes(b"retained")
        watchdog.high_water[b"out_time_us"] = 3_000_000
        raise RecordingError("recording_stream_timeout")

    monkeypatch.setattr(recording, "_record_attempt", attempt)
    with pytest.raises(RecordingError, match="^recording_scratch_limit$"):
        record_segments("rtsp://127.0.0.1/a", tmp_path, 20, lambda event: None,
                        reconnect=True, max_scratch_bytes=16, clock=clock, sleep=clock.sleep)
    assert attempts == [("20000000us", 16), ("17000000us", 8)]
    assert len(list(tmp_path.glob("recording-*/segment-*.mp4"))) == 2


def test_verified_segment_is_available_with_matching_capture_and_outbox(root, sealed_mp4, monkeypatch):
    def handoff(source, scratch, duration, report, *, eligible, accept, **options):
        assert eligible()
        metadata, content = read_sealed_segment(sealed_mp4)
        metadata["segment_id"] = uid(71)
        report({**metadata, **accept(metadata, content)})

    monkeypatch.setattr(recording, "record_segments", handoff)
    with run(root) as rt:
        admit(rt)
        run_id = rows(rt, "assignment")[0]["run_id"]
        events = []
        record_assignment(rt, "rtsp://127.0.0.1/fixture", sealed_mp4.parent, 1, events.append,
                          assignment_id=uid(1), run_id=run_id, device_id=uid(99))
        event, = events
        file, = rows(rt, "file_record")
        capture, = rows(rt, "capture")
        outbox = [row for row in rows(rt, "outbox") if row["kind"] == "capture.recorded"]
        assert file["state"] == "available" and file["expected_hash"] == event["sha256"]
        assert file["file_id"] == capture["file_id"] == event["file_id"]
        assert capture["capture_id"] == event["capture_id"]
        assert json.loads(file["payload"])["recording_segment_id"] == event["segment_id"]
        assert len(outbox) == 1 and outbox[0]["event_id"] == capture["event_id"] == event["event_id"]
        assert outbox[0]["sequence"] == event["sequence"]
        assert json.loads(outbox[0]["envelope"])["payload"] == {"capture_id": event["capture_id"], "device_id": uid(99)}
        with rt.files.reference(file["file_id"]) as published:
            assert published.read() == sealed_mp4.read_bytes()


def test_recording_rejects_another_run_before_start(root, tmp_path, monkeypatch):
    start = Mock()
    monkeypatch.setattr(recording, "record_segments", start)
    with run(root) as rt:
        admit(rt)
        with pytest.raises(RecordingError, match="^recording_assignment_ineligible$"):
            record_assignment(rt, "rtsp://127.0.0.1/fixture", tmp_path, 1, lambda _: None,
                              assignment_id=uid(1), run_id=uid(42), device_id=uid(99))
        assert not rows(rt, "file_record") and not rows(rt, "capture")
    start.assert_not_called()


@pytest.mark.parametrize("revoke", ["cancel", "hold"])
def test_revocation_after_file_publish_blocks_fact_and_survives_restart(root, revoke):
    armed = False
    hold_id = None

    def fault(stage):
        nonlocal hold_id
        if armed and stage == "file_after_published":
            if revoke == "cancel":
                assert pull(rt, [command(2, cancel=True)], 2)
            else:
                hold_id = rt.hold("trusted_local_stop", "fixture-hold")

    with run(root, fault=fault) as rt:
        admit(rt)
        run_id = rows(rt, "assignment")[0]["run_id"]
        first = rt.files.stage(uid(1), {"capture_id": uid(21), "device_id": uid(99)}, b"first", recording_run_id=run_id)
        assert rt.files.publish(first)
        second = rt.files.stage(uid(1), {"capture_id": uid(22), "device_id": uid(99)}, b"second", recording_run_id=run_id)
        armed = True
        assert rt.files.publish(second) is None
        assert not rt.files.reference(second)
        assert rt.files.stage(uid(1), {"capture_id": uid(23), "device_id": uid(99)}, b"third", recording_run_id=run_id) is None
        if hold_id is not None:
            assert rt.release_hold(hold_id, "operator", "fixture-release", verified=True)
            assert rt.recording_allowed(uid(1), run_id)

    with run(root) as rt:
        assert {row["file_id"]: row["state"] for row in rows(rt, "file_record")} == {first: "available", second: "published"}
        assert rt.files.publish(second) is None and rt.files.reference(second) is None
        assert [row["file_id"] for row in rows(rt, "capture")] == [first]
        assert len([row for row in rows(rt, "outbox") if row["kind"] == "capture.recorded"]) == 1
        with rt.files.reference(first) as published:
            assert published.read() == b"first"


def test_existing_file_intent_keeps_legacy_late_publish_behavior(root):
    with run(root) as rt:
        admit(rt)
        file_id = rt.files.stage(uid(1), {"capture_id": uid(21), "device_id": uid(99)}, b"legacy")
        assert pull(rt, [command(2, cancel=True)], 2)
        assert rt.files.publish(file_id)
        with rt.files.reference(file_id) as published:
            assert published.read() == b"legacy"


def test_same_segment_reuses_ids_and_new_segment_with_same_bytes_is_distinct(root, sealed_mp4, monkeypatch):
    def handoff(source, scratch, duration, report, *, eligible, accept, **options):
        metadata, content = read_sealed_segment(sealed_mp4)
        for segment_id in (uid(81), uid(81), uid(82)):
            event = {**metadata, "segment_id": segment_id}
            report({**event, **accept(event, content)})

    monkeypatch.setattr(recording, "record_segments", handoff)
    with run(root) as rt:
        admit(rt)
        run_id = rows(rt, "assignment")[0]["run_id"]
        events = []
        record_assignment(rt, "rtsp://127.0.0.1/fixture", sealed_mp4.parent, 1, events.append,
                          assignment_id=uid(1), run_id=run_id, device_id=uid(99))
        first, repeated, new = events
        assert first == repeated and first["sha256"] == new["sha256"]
        assert first["capture_id"] != new["capture_id"] and new["sequence"] == first["sequence"] + 1
        assert len(rows(rt, "file_record")) == len(rows(rt, "capture")) == 2
        before = {table: rows(rt, table) for table in ("file_record", "capture", "outbox", "assignment")}

    with run(root) as rt:
        replay = replay_assignment_segment(rt, uid(1), uid(81), sealed_mp4)
        for key in ("capture_id", "file_id", "event_id", "sequence", "sha256"):
            assert replay[key] == first[key]
        assert {table: rows(rt, table) for table in before} == before
        with rt.files.reference(first["file_id"]) as reference:
            assert reference.read() == sealed_mp4.read_bytes()


def test_replay_rejects_conflicting_bytes_and_unknown_assignment(root, sealed_mp4, monkeypatch):
    def handoff(source, scratch, duration, report, *, eligible, accept, **options):
        evidence, content = read_sealed_segment(sealed_mp4)
        report(accept({**evidence, "segment_id": uid(83)}, content))

    monkeypatch.setattr(recording, "record_segments", handoff)
    with run(root) as rt:
        admit(rt, count=2)
        events = []
        record_assignment(rt, "srt://127.0.0.1:18890", sealed_mp4.parent, 1, events.append,
                          assignment_id=uid(1), run_id=rows(rt, "assignment")[0]["run_id"], device_id=uid(99))
        original, = events
        before = {table: rows(rt, table) for table in ("file_record", "capture", "outbox", "assignment", "recovery")}
        with pytest.raises(LedgerError, match="^recording_segment_unknown$"):
            replay_assignment_segment(rt, uid(2), uid(83), sealed_mp4)
        changed = sealed_mp4.with_name("different.mp4")
        changed.write_bytes(sealed_mp4.read_bytes() + struct.pack(">I4s", 8, b"free"))
        changed.chmod(0o600)
        with pytest.raises(LedgerError, match="^recording_segment_conflict$"):
            replay_assignment_segment(rt, uid(1), uid(83), changed)
        assert {table: rows(rt, table) for table in before} == before
        with rt.files.reference(original["file_id"]) as reference:
            assert reference.read() == sealed_mp4.read_bytes()


def test_interrupted_publication_replays_the_reserved_segment_after_recovery(root, sealed_mp4):
    segment_id = uid(84)
    payload = {"capture_id": recording._capture_id(uid(1), segment_id), "device_id": uid(99)}

    def fail_after_move(stage):
        if stage == "file_after_published":
            raise RuntimeError("interrupted_before_available")

    with run(root, fault=fail_after_move) as rt:
        admit(rt)
        run_id = rows(rt, "assignment")[0]["run_id"]
        file_id = rt.files.stage(uid(1), payload, sealed_mp4.read_bytes(), recording_run_id=run_id,
                                 recording_segment_id=segment_id)
        with pytest.raises(RuntimeError, match="interrupted_before_available"):
            rt.files.publish(file_id)
        assert not rows(rt, "capture")

    with run(root) as rt:
        capture, = rows(rt, "capture")
        outbox = rows(rt, "outbox")
        replay = replay_assignment_segment(rt, uid(1), segment_id, sealed_mp4)
        assert replay["file_id"] == file_id == capture["file_id"]
        assert replay["capture_id"] == payload["capture_id"] == capture["capture_id"]
        assert replay["event_id"] == capture["event_id"] and replay["sequence"] == outbox[-1]["sequence"]
        assert rows(rt, "capture") == [capture] and rows(rt, "outbox") == outbox
