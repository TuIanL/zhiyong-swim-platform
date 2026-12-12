import argparse
import hashlib
import json
import sqlite3
from contextlib import closing
from pathlib import Path
from uuid import UUID

from edge_runtime.cli import config
from support import PAYLOAD, SCOPE, admit, run, uid

MEDIA = b"ES-01 synthetic capture"


def seed(root):
    with run(root) as runtime:
        admit(runtime)
        file_id = runtime.files.stage(uid(1), PAYLOAD, MEDIA)
        runtime.files.publish(file_id)


def snapshot(root):
    database = root / "db" / "edge-runtime.sqlite3"
    with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as conn:
        identity = conn.execute(
            "SELECT runtime_instance_id FROM identity WHERE singleton = 1"
        ).fetchone()
        capture = conn.execute(
            """SELECT c.capture_id, o.event_id, f.file_id, f.expected_hash
               FROM capture c
               JOIN file_record f ON f.file_id = c.file_id
               JOIN outbox o ON o.event_id = c.event_id
               WHERE c.capture_id = ? AND f.state = 'available'""",
            (PAYLOAD["capture_id"],),
        ).fetchone()
    if identity is None or capture is None:
        raise ValueError("隔离账本缺少安装身份或已发布的合成采集记录")
    runtime_instance_id, = identity
    capture_id, event_id, file_id, expected_hash = capture

    object_path = root / "files" / "objects" / f"{UUID(file_id)}.media"
    with object_path.open("rb") as handle:
        actual_hash = hashlib.file_digest(handle, "sha256").hexdigest()
    if actual_hash != expected_hash or actual_hash != hashlib.sha256(MEDIA).hexdigest():
        raise ValueError("合成文件摘要不匹配")

    return {
        "runtime_instance_id": runtime_instance_id,
        "capture_id": capture_id,
        "outbox_event_id": event_id,
        "object_sha256": actual_hash,
    }


def main():
    parser = argparse.ArgumentParser(description="在 ES-01 隔离卷上生成或核对合成采集记录")
    parser.add_argument("action", choices=("seed", "snapshot"))
    args = parser.parse_args()
    root, scope = config()
    if scope != SCOPE:
        parser.error("此夹具要求使用 ES-01 样例中的合成身份")
    if args.action == "seed":
        seed(Path(root))
    else:
        print(json.dumps(snapshot(Path(root)), sort_keys=True))


if __name__ == "__main__":
    main()
