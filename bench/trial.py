"""One benchmark trial in a fresh process (clean peak-RSS accounting). Prints one JSON line.

Random streams are independent of the strategy: range requests depend only on the corpus seed (shared by
every strategy); retrieval order, and the order of the retrieval modes, depend on (seed, repeat).
"""

import argparse
import json
import os
import resource
import shutil
import sys
import time
from pathlib import Path

import numpy as np

import common
from casx import CasService, Principal
from casx.baseline import NoDedupStore

P = Principal("bench", "bench")
RSS_DIV = 1 if sys.platform == "darwin" else 1024
MODES = [("uncached_verify", True, True), ("uncached_noverify", False, True), ("warm_verify", True, False), ("warm_noverify", False, False)]


def rss() -> int:
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * RSS_DIV


class Meter:
    def __enter__(self):
        self.w, self.c = time.perf_counter(), time.process_time()
        return self

    def __exit__(self, *a):
        self.wall, self.cpu = time.perf_counter() - self.w, time.process_time() - self.c


def pct(xs, q):
    return float(np.percentile(np.asarray(xs), q))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--strategy", required=True)
    ap.add_argument("--corpus", required=True)
    ap.add_argument("--work", required=True)
    ap.add_argument("--seed", type=int, required=True)
    ap.add_argument("--repeat", type=int, default=0)
    ap.add_argument("--n-range", type=int, default=400)
    ap.add_argument("--layout", choices=("file", "pack"), default="file")
    a = ap.parse_args()
    corpus = Path(a.corpus)
    desc = json.loads((corpus / "corpus.json").read_text())
    files = desc["files"]
    work = Path(a.work)
    if work.exists():
        shutil.rmtree(work)
    base = "none" if a.strategy == "none" else "cas"
    s = NoDedupStore(work) if base == "none" else CasService(work, common.spec_from_label(a.strategy), manifest_format=common.format_from_label(a.strategy),
                                                                   layout=a.layout)
    logical = desc["logical_bytes"]
    blobs = [(f, (corpus / f["file"]).read_bytes()) for f in files]
    rss0 = rss()
    load0 = os.getloadavg()[0]

    with Meter() as m_ing:
        for f, data in blobs:
            if base == "none":
                s.ingest(f["name"], data)
            else:
                s.ingest(P, f["name"], data)
    del blobs
    out = {"layout": a.layout, "strategy": a.strategy, "seed": a.seed, "repeat": a.repeat, "logical_bytes": logical, "files": len(files),
           "ingest_wall_s": m_ing.wall, "ingest_cpu_s": m_ing.cpu, "peak_rss_delta_bytes": rss() - rss0}
    st = s.stats()
    out.update({k: st[k] for k in ("chunk_bytes", "manifest_bytes", "unique_chunks", "index_bytes", "chunk_alloc_bytes", "manifest_alloc_bytes", "db_alloc_bytes")})
    for k in ("loc_index_bytes", "chunk_payload_bytes", "manifest_payload_bytes", "pack_files", "db_file_bytes"):
        if k in st:
            out[k] = st[k]
    files_ = [f for f in work.rglob("*") if f.is_file()]
    out["store_files"] = len(files_)
    data_dirs = (work / "chunks", work / "packs" / "chunks", work / "blobs")
    out["chunk_alloc_rounded_bytes"] = sum(-(-f.stat().st_size // 4096) * 4096 for f in files_ if any(dd in f.parents for dd in data_dirs))
    out["physical_bytes_data"] = st["chunk_bytes"] + st["manifest_bytes"]
    out["physical_bytes_total"] = out["physical_bytes_data"] + max(st["index_bytes"], 0)
    out["allocated_bytes_data"] = st["chunk_alloc_bytes"] + st["manifest_alloc_bytes"]
    out["allocated_bytes_total"] = out["allocated_bytes_data"] + st["db_alloc_bytes"]

    names = [f["name"] for f in files]
    sizes = {f["name"]: f["size"] for f in files}
    lookup_rng = np.random.default_rng([a.seed, 1])
    order_rng = np.random.default_rng([a.seed, 2, a.repeat])
    range_rng = np.random.default_rng([a.seed, 3])
    rlen = 65536
    picks = [(str(n), int(range_rng.integers(0, max(1, sizes[str(n)] - rlen)))) for n in range_rng.choice(names, a.n_range)]

    if base == "cas":
        digs = [(r[0], r[1], r[2]) for r in s.db.execute("SELECT scope,algo,digest FROM chunks")]
        idx = lookup_rng.integers(0, len(digs), 20000)
        absent = lookup_rng.integers(0, 256, (20000, 32), dtype=np.uint8)
        lat = []
        for k, i in enumerate(idx):
            sc, al, dg = digs[i]
            if k % 2:
                dg = bytes(absent[k])
            t0 = time.perf_counter_ns()
            s.db.execute("SELECT size FROM chunks WHERE scope=? AND algo=? AND digest=?", (sc, al, dg)).fetchone()
            lat.append(time.perf_counter_ns() - t0)
        out["index_lookup_p50_us"], out["index_lookup_p99_us"] = pct(lat, 50) / 1e3, pct(lat, 99) / 1e3
        lat = []
        for n in lookup_rng.choice(names, 2000):
            t0 = time.perf_counter_ns()
            s._row(P, "bench", str(n), None)
            lat.append(time.perf_counter_ns() - t0)
        out["catalog_lookup_p50_us"], out["catalog_lookup_p99_us"] = pct(lat, 50) / 1e3, pct(lat, 99) / 1e3

    def get(name, verify, nocache):
        if base == "none":
            return s.get(name, nocache=nocache)
        return s.get(P, "bench", name, verify=verify, nocache=nocache)

    modes = [m for m in MODES if not (base == "none" and m[1])]
    mode_order = [modes[i] for i in order_rng.permutation(len(modes))]
    out["retrieve_mode_order"] = ">".join(m[0] for m in mode_order)
    for label, verify, nocache in mode_order:
        order = [names[i] for i in order_rng.permutation(len(names))]
        with Meter() as m:
            total = sum(len(get(n, verify, nocache)) for n in order)
        assert total == logical
        out[f"retrieve_{label}_wall_s"], out[f"retrieve_{label}_cpu_s"] = m.wall, m.cpu

    for label, verify, nocache in [modes[i] for i in order_rng.permutation(len(modes))]:
        lat = []
        for n, off in picks:
            t0 = time.perf_counter_ns()
            got = s.read_range(n, off, rlen, nocache=nocache) if base == "none" else s.read_range(P, "bench", n, off, rlen, verify=verify, nocache=nocache)
            lat.append(time.perf_counter_ns() - t0)
            assert len(got) == min(rlen, sizes[n] - off)
        out[f"range_{label}_p50_us"], out[f"range_{label}_p99_us"] = pct(lat, 50) / 1e3, pct(lat, 99) / 1e3

    if base == "cas":
        from casx.hashing import ALGO_NAMES

        touched = 0
        for n, off in picks:
            _, a_, mraw, _ = s._row(P, "bench", n, None)
            man = s._load_manifest("", ALGO_NAMES[a_], mraw.hex(), False)
            pos = 0
            for d, ln in man.chunks:
                if pos < off + rlen and pos + ln > off:
                    touched += ln
                pos += ln
        out["range_chunk_bytes_touched_per_request"] = touched / len(picks)
        with Meter() as m:
            sc = s.scrub()
        assert sc["bad"] == []
        out["scrub_wall_s"], out["scrub_bytes"] = m.wall, sc["bytes"]
        s.close()
    else:
        out["range_chunk_bytes_touched_per_request"] = float(sum(min(rlen, sizes[n] - off) for n, off in picks)) / len(picks)
    out["peak_rss_total_bytes"] = rss()
    out["loadavg_1m_end"] = os.getloadavg()[0]
    out["loadavg_1m_start"] = load0
    out["ncpu"] = os.cpu_count()
    print(json.dumps(out))


if __name__ == "__main__":
    main()
