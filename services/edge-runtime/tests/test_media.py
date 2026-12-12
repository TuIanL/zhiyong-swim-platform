import hashlib
import os
from types import SimpleNamespace

import pytest

from edge_runtime import files
from edge_runtime.media import get_recording, list_recordings, open_recording
from edge_runtime.recording import MAX_SEGMENT_BYTES
from support import admit, initialize_runtime, rows, run, uid


def stage(runtime, ident, *, assignment=1, recording=True, legacy=False, data=b"synthetic recording"):
    options = {}
    if recording:
        run_id = next(row["run_id"] for row in rows(runtime, "assignment") if row["assignment_id"] == uid(assignment))
        options["recording_run_id"] = run_id
        if not legacy:
            options["recording_segment_id"] = uid(ident + 900)
    return runtime.files.stage(uid(assignment), {"capture_id": uid(ident), "device_id": uid(70)}, data, **options)


def publish(runtime, ident, **options):
    file_id = stage(runtime, ident, **options)
    assert runtime.files.publish(file_id)
    return file_id


def test_recording_catalog_uses_existing_facts_and_stable_pagination(root):
    data = b"synthetic recording"
    with run(root) as runtime:
        admit(runtime)
        assert list_recordings(runtime) == {"items": [], "next_cursor": None}
        whole_second = publish(runtime, 101)
        runtime.clock.advance(0.25)
        tied = [publish(runtime, 102, legacy=True), publish(runtime, 103)]
        latest_first = [*sorted(tied, reverse=True), whole_second]
        before = {table: rows(runtime, table) for table in ("file_record", "capture", "outbox", "assignment")}

    with run(root) as runtime:
        seen = []
        cursor = None
        for index in range(3):
            page = list_recordings(runtime, limit=1, cursor=cursor)
            entry, = page["items"]
            seen.append(entry["file_id"])
            cursor = page["next_cursor"]
            assert (cursor is not None) == (index < 2)
            file_row = next(row for row in before["file_record"] if row["file_id"] == entry["file_id"])
            capture = next(row for row in before["capture"] if row["file_id"] == entry["file_id"])
            assert entry == get_recording(runtime, entry["file_id"]) == {
                "file_id": file_row["file_id"],
                "capture_id": capture["capture_id"],
                "device_id": uid(70),
                "occurred_at": file_row["occurred_at"],
                "expected_size_bytes": len(data),
                "expected_sha256": hashlib.sha256(data).hexdigest(),
            }
        assert seen == latest_first
        assert {table: rows(runtime, table) for table in before} == before


def test_recording_catalog_excludes_non_recording_unfinished_and_blocked_facts(root, tmp_path):
    other_root = initialize_runtime(tmp_path / "other-ledger")
    with run(other_root) as other:
        admit(other)
        foreign = publish(other, 201)
    with run(root) as runtime:
        admit(runtime, count=2)
        available = publish(runtime, 101)
        non_recording = publish(runtime, 102, recording=False)
        staged = stage(runtime, 103)
        published_only = stage(runtime, 104)
        runtime.files._publish(runtime.files._row(published_only), recovering=False)
        missing_capture = publish(runtime, 105)
        runtime.db.write(lambda conn: conn.execute("DELETE FROM capture WHERE file_id=?", (missing_capture,)))
        blocked = publish(runtime, 106, assignment=2)
        runtime.diagnose("assignment", uid(2), "file_unavailable")

        item, = list_recordings(runtime)["items"]
        assert item["file_id"] == available
        for absent in (non_recording, staged, published_only, missing_capture, blocked, foreign):
            assert get_recording(runtime, absent) is None


def test_recording_catalog_rejects_invalid_page_parameters(root):
    with run(root) as runtime:
        for bad_limit in (True, 0, 51, "1"):
            with pytest.raises(ValueError, match="invalid_recording_limit"):
                list_recordings(runtime, limit=bad_limit)
        for bad_cursor in ("", "x" * 65, "2026-13-01T00:00:00.123456Z|" + uid(1), "x" * 64):
            with pytest.raises(ValueError):
                list_recordings(runtime, cursor=bad_cursor)
        with pytest.raises(ValueError, match="invalid_uuid"):
            get_recording(runtime, "not-a-uuid")


