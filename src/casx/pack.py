"""Packed layout: chunks and manifests appended as records to large pack files. No network access.

A record is a 42-byte header (magic, kind, algorithm, payload length, digest) followed by the payload.
The SQLite table `pack_loc` maps (kind, scope, algorithm, digest) to (pack, payload offset, length).
Appended bytes become reachable only when the service inserts their locations in its commit
transaction, so a crash before the commit leaves unreferenced bytes at the tail of a pack, which
`recover` truncates. A known object written again (constant-work ingest) is appended again and the
first location is kept, so the second copy is dead space until a compaction, which is not implemented.

With `shared=True` several processes on one host may append to the same store: each append takes an
exclusive flock on a per-(kind, scope) lock file, finds the newest pack and its current size under that
lock, and writes the whole record before releasing it, so records never interleave. Two processes that
append the same unknown chunk both write it; the first committed location wins and the other copy is dead.
"""

from __future__ import annotations

import os
import sqlite3
import struct
from pathlib import Path

from .errors import IntegrityError, InvalidInput
from .hashing import ALGO_NAMES, ALGOS, digest, valid_hex
from .locks import FileLock
from .store import Fault, _F_NOCACHE, check_scope, fcntl

MAGIC = b"CXR1"
HEADER = struct.Struct("<4sBBI32s")
KINDS = {"chunks": 1, "manifests": 2}
KIND_NAMES = {v: k for k, v in KINDS.items()}
DEFAULT_PACK_BYTES = 64 << 20


def _ensure_table(db: sqlite3.Connection) -> None:
    db.execute(
        "CREATE TABLE IF NOT EXISTS pack_loc(kind INTEGER NOT NULL, scope TEXT NOT NULL, algo INTEGER NOT NULL, digest BLOB NOT NULL,"
        " pack INTEGER NOT NULL, offset INTEGER NOT NULL, length INTEGER NOT NULL, PRIMARY KEY(kind, scope, algo, digest)) WITHOUT ROWID"
    )


