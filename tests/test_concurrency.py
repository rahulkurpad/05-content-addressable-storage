import hashlib
import multiprocessing as mp
import sys
import threading
import time
from pathlib import Path

import numpy as np
import pytest

from casx import CasService, ChunkerSpec, Principal

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "bench"))
import conc_workers as cw  # noqa: E402

CTX = mp.get_context("spawn")
SPEC = ChunkerSpec("cdcm", 4096)


def _objects(n=24, size=60_000):
    rng = np.random.default_rng(3)
    shared = [rng.bytes(size) for _ in range(4)]
    out = []
    for i in range(n):
        t = f"t{i % 3}"
        data = shared[i % 4] if i % 2 else shared[i % 4][: size // 2] + rng.bytes(size // 2)
        out.append((t, f"obj{i}", data))
    return out


def _write_files(tmp_path, objs):
    d = tmp_path / "objs"
    d.mkdir()
    ops = []
    for t, n, data in objs:
        p = d / f"{t}_{n}.bin"
        p.write_bytes(data)
        ops.append((t, n, str(p)))
    return ops


@pytest.mark.parametrize("layout", ["file", "pack"])
def test_concurrent_writers_match_sequential(tmp_path, layout):
    objs = _objects()
    ops = _write_files(tmp_path, objs)
    cfg = {"chunker": "cdcm-4k", "layout": layout, "pack_bytes": 200_000}
    root = tmp_path / "store"
    start, q = CTX.Event(), CTX.Queue()
    procs = [CTX.Process(target=cw.writer, args=(str(root), cfg, ops[j::4], j, start, q)) for j in range(4)]
    for p in procs:
        p.start()
    start.set()
    rows = [r for _ in procs for r in q.get()]
    for p in procs:
        p.join()
    assert all(p.exitcode == 0 for p in procs) and len(rows) == len(objs)
    s = CasService(root, SPEC, layout=layout, pack_bytes=200_000, shared=True)
    for t, n, data in objs:
        assert s.get(Principal("owner", t), t, n) == data
    assert s.scrub()["bad"] == []
    seq = CasService(tmp_path / "seq", SPEC, layout=layout, pack_bytes=200_000)
    for t, n, data in objs:
        seq.ingest(Principal("owner", t), n, data)
    assert s.stats()["unique_chunks"] == seq.stats()["unique_chunks"]
    assert s.db.execute("SELECT SUM(refs) FROM chunks").fetchone() == seq.db.execute("SELECT SUM(refs) FROM chunks").fetchone()
    rec = s.recover()
    if layout == "pack":
        assert rec["tail_bytes_truncated"] == 0
        assert s.stats()["chunk_payload_bytes"] == seq.stats()["chunk_payload_bytes"]
    assert s.scrub()["bad"] == []
    s.close()
    seq.close()


@pytest.mark.parametrize("layout", ["file", "pack"])
def test_readers_see_exact_bytes_during_writes(tmp_path, layout):
    objs = _objects(n=12)
    ops = _write_files(tmp_path, objs)
    root = tmp_path / "store"
    cfg = {"chunker": "cdcm-4k", "layout": layout}
    s = CasService(root, SPEC, layout=layout, shared=True)
    for t, n, data in objs[:6]:
        s.ingest(Principal("owner", t), n, data)
    s.close()
    plan = [(t, n, hashlib.sha256(d).hexdigest()) for t, n, d in objs[:6]]
    start, stop, wq, rq = CTX.Event(), CTX.Event(), CTX.Queue(), CTX.Queue()
    w = [CTX.Process(target=cw.writer, args=(str(root), cfg, ops[6 + j :: 2], j, start, wq)) for j in range(2)]
    r = [CTX.Process(target=cw.reader, args=(str(root), cfg, plan, 10 + j, 0, start, stop, rq)) for j in range(2)]
    for p in w + r:
        p.start()
    start.set()
    wrows = [x for _ in w for x in wq.get()]
    stop.set()
    rrows = [x for _ in r for x in rq.get()]
    for p in w + r:
        p.join()
    assert len(wrows) == 6 and rrows and all(x["ok"] == 1 for x in rrows)


def _hold_ingest(root, layout, gate_in, gate_out, result):
    def fault(point, i):
        if point == "before_commit":
            gate_in.set()
            gate_out.wait(10)

    s = CasService(root, SPEC, layout=layout, shared=True, fault=fault)
    s.ingest(Principal("owner", "ta"), "held", b"x" * 50_000 + bytes(range(256)) * 40)
    result.append(s.get(Principal("owner", "ta"), "ta", "held"))
    s.close()


@pytest.mark.parametrize("layout", ["file", "pack"])
def test_recover_waits_for_running_ingest(tmp_path, layout):
    root = tmp_path / "s"
    CasService(root, SPEC, layout=layout, shared=True).close()
    gate_in, gate_out, result = threading.Event(), threading.Event(), []
    th = threading.Thread(target=_hold_ingest, args=(root, layout, gate_in, gate_out, result))
    th.start()
    assert gate_in.wait(10)
    done = threading.Event()
    out = {}

    def rec():
        s = CasService(root, SPEC, layout=layout, shared=True)
        out["rec"] = s.recover()
        s.close()
        done.set()

    rt = threading.Thread(target=rec)
    rt.start()
    time.sleep(0.4)
    assert not done.is_set()
    gate_out.set()
    th.join()
    rt.join()
    assert out["rec"]["store_lock_wait_s"] > 0.2
    assert result and result[0] == b"x" * 50_000 + bytes(range(256)) * 40
    assert out["rec"].get("orphans_removed", 0) == 0 and out["rec"].get("tail_bytes_truncated", 0) == 0


def test_unshared_recover_during_ingest_destroys_data(tmp_path):
    """Why the store lock exists: without it, recovery deletes the uncommitted chunks of a running ingest."""
    root = tmp_path / "s"
    CasService(root, SPEC).close()
    gate_in, gate_out = threading.Event(), threading.Event()
    err = []

    def ingest():
        def fault(point, i):
            if point == "before_commit":
                gate_in.set()
                gate_out.wait(10)

        s = CasService(root, SPEC, fault=fault)
        s.ingest(Principal("owner", "ta"), "held", np.random.default_rng(1).bytes(80_000))
        try:
            s.get(Principal("owner", "ta"), "ta", "held")
        except FileNotFoundError as e:
            err.append(e)
        s.close()

    th = threading.Thread(target=ingest)
    th.start()
    assert gate_in.wait(10)
    s = CasService(root, SPEC)
    assert s.recover()["orphans_removed"] > 0
    s.close()
    gate_out.set()
    th.join()
    assert err


def test_pack_shared_rollover_keeps_records_whole(tmp_path):
    cfg = {"chunker": "cdcm-4k", "layout": "pack", "pack_bytes": 50_000}
    objs = [(f"t{i % 2}", f"o{i}", np.random.default_rng(i).bytes(40_000)) for i in range(16)]
    ops = _write_files(tmp_path, objs)
    root = tmp_path / "store"
    start, q = CTX.Event(), CTX.Queue()
    procs = [CTX.Process(target=cw.writer, args=(str(root), cfg, ops[j::4], j, start, q)) for j in range(4)]
    for p in procs:
        p.start()
    start.set()
    for _ in procs:
        q.get()
    for p in procs:
        p.join()
    s = CasService(root, SPEC, layout="pack", pack_bytes=50_000, shared=True)
    assert s.store.scrub_headers() == []
    assert sum(1 for _ in s.store.pack_files("chunks")) > 5
    for t, n, d in objs:
        assert s.get(Principal("owner", t), t, n) == d
    s.close()


def test_shared_mode_receipts_and_default_unchanged(tmp_path):
    d = np.random.default_rng(5).bytes(100_000)
    a = CasService(tmp_path / "a", SPEC)
    b = CasService(tmp_path / "b", SPEC, shared=True)
    ra, rb = a.ingest(Principal("o", "t"), "x", d), b.ingest(Principal("o", "t"), "x", d)
    assert ra == rb and a.last_timing == {} and set(b.last_timing) == {"db_lock_s", "store_lock_s", "append_lock_s", "total_s"}
    assert a.stats()["chunk_bytes"] == b.stats()["chunk_bytes"]
    a.close()
    b.close()
