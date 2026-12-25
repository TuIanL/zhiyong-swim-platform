import os
from contextlib import ExitStack, contextmanager
from uuid import uuid4

from .db import canonical
from .mock_analysis import MAX_OBSERVATION_BYTES
from .paths import DIR_FLAGS, publish_noreplace
from .protocol import ContractError, parse, uuid_value


@contextmanager
def _run_directory(layout, run_id, *, create=False):
    uuid_value(run_id)
    layout.check()
    parent = layout.fds["root"]
    with ExitStack() as stack:
        for name in ("analysis-runs", run_id):
            if create:
                try:
                    os.mkdir(name, 0o700, dir_fd=parent)
                except FileExistsError:
                    pass
                os.fsync(parent)
            fd = os.open(name, DIR_FLAGS, dir_fd=parent)
            stack.callback(os.close, fd)
            info = os.fstat(fd)
            if info.st_uid != os.geteuid() or info.st_mode & 0o077:
                raise PermissionError("analysis_directory_permissions")
            parent = fd
        yield parent


def read_observation(layout, run_id, position):
    with _run_directory(layout, run_id) as folder:
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
        fd = os.open(f"step-{position}.json", flags, dir_fd=folder)
        with os.fdopen(fd, "rb") as stream:
            layout._check_file(os.fstat(stream.fileno()))
            raw = stream.read(MAX_OBSERVATION_BYTES + 1)
        if len(raw) > MAX_OBSERVATION_BYTES:
            raise ContractError("analysis_evidence_limit")
        return parse(raw)


def publish_observation(layout, run_id, position, observation):
    with _run_directory(layout, run_id, create=True) as folder:
        staging = f".step-{uuid4()}"
        target = f"step-{position}.json"
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
        with os.fdopen(os.open(staging, flags, 0o600, dir_fd=folder), "wb") as stream:
            try:
                stream.write(canonical(observation).encode())
                stream.flush()
                os.fsync(stream.fileno())
                publish_noreplace(folder, staging, folder, target)
            except BaseException:
                os.unlink(staging, dir_fd=folder)
                raise
        os.fsync(folder)
