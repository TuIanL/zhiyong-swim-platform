import os
import sqlite3
import stat
from contextlib import closing
from pathlib import Path

from .db import LedgerError


class IsolatedBindingRegistry:
    """A trusted test authority, provisioned outside individual data roots."""

    def __init__(self, path):
        path = Path(path).absolute()
        self.path = path.parent.resolve() / path.name

    def consume(self, scope):
        try:
            info = self.path.stat(follow_symlinks=False)
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid()
                    or info.st_mode & 0o077 or info.st_nlink != 1):
                raise LedgerError("binding_recovery_required")
            with closing(sqlite3.connect(self.path.as_uri() + "?mode=rw", uri=True)) as conn, conn:
                conn.execute("BEGIN IMMEDIATE")
                used = conn.execute("""UPDATE binding SET state='existing'
                    WHERE tenant=? AND site=? AND node=? AND state='new'""", scope).rowcount
                if used != 1:
                    raise LedgerError("binding_recovery_required")
        except (OSError, sqlite3.Error) as exc:
            raise LedgerError("binding_recovery_required") from exc

    def register_fixture(self, scope):
        """Issue one synthetic enrollment from the isolated test harness."""
        fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        os.close(fd)
        with closing(sqlite3.connect(self.path)) as conn, conn:
            conn.execute("""CREATE TABLE binding (tenant TEXT NOT NULL, site TEXT NOT NULL,
                node TEXT PRIMARY KEY, state TEXT NOT NULL CHECK(state IN ('new','existing')))""")
            conn.execute("INSERT INTO binding VALUES(?,?,?,'new')", scope)
