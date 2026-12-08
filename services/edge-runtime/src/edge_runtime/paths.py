import ctypes
import errno
import fcntl
import os
import stat
import sys
from contextlib import ExitStack
from pathlib import Path

DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW


def component(name):
    if not name or name in {".", ".."} or "/" in name or "\\" in name or "\x00" in name:
        raise ValueError("unsafe_path")
    return name


def publish_noreplace(source_fd, source, target_fd, target):
    libc = ctypes.CDLL(None, use_errno=True)
    if sys.platform == "darwin":
        function, flags = getattr(libc, "renameatx_np", None), 4  # RENAME_EXCL
    elif sys.platform.startswith("linux"):
        function, flags = getattr(libc, "renameat2", None), 1  # RENAME_NOREPLACE
    else:
        function = None
    if function is None:
        raise OSError(errno.ENOTSUP, "atomic_publish_unavailable")
    function.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
    function.restype = ctypes.c_int
    if function(source_fd, os.fsencode(component(source)), target_fd, os.fsencode(component(target)), flags):
        code = ctypes.get_errno()
        raise OSError(code, os.strerror(code))


class Layout:
    def __init__(self, root, *, create=False, authorize_create=None):
        p = Path(root)
        if not p.is_absolute() or ".." in p.parts or p == Path(p.anchor):
            raise ValueError("invalid_data_root")
        # Canonicalize the parent (e.g. macOS /var), never follow the root itself.
        self.root = p.parent.resolve(strict=True) / p.name
        self.create = create
        self.authorize_create = authorize_create
        self.db = self.root / "db" / "edge-runtime.sqlite3"
        self.stack = ExitStack()
        self.fds = {}

    def __enter__(self):
        try:
            if self.create:
                self.root.mkdir(mode=0o700, exist_ok=True)
            root_fd = self._open_dir(self.root)
            self.fds["root"] = root_fd
            os.set_inheritable(root_fd, False)
            fcntl.flock(root_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            if self.create:
                # Optional marker for existing operators. The lock is on the root.
                try:
                    os.close(os.open("runtime.lock", os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                                     0o600, dir_fd=root_fd))
                except FileExistsError:
                    pass
            if self.create and not self.db.exists():
                if set(os.listdir(root_fd)) - {"runtime.lock"}:
                    raise ValueError("data_root_not_empty")
                if self.authorize_create is not None:
                    self.authorize_create()
            for child, parent in (("db", "root"), ("files", "root"), ("staging", "files"),
                                  ("objects", "files"), ("quarantine", "files")):
                fd = self.fds[parent]
                if self.create:
                    try:
                        os.mkdir(child, mode=0o700, dir_fd=fd)
                    except FileExistsError:
                        pass
                self.fds[child] = self._open_dir(child, fd)
            self.check()
            return self
        except BaseException:
            self.stack.close()
            raise

    def __exit__(self, *args):
        self.stack.close()

    def _open_dir(self, name, parent=None):
        fd = os.open(name, DIR_FLAGS, dir_fd=parent)
        self.stack.callback(os.close, fd)
        info = os.fstat(fd)
        if info.st_uid != os.geteuid() or info.st_mode & 0o077:
            raise PermissionError("data_directory_permissions")
        return fd

    @staticmethod
    def _check_file(info):
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_uid != os.geteuid() or info.st_mode & 0o022:
            raise PermissionError("unsafe_file")

    def check(self):
        places = {"root": self.root, "db": self.db.parent, "files": self.root / "files"}
        places.update({k: self.root / "files" / k for k in ("staging", "objects", "quarantine")})
        for key, path in places.items():
            live = path.stat(follow_symlinks=False)
            pinned = os.fstat(self.fds[key])
            if (not stat.S_ISDIR(live.st_mode) or live.st_uid != os.geteuid() or live.st_mode & 0o077
                    or (live.st_dev, live.st_ino) != (pinned.st_dev, pinned.st_ino)):
                raise PermissionError("data_directory_replaced")
        if os.fstat(self.fds["staging"]).st_dev != os.fstat(self.fds["objects"]).st_dev:
            raise OSError(errno.EXDEV, "storage_cross_device")

    def open_file(self, directory, name, flags=os.O_RDONLY):
        self.check()
        fd = os.open(component(name), flags | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600, dir_fd=self.fds[directory])
        try:
            self._check_file(os.fstat(fd))
        except BaseException:
            os.close(fd)
            raise
        return fd