class PackStore:
    """Same object interface as BlobStore, backed by append-only pack files."""

    layout = "pack"

    def __init__(self, root: str | os.PathLike, db: sqlite3.Connection, durable: bool = False, fault: Fault | None = None,
                 pack_bytes: int = DEFAULT_PACK_BYTES, shared: bool = False):
        if pack_bytes < HEADER.size + 1:
            raise InvalidInput("pack size too small")
        self.root = Path(root).resolve()
        self.db = db
        self.durable = durable
        self.fault = fault
        self.pack_bytes = pack_bytes
        (self.root / "packs").mkdir(parents=True, exist_ok=True)
        (self.root / "tmp").mkdir(parents=True, exist_ok=True)
        _ensure_table(db)
        self._pending: dict[tuple[int, str, int, bytes], tuple[int, int, int]] = {}
        self._active: dict[tuple[int, str], tuple[int, int, int]] = {}
        self._dirty: set[int] = set()
        self._rfd: dict[tuple[str, bool], int] = {}
        self.shared = shared
        self._locks: dict[tuple[int, str], FileLock] = {}
        self.append_lock_wait_s = 0.0
        self._nrec = 0

    def _key(self, kind: str, scope: str, algo: str, hexd: str) -> tuple[int, str, int, bytes]:
        check_scope(scope)
        if kind not in KINDS or algo not in ALGOS or not valid_hex(hexd):
            raise InvalidInput("invalid digest reference")
        return KINDS[kind], scope, ALGOS[algo], bytes.fromhex(hexd)

    def pack_path(self, kind: int, scope: str, pack: int) -> Path:
        return self.root / "packs" / KIND_NAMES[kind] / (scope or "_global") / f"pack-{pack:06d}.dat"

    def _open_active(self, kind: int, scope: str, need: int) -> tuple[int, int]:
        cur = self._active.get((kind, scope))
        if cur is None:
            d = self.root / "packs" / KIND_NAMES[kind] / (scope or "_global")
            d.mkdir(parents=True, exist_ok=True)
            nums = sorted(int(p.stem.split("-")[1]) for p in d.glob("pack-*.dat"))
            n = nums[-1] if nums else 0
            fd = os.open(self.pack_path(kind, scope, n), os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
            cur = (n, fd, os.fstat(fd).st_size)
        n, fd, size = cur
        if size > 0 and size + need > self.pack_bytes:
            os.close(fd)
            self._dirty.discard(fd)
            n += 1
            fd = os.open(self.pack_path(kind, scope, n), os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
            size = os.fstat(fd).st_size
        self._active[(kind, scope)] = (n, fd, size)
        return n, fd

    def exists(self, kind: str, scope: str, algo: str, hexd: str) -> bool:
        k = self._key(kind, scope, algo, hexd)
        return k in self._pending or self._loc(k) is not None

    def _loc(self, k):
        return self.db.execute("SELECT pack, offset, length FROM pack_loc WHERE kind=? AND scope=? AND algo=? AND digest=?", k).fetchone()

    def write(self, kind: str, scope: str, algo: str, hexd: str, data: bytes) -> None:
        k = self._key(kind, scope, algo, hexd)
        rec = HEADER.pack(MAGIC, k[0], k[2], len(data), k[3]) + data
        if self.shared:
            n, start = self._append_shared(k[0], scope, rec)
        else:
            n, fd = self._open_active(k[0], scope, len(rec))
            start = self._active[(k[0], scope)][2]
            self._write_all(fd, rec)
            self._active[(k[0], scope)] = (n, fd, start + len(rec))
            self._dirty.add(fd)
        self._pending.setdefault(k, (n, start + HEADER.size, len(data)))

    def _write_all(self, fd: int, rec: bytes) -> None:
        hook = self.fault
        if hook is None:
            done = 0
            while done < len(rec):
                done += os.write(fd, rec[done:])
            return
        i = self._nrec
        self._nrec += 1
        half = HEADER.size + (len(rec) - HEADER.size) // 2
        for lo, hi in ((0, half), (half, len(rec))):
            done = lo
            while done < hi:
                done += os.write(fd, rec[done:hi])
            if hi == half:
                hook("pack_mid_record", i)
        hook("pack_after_record", i)

    def _append_shared(self, kind: int, scope: str, rec: bytes) -> tuple[int, int]:
        """Append one record under the (kind, scope) append lock; return (pack number, record start offset)."""
        lock = self._locks.get((kind, scope))
        if lock is None:
            lock = self._locks[(kind, scope)] = FileLock(self.root / "packs" / KIND_NAMES[kind] / (scope or "_global") / ".append.lock")
        self.append_lock_wait_s += lock.acquire(exclusive=True)
        try:
            cur = self._active.get((kind, scope))
            if cur is None:
                d = self.root / "packs" / KIND_NAMES[kind] / (scope or "_global")
                nums = sorted(int(p.stem.split("-")[1]) for p in d.glob("pack-*.dat"))
                n, fd = (nums[-1] if nums else 0), -1
            else:
                n, fd, _ = cur
            while self.pack_path(kind, scope, n + 1).exists():
                n += 1
            if cur is None or cur[0] != n:
                if fd >= 0:
                    os.close(fd)
                    self._dirty.discard(fd)
                fd = os.open(self.pack_path(kind, scope, n), os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
            size = os.fstat(fd).st_size
            if size > 0 and size + len(rec) > self.pack_bytes:
                os.close(fd)
                self._dirty.discard(fd)
                n += 1
                fd = os.open(self.pack_path(kind, scope, n), os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
                size = os.fstat(fd).st_size
            self._write_all(fd, rec)
            self._active[(kind, scope)] = (n, fd, size + len(rec))
            self._dirty.add(fd)
            return n, size
        finally:
            lock.release()

    def prepare_commit(self) -> None:
        if self.fault is not None:
            self.fault("pack_before_fsync", 0)
        if self.durable:
            for fd in self._dirty:
                os.fsync(fd)
        self._dirty.clear()
        if self.fault is not None:
            self.fault("pack_after_fsync", 0)

    def commit_locations(self, db: sqlite3.Connection) -> None:
        for k, (n, off, ln) in self._pending.items():
            db.execute("INSERT OR IGNORE INTO pack_loc(kind,scope,algo,digest,pack,offset,length) VALUES (?,?,?,?,?,?,?)", (*k, n, off, ln))

    def after_commit(self) -> None:
        self._pending.clear()

    def discard_pending(self) -> None:
        self._pending.clear()

    def _locate(self, kind: str, scope: str, algo: str, hexd: str):
        k = self._key(kind, scope, algo, hexd)
        loc = self._pending.get(k) or self._loc(k)
        if loc is None:
            raise FileNotFoundError(f"{kind} object {algo}:{hexd[:12]}… not in any pack")
        return k, loc

    def _fd(self, kind: int, scope: str, pack: int, nocache: bool) -> int:
        p = str(self.pack_path(kind, scope, pack))
        fd = self._rfd.get((p, nocache))
        if fd is None:
            fd = os.open(p, os.O_RDONLY)
            if nocache and fcntl is not None:
                fcntl.fcntl(fd, _F_NOCACHE, 1)
            self._rfd[(p, nocache)] = fd
        return fd

    def read(self, kind: str, scope: str, algo: str, hexd: str, verify: bool = True, nocache: bool = False) -> bytes:
        k, (n, off, ln) = self._locate(kind, scope, algo, hexd)
        data = os.pread(self._fd(k[0], scope, n, nocache), ln, off)
        if len(data) != ln or (verify and digest(algo, data) != hexd):
            raise IntegrityError(f"{kind} object {algo}:{hexd[:12]}… failed digest verification")
        return data

    def read_range(self, kind: str, scope: str, algo: str, hexd: str, lo: int, hi: int, verify: bool, nocache: bool) -> bytes:
        if verify:
            return self.read(kind, scope, algo, hexd, True, nocache)[lo:hi]
        k, (n, off, ln) = self._locate(kind, scope, algo, hexd)
        return os.pread(self._fd(k[0], scope, n, nocache), hi - lo, off + lo)

    def iter_payloads(self, kind: str):
        """(scope, algo, hexd, payload) for every located object of `kind`, in pack order."""
        rows = self.db.execute("SELECT scope, algo, digest, pack, offset, length FROM pack_loc WHERE kind=? ORDER BY scope, pack, offset",
                               (KINDS[kind],)).fetchall()
        for scope, a, dg, n, off, ln in rows:
            data = os.pread(self._fd(KINDS[kind], scope, n, False), ln, off)
            yield scope, ALGO_NAMES[a], dg.hex(), data

    def pack_files(self, kind: str | None = None):
        for kd in ([kind] if kind else list(KINDS)):
            base = self.root / "packs" / kd
            if not base.is_dir():
                continue
            for sd in sorted(base.iterdir()):
                for p in sorted(sd.glob("pack-*.dat")):
                    yield KINDS[kd], ("" if sd.name == "_global" else sd.name), int(p.stem.split("-")[1]), p

    def scan(self, path: Path):
        """Parse records sequentially. Yields (record_start, kind, algo, length, digest) and stops at the first bad header."""
        size = path.stat().st_size
        with open(path, "rb") as f:
            pos = 0
            while pos < size:
                h = f.read(HEADER.size)
                if len(h) < HEADER.size:
                    yield pos, None, None, None, None
                    return
                magic, kd, a, ln, dg = HEADER.unpack(h)
                if magic != MAGIC or kd not in KIND_NAMES or a not in ALGO_NAMES or pos + HEADER.size + ln > size:
                    yield pos, None, None, None, None
                    return
                yield pos, kd, a, ln, dg
                f.seek(ln, 1)
                pos += HEADER.size + ln

    def scrub_headers(self) -> list[tuple]:
        """Bad or inconsistent record headers: a header that does not parse, or a located object whose header disagrees."""
        bad = []
        loc = {(r[0], r[1], r[4], r[5] - HEADER.size): (r[2], r[3], r[6]) for r in self.db.execute(
            "SELECT kind, scope, algo, digest, pack, offset, length FROM pack_loc")}
        seen = set()
        for kd, scope, n, p in self.pack_files():
            for start, hk, a, ln, dg in self.scan(p):
                if hk is None:
                    bad.append(("pack_header", scope, KIND_NAMES[kd], f"pack-{n:06d}@{start}"))
                    break
                want = loc.get((kd, scope, n, start))
                if want is not None:
                    seen.add((kd, scope, n, start))
                    if want != (a, dg, ln):
                        bad.append(("pack_header", scope, KIND_NAMES[kd], f"pack-{n:06d}@{start}"))
        for key in set(loc) - seen:
            bad.append(("pack_header", key[1], KIND_NAMES[key[0]], f"pack-{key[2]:06d}@{key[3]}"))
        return bad

    def recover(self) -> dict:
        """Truncate every pack to the end of its last located record; count dead (unlocated) interior bytes."""
        self._pending.clear()
        self.close_fds()
        ends: dict[tuple[int, str, int], int] = {}
        for kd, scope, n, end in self.db.execute("SELECT kind, scope, pack, MAX(offset + length) FROM pack_loc GROUP BY kind, scope, pack"):
            ends[(kd, scope, n)] = end
        live = {(r[0], r[1], r[2], r[3]) for r in self.db.execute("SELECT kind, scope, pack, offset FROM pack_loc")}
        truncated = dead = removed = 0
        for kd, scope, n, p in self.pack_files():
            end = ends.get((kd, scope, n), 0)
            size = p.stat().st_size
            if size > end:
                with open(p, "r+b") as f:
                    f.truncate(end)
                    if self.durable:
                        os.fsync(f.fileno())
                truncated += size - end
            for start, hk, _, ln, _ in self.scan(p):
                if hk is not None and (kd, scope, n, start + HEADER.size) not in live:
                    dead += HEADER.size + ln
                    removed += 1
        return {"tmp_removed": 0, "orphans_removed": 0, "tail_bytes_truncated": truncated, "dead_records": removed, "dead_bytes": dead}

    def drop_locations(self, live_chunks: set, live_manifests: set) -> int:
        n = 0
        for kd, scope, a, dg in self.db.execute("SELECT kind, scope, algo, digest FROM pack_loc").fetchall():
            live = live_chunks if kd == KINDS["chunks"] else live_manifests
            if (scope, ALGO_NAMES[a], dg.hex()) not in live:
                self.db.execute("DELETE FROM pack_loc WHERE kind=? AND scope=? AND algo=? AND digest=?", (kd, scope, a, dg))
                n += 1
        return n

    def bytes_on_disk(self, kind: str, allocated: bool = False) -> int:
        total = 0
        for *_, p in self.pack_files(kind):
            st = p.stat()
            total += st.st_blocks * 512 if allocated else st.st_size
        return total

    def payload_bytes(self, kind: str) -> int:
        return self.db.execute("SELECT COALESCE(SUM(length),0) FROM pack_loc WHERE kind=?", (KINDS[kind],)).fetchone()[0]

    def clean_tmp(self) -> int:
        return 0

    def close_fds(self) -> None:
        for fd in self._rfd.values():
            os.close(fd)
        self._rfd.clear()
        for _, fd, _ in self._active.values():
            os.close(fd)
        self._active.clear()
        self._dirty.clear()
        for lock in self._locks.values():
            lock.close()
        self._locks.clear()


__all__ = ["PackStore", "HEADER", "MAGIC", "DEFAULT_PACK_BYTES"]
