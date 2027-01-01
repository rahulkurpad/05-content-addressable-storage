"""Worker processes for the concurrency experiments. Each worker opens its own CasService(shared=True) on one store.

Workers communicate with the coordinator only through multiprocessing pipes and semaphores (spawn context, no sockets).
Object bytes are read from local files before the timed call; only the store operation is timed.
"""

from __future__ import annotations

import hashlib
import time
from pathlib import Path

import numpy as np

import common
from casx import CasService, Principal


def open_service(root: str, cfg: dict) -> CasService:
    kw = dict(cfg)
    spec = common.spec_from_label(kw.pop("chunker"))
    return CasService(root, spec, shared=True, **kw)


def writer(root: str, cfg: dict, ops: list, worker: int, start, out_q) -> None:
    """ops: [(tenant, name, path)]. Puts one list of per-ingest rows on out_q."""
    s = open_service(root, cfg)
    blobs = [(t, n, Path(p).read_bytes()) for t, n, p in ops]
    rows = []
    start.wait()
    for t, n, data in blobs:
        ts = time.time()
        t0 = time.perf_counter()
        r = s.ingest(Principal("owner", t), n, data)
        lat = time.perf_counter() - t0
        lt = s.last_timing
        rows.append({"op": "ingest", "worker": worker, "tenant": t, "name": n, "bytes": len(data), "t_wall": ts, "latency_s": lat,
                     "db_lock_s": lt.get("db_lock_s", 0.0), "append_lock_s": lt.get("append_lock_s", 0.0), "store_lock_s": lt.get("store_lock_s", 0.0),
                     "new_bytes": r.new_bytes if r.new_bytes is not None else -1, "ok": 1, "error": ""})
    s.close()
    out_q.put(rows)


def reader(root: str, cfg: dict, plan: list, worker: int, n_reads: int, start, stop, out_q) -> None:
    """plan: [(tenant, name, sha256)]. Reads plan entries in a seeded random order with digest verification and checks the
    returned bytes against the expected SHA-256. Stops after n_reads reads, or when `stop` is set if n_reads is 0."""
    s = open_service(root, cfg)
    rng = np.random.default_rng([worker, 4711])
    rows = []
    start.wait()
    k = 0
    while (n_reads and k < n_reads) or (not n_reads and not stop.is_set()):
        t, n, sha = plan[int(rng.integers(len(plan)))]
        ts = time.time()
        t0 = time.perf_counter()
        err = ""
        try:
            out = s.get(Principal("owner", t), t, n)
            lat = time.perf_counter() - t0
            ok = int(hashlib.sha256(out).hexdigest() == sha)
            size = len(out)
        except Exception as e:  # recorded, never hidden: a failed read is a result
            lat, ok, size, err = time.perf_counter() - t0, 0, 0, f"{type(e).__name__}: {e}"
        rows.append({"op": "get", "worker": worker, "tenant": t, "name": n, "bytes": size, "t_wall": ts, "latency_s": lat, "db_lock_s": 0.0,
                     "append_lock_s": 0.0, "store_lock_s": 0.0, "new_bytes": -1, "ok": ok, "error": err})
        k += 1
    s.close()
    out_q.put(rows)


def background(root: str, cfg: dict, tenant: str, seed: int, obj_bytes: int, start, stop, out_q) -> None:
    """Contention load for the leakage experiment: alternate ingests (half drawn from a pool shared by all background
    tenants, so they also deduplicate against each other) and verified reads of the tenant's own earlier objects."""
    s = open_service(root, cfg)
    pool_rng = np.random.default_rng([seed, 0])
    pool = [pool_rng.bytes(obj_bytes) for _ in range(8)]
    rng = np.random.default_rng([seed, int(tenant[2:]) + 1])
    p = Principal("owner", tenant)
    names, ingests, gets = [], 0, 0
    start.wait()
    while not stop.is_set():
        data = pool[int(rng.integers(len(pool)))] if rng.random() < 0.5 else rng.bytes(obj_bytes)
        name = f"bg{ingests}"
        s.ingest(p, name, data)
        names.append(name)
        ingests += 1
        s.get(p, tenant, names[int(rng.integers(len(names)))])
        gets += 1
    s.close()
    out_q.put({"tenant": tenant, "ingests": ingests, "gets": gets})
