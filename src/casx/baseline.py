"""Baseline: no deduplication, no hashing, no integrity metadata. One file per ingest."""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path

from .errors import InvalidInput
from .service import check_name
from .store import fcntl, _F_NOCACHE


class NoDedupStore:
    def __init__(self, root: str | os.PathLike):
        self.root = Path(root).resolve()
        (self.root / "blobs").mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(self.root / "catalog.sqlite", isolation_level=None)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=NORMAL")
        self.db.execute(
            "CREATE TABLE IF NOT EXISTS assets(name TEXT, version INTEGER, blob INTEGER, size INTEGER, PRIMARY KEY(name,version)) WITHOUT ROWID"
        )

    def ingest(self, name: str, data: bytes) -> int:
        check_name(name)
        v = self.db.execute("SELECT COALESCE(MAX(version),0)+1 FROM assets WHERE name=?", (name,)).fetchone()[0]
        blob = self.db.execute("SELECT COALESCE(MAX(blob),0)+1 FROM assets").fetchone()[0]
        (self.root / "blobs" / f"{blob:08d}").write_bytes(data)
        self.db.execute("INSERT INTO assets VALUES (?,?,?,?)", (name, v, blob, len(data)))
        return v

    def _blob(self, name: str, version: int | None):
        check_name(name)
        q = "SELECT blob,size FROM assets WHERE name=? " + ("AND version=?" if version else "ORDER BY version DESC LIMIT 1")
        row = self.db.execute(q, (name, version) if version else (name,)).fetchone()
        if row is None:
            raise InvalidInput("no such asset")
        return row

    def get(self, name: str, version: int | None = None, nocache: bool = False) -> bytes:
        blob, _ = self._blob(name, version)
        fd = os.open(self.root / "blobs" / f"{blob:08d}", os.O_RDONLY)
        try:
            if nocache and fcntl is not None:
                fcntl.fcntl(fd, _F_NOCACHE, 1)
            with os.fdopen(fd, "rb", closefd=False) as f:
                return f.read()
        finally:
            os.close(fd)

    def read_range(self, name: str, offset: int, length: int, version: int | None = None, nocache: bool = False) -> bytes:
        blob, _ = self._blob(name, version)
        fd = os.open(self.root / "blobs" / f"{blob:08d}", os.O_RDONLY)
        try:
            if nocache and fcntl is not None:
                fcntl.fcntl(fd, _F_NOCACHE, 1)
            return os.pread(fd, length, offset)
        finally:
            os.close(fd)

    def stats(self) -> dict:
        logical = self.db.execute("SELECT COALESCE(SUM(size),0) FROM assets").fetchone()[0]
        stats = [f.stat() for f in (self.root / "blobs").iterdir()]
        physical = sum(st.st_size for st in stats)
        alloc = sum(st.st_blocks * 512 for st in stats)
        self.db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        return {"logical_bytes": logical, "chunk_bytes": physical, "manifest_bytes": 0, "unique_chunks": 0, "index_bytes": 0,
                "chunk_alloc_bytes": alloc, "manifest_alloc_bytes": 0, "db_alloc_bytes": 0}