@pytest.mark.parametrize("size", [64, MAX_SEGMENT_BYTES])
def test_bounded_recording_reference_opens_available_objects_at_or_below_limit(root, size):
    data = b"x" * size
    with run(root) as runtime:
        admit(runtime)
        file_id = publish(runtime, 101, data=data)
        with open_recording(runtime, file_id) as handle:
            assert os.fstat(handle.fileno()).st_size == size
            assert hashlib.file_digest(handle, "sha256").hexdigest() == hashlib.sha256(data).hexdigest()
        non_recording = publish(runtime, 102, recording=False)
        assert open_recording(runtime, non_recording) is None
        with runtime.files.reference(non_recording) as handle:
            assert handle.read() == b"synthetic recording"


@pytest.mark.parametrize("change", ["missing", "replaced"])
def test_bounded_recording_reference_rejects_missing_or_replaced_objects(root, change):
    data = b"original data"
    with run(root) as runtime:
        admit(runtime)
        file_id = publish(runtime, 101, data=data)
        path = root / "files" / "objects" / f"{file_id}.media"
        original = path.with_suffix(".original")
        path.rename(original)
        if change == "replaced":
            path.write_bytes(data)
            path.chmod(0o600)
        assert open_recording(runtime, file_id) is None
        assert original.read_bytes() == data
        assert rows(runtime, "recovery")[0]["reason"] == "file_unavailable"
        assert get_recording(runtime, file_id) is None


@pytest.mark.parametrize("source", ["ledger", "object"])
def test_bounded_recording_reference_checks_both_sizes_before_hashing(root, monkeypatch, source):
    with run(root) as runtime:
        admit(runtime)
        file_id = publish(runtime, 101)
        oversized = MAX_SEGMENT_BYTES + 1
        path = root / "files" / "objects" / f"{file_id}.media"
        if source == "ledger":
            runtime.db.write(lambda conn: conn.execute("UPDATE file_record SET expected_size=? WHERE file_id=?",
                                                      (oversized, file_id)))
        else:
            with path.open("r+b") as handle:
                handle.truncate(oversized)

        opened = []
        open_file = runtime.layout.open_file

        def watch_open(directory, name, *args):
            if directory == "objects":
                opened.append(name)
            return open_file(directory, name, *args)

        def unexpected_hash(*_):
            pytest.fail("oversized recordings must be rejected before hashing")

        monkeypatch.setattr(runtime.layout, "open_file", watch_open)
        monkeypatch.setattr(runtime.files, "_digest", unexpected_hash)
        assert open_recording(runtime, file_id) is None
        assert opened == ([] if source == "ledger" else [path.name])
        assert path.is_file()
        assert rows(runtime, "recovery")[0]["reason"] == "file_unavailable"


def test_recording_rehash_stays_bounded_if_object_grows(root, monkeypatch):
    data = b"x" * (128 * 1024)
    with run(root) as runtime:
        admit(runtime)
        file_id = publish(runtime, 101, data=data)
        path = root / "files" / "objects" / f"{file_id}.media"
        info = path.stat()
        os.utime(path, ns=(info.st_atime_ns, info.st_mtime_ns + 1_000_000))
        sizes = []
        sha256 = hashlib.sha256

        class GrowingDigest:
            def __init__(self):
                self.digest = sha256()

            def update(self, chunk):
                if not sizes:
                    with path.open("r+b") as handle:
                        handle.truncate(MAX_SEGMENT_BYTES + 1)
                sizes.append(len(chunk))
                self.digest.update(chunk)

            def hexdigest(self):
                return self.digest.hexdigest()

        monkeypatch.setattr(files, "hashlib", SimpleNamespace(sha256=GrowingDigest))
        assert open_recording(runtime, file_id) is None
        assert sum(sizes) == len(data)
        assert max(sizes) == 64 * 1024
        assert path.stat().st_size == MAX_SEGMENT_BYTES + 1
        assert rows(runtime, "recovery")[0]["reason"] == "file_unavailable"
