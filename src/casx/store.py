"""Local-file blob store with an SQLite chunk index. No network access."""

from __future__ import annotations

import os
import re
import sqlite3
from pathlib import Path
from typing import Callable

from .errors import IntegrityError, InvalidInput
from .hashing import ALGO_NAMES, ALGOS, digest, valid_hex

_SCOPE = re.compile(r"^[a-z0-9_-]{1,32}$")
Fault = Callable[[str, int], None]

try:
    import fcntl

    _F_NOCACHE = getattr(fcntl, "F_NOCACHE", 48)
except ImportError:  # pragma: no cover
    fcntl = None
    _F_NOCACHE = None


def check_scope(scope: str) -> str:
    if scope != "" and not _SCOPE.fullmatch(scope):
        raise InvalidInput("invalid scope/tenant identifier")
    return scope


class BlobStore:
    layout = "file"

    def __init__(self, root: str | os.PathLike, durable: bool = False, fault: Fault | None = None):
        self.root = Path(root).resolve()
        self.durable = durable
        self.fault = fault
        for sub in ("chunks", "manifests", "tmp"):
            (self.root / sub).mkdir(parents=True, exist_ok=True)
        self._root_str = str(self.root) + os.sep
        self._nwrites = 0

    def _path(self, kind: str, scope: str, algo: str, hexd: str) -> Path:
        check_scope(scope)
        if algo not in ALGOS or not valid_hex(hexd):
            raise InvalidInput("invalid digest reference")
        p = self.root / kind / (scope or "_global") / algo / hexd[:2] / hexd[2:]
        if not str(p).startswith(self._root_str):
            raise InvalidInput("path escapes store root")
        return p

    def exists(self, kind: str, scope: str, algo: str, hexd: str) -> bool:
        return self._path(kind, scope, algo, hexd).is_file()

    def write(self, kind: str, scope: str, algo: str, hexd: str, data: bytes) -> None:
        final = self._path(kind, scope, algo, hexd)
        final.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.root / "tmp" / (os.urandom(8).hex() + ".part")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        hook = self.fault
        try:
            with os.fdopen(fd, "wb") as f:
                if hook is None:
                    f.write(data)
                else:
                    i = self._nwrites
                    self._nwrites += 1
                    f.write(data[: len(data) // 2])
                    f.flush()
                    hook("blob_mid_write", i)
                    f.write(data[len(data) // 2 :])
                    f.flush()
                    hook("blob_before_fsync", i)
                if self.durable:
                    f.flush()
                    os.fsync(f.fileno())
                if hook is not None:
                    hook("blob_after_fsync", i)
            os.replace(tmp, final)
            if hook is not None:
                hook("blob_after_rename", i)
        except BaseException:
            try:
                os.unlink(tmp)
            except FileNotFoundError:
                pass
            raise

    def read(self, kind: str, scope: str, algo: str, hexd: str, verify: bool = True, nocache: bool = False) -> bytes:
        p = self._path(kind, scope, algo, hexd)
        fd = os.open(p, os.O_RDONLY)
        try:
            if nocache and fcntl is not None:
                fcntl.fcntl(fd, _F_NOCACHE, 1)
            with os.fdopen(fd, "rb", closefd=False) as f:
                data = f.read()
        finally:
            os.close(fd)
        if verify and digest(algo, data) != hexd:
            raise IntegrityError(f"{kind} object {algo}:{hexd[:12]}… failed digest verification")
        return data

    def read_range(self, kind: str, scope: str, algo: str, hexd: str, lo: int, hi: int, verify: bool, nocache: bool) -> bytes:
        if verify:
            return self.read(kind, scope, algo, hexd, True, nocache)[lo:hi]
        p = self._path(kind, scope, algo, hexd)
        fd = os.open(p, os.O_RDONLY)
        try:
            if nocache and fcntl is not None:
                fcntl.fcntl(fd, _F_NOCACHE, 1)
            return os.pread(fd, hi - lo, lo)
        finally:
            os.close(fd)

    def iter_objects(self, kind: str):
        base = self.root / kind
        for scope_dir in sorted(base.iterdir()):
            for algo_dir in sorted(scope_dir.iterdir()):
                for sub in sorted(algo_dir.iterdir()):
                    for f in sorted(sub.iterdir()):
                        scope = "" if scope_dir.name == "_global" else scope_dir.name
                        yield scope, algo_dir.name, sub.name + f.name, f

    def iter_payloads(self, kind: str):
        for scope, algo, hexd, f in self.iter_objects(kind):
            yield scope, algo, hexd, f.read_bytes()

    def prepare_commit(self) -> None:
        pass

    def commit_locations(self, db) -> None:
        pass

    def after_commit(self) -> None:
        pass

    def discard_pending(self) -> None:
        pass

    def close_fds(self) -> None:
        pass

    def clean_tmp(self) -> int:
        n = 0
        for f in (self.root / "tmp").iterdir():
            f.unlink()
            n += 1
        return n

    def bytes_on_disk(self, kind: str, allocated: bool = False) -> int:
        """Apparent bytes (st_size) or file-system allocated bytes (st_blocks * 512)."""
        total = 0
        for *_, f in self.iter_objects(kind):
            st = f.stat()
            total += st.st_blocks * 512 if allocated else st.st_size
        return total


def open_db(path: Path, busy_timeout_s: float | None = None) -> sqlite3.Connection:
    conn = sqlite3.connect(path, isolation_level=None) if busy_timeout_s is None else sqlite3.connect(path, isolation_level=None, timeout=busy_timeout_s)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS chunks(
            scope TEXT NOT NULL, algo INTEGER NOT NULL, digest BLOB NOT NULL,
            size INTEGER NOT NULL, refs INTEGER NOT NULL,
            PRIMARY KEY(scope, algo, digest)) WITHOUT ROWID;
        CREATE TABLE IF NOT EXISTS assets(
            tenant TEXT NOT NULL, name TEXT NOT NULL, version INTEGER NOT NULL,
            owner TEXT NOT NULL, algo INTEGER NOT NULL, manifest BLOB NOT NULL,
            size INTEGER NOT NULL, media_type TEXT, seq INTEGER NOT NULL,
            PRIMARY KEY(tenant, name, version)) WITHOUT ROWID;
        CREATE TABLE IF NOT EXISTS chunk_tenants(
            algo INTEGER NOT NULL, digest BLOB NOT NULL, tenant TEXT NOT NULL,
            PRIMARY KEY(algo, digest, tenant)) WITHOUT ROWID;
        CREATE TABLE IF NOT EXISTS grants(
            tenant TEXT NOT NULL, name TEXT NOT NULL, principal_tenant TEXT NOT NULL, principal TEXT NOT NULL,
            perm TEXT NOT NULL, PRIMARY KEY(tenant, name, principal_tenant, principal)) WITHOUT ROWID;
        """
    )
    return conn


__all__ = ["BlobStore", "open_db", "check_scope", "ALGO_NAMES"]
