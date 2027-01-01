"""Ingest/retrieve service: chunk -> immutable manifest -> logical catalog.

A digest is never authorization: every read goes through (principal, tenant, name)
and the grants table; there is no API that fetches by digest on behalf of a principal.

`shared=True` lets several processes on one host open the same store. SQLite (WAL) serializes the commit
transactions and readers do not block; an ingest holds a shared flock on `store.lock` from its first
write until its commit, and recovery and digest migration take it exclusively, so recovery never removes
the not-yet-committed objects of a running ingest. The packed layout serializes appends per (kind, scope).
`last_timing` records the lock waits of the last ingest. There is no cross-host or networked locking.
"""

from __future__ import annotations

import hashlib
import hmac
import os
import re
import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path

from .chunking import ChunkerSpec, chunk_lengths
from .errors import AuthorizationError, IntegrityError, InvalidInput, ManifestError
from .hashing import ALGO_NAMES, ALGOS, digest
from .locks import FileLock
from .manifest import FORMATS, Manifest, parse_manifest
from .pack import DEFAULT_PACK_BYTES, PackStore
from .store import BlobStore, Fault, check_scope, open_db

MITIGATIONS = ("none", "constant_work", "random_threshold")
_NAME = re.compile(r"^[A-Za-z0-9._/-]{1,200}$")


def check_name(name: str) -> str:
    if not isinstance(name, str) or not _NAME.fullmatch(name) or name.startswith("/") or name.endswith("/"):
        raise InvalidInput("invalid logical name")
    if any(seg in ("", ".", "..") for seg in name.split("/")):
        raise InvalidInput("invalid logical name")
    return name


@dataclass(frozen=True)
class Principal:
    id: str
    tenant: str


@dataclass(frozen=True)
class Receipt:
    tenant: str
    name: str
    version: int
    size: int
    chunk_count: int
    manifest_digest: str
    new_chunks: int | None
    new_bytes: int | None


class CasService:
    def __init__(
        self,
        root: str | os.PathLike,
        spec: ChunkerSpec = ChunkerSpec("cdc", 8192),
        algo: str = "sha256",
        dedup_scope: str = "global",
        durable: bool = False,
        expose_dedup_stats: bool = True,
        fault: Fault | None = None,
        manifest_format: str = "json",
        leak_mitigation: str = "none",
        threshold_max: int = 4,
        secret: bytes | None = None,
        layout: str = "file",
        pack_bytes: int = DEFAULT_PACK_BYTES,
        shared: bool = False,
        busy_timeout_s: float = 600.0,
    ):
        if algo not in ALGOS:
            raise InvalidInput("unsupported algorithm")
        if dedup_scope not in ("global", "tenant"):
            raise InvalidInput("dedup_scope must be 'global' or 'tenant'")
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        if manifest_format not in FORMATS:
            raise InvalidInput("unsupported manifest format")
        if leak_mitigation not in MITIGATIONS or threshold_max < 2:
            raise InvalidInput("invalid leak mitigation")
        if layout not in ("file", "pack"):
            raise InvalidInput("layout must be 'file' or 'pack'")
        self.layout = layout
        self.spec, self.algo, self.dedup_scope = spec, algo, dedup_scope
        self.manifest_format = manifest_format
        self.leak_mitigation, self.threshold_max = leak_mitigation, threshold_max
        self._secret = secret if secret is not None else os.urandom(32)
        self.expose_dedup_stats = expose_dedup_stats
        self.fault = fault
        self.shared = shared
        self.last_timing: dict[str, float] = {}
        self.db = open_db(self.root / "catalog.sqlite", busy_timeout_s if shared else None)
        self._lock = FileLock(self.root / "store.lock") if shared else None
        if layout == "pack":
            self.store = PackStore(self.root, self.db, durable=durable, fault=fault, pack_bytes=pack_bytes, shared=shared)
        else:
            self.store = BlobStore(self.root, durable=durable, fault=fault)

    def close(self) -> None:
        self.store.close_fds()
        self.db.close()
        if self._lock is not None:
            self._lock.close()

    def _exclusive(self) -> float:
        return self._lock.acquire(exclusive=True) if self._lock is not None else 0.0

    def _unlock(self) -> None:
        if self._lock is not None:
            self._lock.release()

    def _scope(self, tenant: str) -> str:
        check_scope(tenant)
        return tenant if self.dedup_scope == "tenant" else ""

    def _hook(self, point: str, i: int = 0) -> None:
        if self.fault is not None:
            self.fault(point, i)

    def _authorize(self, p: Principal, tenant: str, name: str, perm: str) -> None:
        check_scope(tenant)
        owner = self._owner(tenant, name)
        if p.tenant == tenant and perm == "write" and (owner is None or owner == p.id):
            return
        if p.tenant == tenant and owner == p.id:
            return
        g = self.db.execute(
            "SELECT perm FROM grants WHERE tenant=? AND name=? AND principal_tenant=? AND principal=?", (tenant, name, p.tenant, p.id)
        ).fetchone()
        if g and (g[0] == perm or (g[0] == "write" and perm == "read")):
            return
        raise AuthorizationError("not authorized")

    def _owner(self, tenant: str, name: str) -> str | None:
        row = self.db.execute("SELECT owner FROM assets WHERE tenant=? AND name=? ORDER BY version LIMIT 1", (tenant, name)).fetchone()
        return row[0] if row else None

    def grant(self, owner: Principal, tenant: str, name: str, principal_id: str, perm: str = "read", principal_tenant: str | None = None) -> None:
        """Grant `perm` on (tenant, name) to the principal (principal_tenant, principal_id); the grantee's tenant defaults to the asset's tenant."""
        if perm not in ("read", "write"):
            raise InvalidInput("invalid permission")
        check_name(name)
        gt = tenant if principal_tenant is None else principal_tenant
        check_scope(gt)
        if self._owner(tenant, name) != owner.id or owner.tenant != tenant:
            raise AuthorizationError("only the owner can grant access")
        self.db.execute(
            "INSERT OR REPLACE INTO grants(tenant,name,principal_tenant,principal,perm) VALUES (?,?,?,?,?)",
            (tenant, name, gt, principal_id, perm),
        )

    def ingest(self, p: Principal, name: str, data: bytes, media_type: str | None = None) -> Receipt:
        if self._lock is None:
            return self._ingest(p, name, data, media_type)
        t0 = time.perf_counter()
        wait = self._lock.acquire(exclusive=False)
        a0 = getattr(self.store, "append_lock_wait_s", 0.0)
        try:
            r = self._ingest(p, name, data, media_type)
        finally:
            self._lock.release()
        self.last_timing.update(store_lock_s=wait, append_lock_s=getattr(self.store, "append_lock_wait_s", 0.0) - a0,
                                total_s=time.perf_counter() - t0)
        return r

    def _ingest(self, p: Principal, name: str, data: bytes, media_type: str | None) -> Receipt:
        check_name(name)
        tenant = p.tenant
        self._authorize(p, tenant, name, "write")
        scope, algo = self._scope(tenant), self.algo
        lengths = chunk_lengths(data, self.spec)
        entries: list[tuple[str, int]] = []
        pos = 0
        for n in lengths:
            entries.append((digest(algo, data[pos : pos + n]), n))
            pos += n
        a = ALGOS[algo]
        new_chunks = new_bytes = 0
        seen: set[str] = set()
        pos = 0
        todo = []
        mit = self.leak_mitigation
        for i, (d, n) in enumerate(entries):
            if d not in seen:
                seen.add(d)
                known = self.db.execute(
                    "SELECT 1 FROM chunks WHERE scope=? AND algo=? AND digest=?", (scope, a, bytes.fromhex(d))
                ).fetchone()
                if not known or mit == "constant_work" or (mit == "random_threshold" and scope == "" and not self._may_dedup(a, d, tenant)):
                    todo.append((i, d, pos, n))
            pos += n
        for k, (i, d, off, n) in enumerate(todo):
            self.store.write("chunks", scope, algo, d, data[off : off + n])
            new_chunks += 1
            new_bytes += n
            self._hook("chunk_written", k)
        man = Manifest(algo=algo, size=len(data), chunker=self.spec.params(), chunks=tuple(entries))
        raw = man.encode(self.manifest_format)
        md = digest(algo, raw)
        if mit != "none" or not self.store.exists("manifests", scope, algo, md):
            self.store.write("manifests", scope, algo, md, raw)
        self._hook("manifest_written")
        self._hook("before_commit")
        self.store.prepare_commit()
        db = self.db
        if self.shared:
            tb = time.perf_counter()
            db.execute("BEGIN IMMEDIATE")
            self.last_timing = {"db_lock_s": time.perf_counter() - tb}
        else:
            db.execute("BEGIN IMMEDIATE")
        try:
            self.store.commit_locations(db)
            for d, n in entries:
                db.execute(
                    "INSERT INTO chunks(scope,algo,digest,size,refs) VALUES (?,?,?,?,1) "
                    "ON CONFLICT(scope,algo,digest) DO UPDATE SET refs=refs+1",
                    (scope, a, bytes.fromhex(d), n),
                )
            if scope == "":
                for d in seen:
                    db.execute("INSERT OR IGNORE INTO chunk_tenants(algo,digest,tenant) VALUES (?,?,?)", (a, bytes.fromhex(d), tenant))
            v = db.execute("SELECT COALESCE(MAX(version),0)+1 FROM assets WHERE tenant=? AND name=?", (tenant, name)).fetchone()[0]
            seq = db.execute("SELECT COALESCE(MAX(seq),0)+1 FROM assets").fetchone()[0]
            db.execute(
                "INSERT INTO assets(tenant,name,version,owner,algo,manifest,size,media_type,seq) VALUES (?,?,?,?,?,?,?,?,?)",
                (tenant, name, v, p.id, a, bytes.fromhex(md), len(data), media_type, seq),
            )
            self._hook("in_commit")
            db.execute("COMMIT")
        except BaseException:
            if db.in_transaction:
                db.execute("ROLLBACK")
            self.store.discard_pending()
            raise
        self.store.after_commit()
        self._hook("after_commit")
        show = self.expose_dedup_stats
        return Receipt(tenant, name, v, len(data), len(entries), md, new_chunks if show else None, new_bytes if show else None)

    def _chunk_threshold(self, a: int, d: str) -> int:
        """Secret per-chunk threshold in [2, threshold_max] (keyed hash of the digest, stable across probes)."""
        h = hmac.new(self._secret, bytes([a]) + bytes.fromhex(d), hashlib.sha256).digest()
        return 2 + int.from_bytes(h[:4], "big") % (self.threshold_max - 1)

    def _may_dedup(self, a: int, d: str, tenant: str) -> bool:
        """Randomized-threshold rule: cross-tenant dedup only once enough distinct tenants hold the chunk."""
        db = self.db
        if db.execute("SELECT 1 FROM chunk_tenants WHERE algo=? AND digest=? AND tenant=?", (a, bytes.fromhex(d), tenant)).fetchone():
            return True
        n = db.execute("SELECT COUNT(*) FROM chunk_tenants WHERE algo=? AND digest=?", (a, bytes.fromhex(d))).fetchone()[0]
        return n >= self._chunk_threshold(a, d)

    def _row(self, p: Principal, tenant: str, name: str, version: int | None):
        check_name(name)
        self._authorize(p, tenant, name, "read")
        if version is None:
            q = self.db.execute(
                "SELECT version,algo,manifest,size FROM assets WHERE tenant=? AND name=? ORDER BY version DESC LIMIT 1",
                (tenant, name),
            )
        else:
            q = self.db.execute(
                "SELECT version,algo,manifest,size FROM assets WHERE tenant=? AND name=? AND version=?",
                (tenant, name, version),
            )
        row = q.fetchone()
        if row is None:
            raise AuthorizationError("not authorized")
        return row

    def _load_manifest(self, scope: str, algo: str, md: str, verify: bool) -> Manifest:
        raw = self.store.read("manifests", scope, algo, md, verify=verify)
        return parse_manifest(raw, expected_digest=md if verify else None)

    def _scope_for_read(self, tenant: str) -> str:
        return self._scope(tenant)

    def get(self, p: Principal, tenant: str, name: str, version: int | None = None, verify: bool = True, nocache: bool = False) -> bytes:
        v, a, mraw, size = self._row(p, tenant, name, version)
        algo, scope = ALGO_NAMES[a], self._scope_for_read(tenant)
        man = self._load_manifest(scope, algo, mraw.hex(), verify)
        parts = [self.store.read("chunks", scope, algo, d, verify=verify, nocache=nocache) for d, _ in man.chunks]
        out = b"".join(parts)
        if verify and len(out) != man.size:
            raise IntegrityError("reconstructed length mismatch")
        return out

    def read_range(self, p: Principal, tenant: str, name: str, offset: int, length: int, version: int | None = None, verify: bool = True, nocache: bool = False) -> bytes:
        if offset < 0 or length < 0:
            raise InvalidInput("invalid range")
        v, a, mraw, size = self._row(p, tenant, name, version)
        algo, scope = ALGO_NAMES[a], self._scope_for_read(tenant)
        man = self._load_manifest(scope, algo, mraw.hex(), verify)
        end = min(offset + length, man.size)
        out, pos = [], 0
        for d, n in man.chunks:
            lo, hi = max(offset, pos), min(end, pos + n)
            if lo < hi:
                out.append(self.store.read_range("chunks", scope, algo, d, lo - pos, hi - pos, verify, nocache))
            pos += n
            if pos >= end:
                break
        return b"".join(out)

    def scrub(self) -> dict:
        bad, checked, nbytes = [], 0, 0
        for scope, algo, hexd, data in self.store.iter_payloads("chunks"):
            checked += 1
            nbytes += len(data)
            if digest(algo, data) != hexd:
                bad.append(("chunk", scope, algo, hexd))
        for scope, algo, hexd, raw in self.store.iter_payloads("manifests"):
            checked += 1
            nbytes += len(raw)
            try:
                if digest(algo, raw) != hexd:
                    raise ManifestError("digest")
                parse_manifest(raw, hexd)
            except ManifestError:
                bad.append(("manifest", scope, algo, hexd))
        if self.layout == "pack":
            bad.extend(self.store.scrub_headers())
        return {"checked": checked, "bytes": nbytes, "bad": bad}

    def recover(self) -> dict:
        """Remove temp files and unreferenced chunk/manifest files left by interrupted ingests (pack layout: truncate pack tails).

        With `shared=True` this waits for running ingests to finish and blocks new ones until it returns."""
        wait = self._exclusive()
        try:
            out = self._recover()
        finally:
            self._unlock()
        if self.shared:
            out["store_lock_wait_s"] = wait
        return out

    def _recover(self) -> dict:
        if self.layout == "pack":
            return self.store.recover()
        removed_tmp = self.store.clean_tmp()
        live_chunks = {(r[0], ALGO_NAMES[r[1]], r[2].hex()) for r in self.db.execute("SELECT scope,algo,digest FROM chunks")}
        live_man = {(self._scope(r[0]), ALGO_NAMES[r[1]], r[2].hex()) for r in self.db.execute("SELECT tenant,algo,manifest FROM assets")}
        orphans = 0
        for scope, algo, hexd, f in self.store.iter_objects("chunks"):
            if (scope, algo, hexd) not in live_chunks:
                f.unlink()
                orphans += 1
        for scope, algo, hexd, f in self.store.iter_objects("manifests"):
            if (scope, algo, hexd) not in live_man:
                f.unlink()
                orphans += 1
        return {"tmp_removed": removed_tmp, "orphans_removed": orphans}

    def migrate(self, new_algo: str) -> dict:
        """Rehash every asset version under `new_algo`; logical (tenant,name,version) is unchanged."""
        if new_algo not in ALGOS:
            raise InvalidInput("unsupported algorithm")
        self._exclusive()
        try:
            return self._migrate(new_algo)
        finally:
            self._unlock()

    def _migrate(self, new_algo: str) -> dict:
        na = ALGOS[new_algo]
        rows = self.db.execute("SELECT tenant,name,version,algo,manifest FROM assets WHERE algo<>?", (na,)).fetchall()
        done = 0
        for tenant, name, version, a, mraw in rows:
            old_algo, scope = ALGO_NAMES[a], self._scope(tenant)
            man = self._load_manifest(scope, old_algo, mraw.hex(), True)
            entries = []
            for d, n in man.chunks:
                data = self.store.read("chunks", scope, old_algo, d, verify=True)
                nd = digest(new_algo, data)
                known = self.db.execute("SELECT 1 FROM chunks WHERE scope=? AND algo=? AND digest=?", (scope, na, bytes.fromhex(nd))).fetchone()
                if not known and not self.store.exists("chunks", scope, new_algo, nd):
                    self.store.write("chunks", scope, new_algo, nd, data)
                entries.append((nd, n))
            nm = Manifest(algo=new_algo, size=man.size, chunker=man.chunker, chunks=tuple(entries))
            raw = nm.encode(self.manifest_format)
            nmd = digest(new_algo, raw)
            if not self.store.exists("manifests", scope, new_algo, nmd):
                self.store.write("manifests", scope, new_algo, nmd, raw)
            self.store.prepare_commit()
            self.db.execute("BEGIN IMMEDIATE")
            try:
                self.store.commit_locations(self.db)
                for d, n in entries:
                    self.db.execute(
                        "INSERT INTO chunks(scope,algo,digest,size,refs) VALUES (?,?,?,?,1) "
                        "ON CONFLICT(scope,algo,digest) DO UPDATE SET refs=refs+1",
                        (scope, na, bytes.fromhex(d), n),
                    )
                if scope == "":
                    for d, _ in entries:
                        self.db.execute("INSERT OR IGNORE INTO chunk_tenants(algo,digest,tenant) VALUES (?,?,?)", (na, bytes.fromhex(d), tenant))
                for d, n in man.chunks:
                    self.db.execute("UPDATE chunks SET refs=refs-1 WHERE scope=? AND algo=? AND digest=?", (scope, a, bytes.fromhex(d)))
                self.db.execute(
                    "UPDATE assets SET algo=?, manifest=? WHERE tenant=? AND name=? AND version=?",
                    (na, bytes.fromhex(nmd), tenant, name, version),
                )
                self.db.execute("COMMIT")
            except BaseException:
                if self.db.in_transaction:
                    self.db.execute("ROLLBACK")
                self.store.discard_pending()
                raise
            self.store.after_commit()
            done += 1
        return {"migrated_versions": done}

    def drop_unreferenced(self) -> dict:
        """Delete index rows with refs==0 and (via recover) their files; used after migration."""
        self._exclusive()
        try:
            return self._drop_unreferenced()
        finally:
            self._unlock()

    def _drop_unreferenced(self) -> dict:
        n = self.db.execute("DELETE FROM chunks WHERE refs<=0").rowcount
        if self.layout == "pack":
            live_chunks = {(r[0], ALGO_NAMES[r[1]], r[2].hex()) for r in self.db.execute("SELECT scope,algo,digest FROM chunks")}
            live_man = {(self._scope(r[0]), ALGO_NAMES[r[1]], r[2].hex()) for r in self.db.execute("SELECT tenant,algo,manifest FROM assets")}
            self.store.drop_locations(live_chunks, live_man)
        r = self._recover()
        return {"index_rows_removed": n, **r}

    def stats(self) -> dict:
        self.db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        chunk_b = self.store.bytes_on_disk("chunks")
        man_b = self.store.bytes_on_disk("manifests")
        logical = self.db.execute("SELECT COALESCE(SUM(size),0) FROM assets").fetchone()[0]
        nchunks = self.db.execute("SELECT COUNT(*) FROM chunks").fetchone()[0]
        chunk_a = self.store.bytes_on_disk("chunks", allocated=True)
        man_a = self.store.bytes_on_disk("manifests", allocated=True)
        db_a = sum(f.stat().st_blocks * 512 for f in self.root.glob("catalog.sqlite*") if f.is_file())
        pc = self.db.execute("PRAGMA page_count").fetchone()[0]
        ps = self.db.execute("PRAGMA page_size").fetchone()[0]
        idx_bytes = self._table_bytes("chunks")
        loc_bytes = self._table_bytes("pack_loc") if self.layout == "pack" else 0
        extra = {}
        if self.layout == "pack":
            extra = {"chunk_payload_bytes": self.store.payload_bytes("chunks"), "manifest_payload_bytes": self.store.payload_bytes("manifests"),
                     "pack_files": sum(1 for _ in self.store.pack_files())}
        return {
            "layout": self.layout,
            "loc_index_bytes": loc_bytes,
            **extra,
            "logical_bytes": logical,
            "chunk_bytes": chunk_b,
            "manifest_bytes": man_b,
            "unique_chunks": nchunks,
            "index_bytes": idx_bytes + max(loc_bytes, 0),
            "db_file_bytes": pc * ps,
            "chunk_alloc_bytes": chunk_a,
            "manifest_alloc_bytes": man_a,
            "db_alloc_bytes": db_a,
        }

    def _table_bytes(self, table: str) -> int:
        try:
            r = self.db.execute("SELECT SUM(pgsize) FROM dbstat WHERE name=?", (table,)).fetchone()
            return int(r[0] or 0)
        except sqlite3.OperationalError:
            return -1
