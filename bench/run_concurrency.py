"""Local multi-process concurrency benchmark on one shared host: several tenants ingesting, deduplicating and retrieving
through one store at once, and cross-tenant leakage probes under that contention.

  throughput  W writer processes ingest four tenants' objects (phase "ingest"), then W writers ingest new versions while
              R reader processes retrieve and verify earlier objects (phase "mixed"), then W readers retrieve only
              (phase "readonly"); afterwards the coordinator times recovery, scrub and a full verification.
  leakage     the presence-probe design of run_security.py with B background tenant processes writing and reading the
              same store during the probes.

Workload, levels and the exclusion rule come from bench/concurrency_workload.json. All data are synthetic.
Outputs results/raw/conc_*.csv and conc_summary.json.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import multiprocessing as mp
import os
import shutil
import sqlite3
import sys
import threading
import time
from pathlib import Path

import numpy as np

import common
import conc_workers as cw
from casx import Principal
from casx.datagen import build_corpus

WORKLOAD = json.loads((Path(__file__).parent / "concurrency_workload.json").read_text())
CTX = mp.get_context("spawn")
WORK = common.DATA / "concurrency_work"


def limit() -> float:
    return WORKLOAD["exclusion"]["load_limit_per_core"] * (os.cpu_count() or 1)


def append_csv(name: str, rows: list[dict]) -> None:
    if not rows:
        return
    p = common.RAW / name
    p.parent.mkdir(parents=True, exist_ok=True)
    new = not p.exists()
    with open(p, "a", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        if new:
            w.writeheader()
        w.writerows(rows)


def reset(names: list[str]) -> None:
    for n in names:
        (common.RAW / n).unlink(missing_ok=True)


def gate(allow_loaded: bool, wait_min: float, what: str) -> float:
    """Wait for the load gate. If the wait expires the unit still runs, and the exclusion rule then marks it invalid."""
    deadline = time.time() + 60 * wait_min
    while True:
        load = os.getloadavg()[0]
        if allow_loaded or load <= limit() or time.time() > deadline:
            if load > limit() and not allow_loaded:
                print(f"gate wait expired for {what} at load {load:.1f}; running, unit will be invalid", file=sys.stderr, flush=True)
            return load
        time.sleep(30)


def store_cfg(layout: str, extra: dict | None = None) -> dict:
    st = WORKLOAD["store"]
    cfg = {"chunker": st["chunker"], "manifest_format": st["manifest_format"], "durable": st["durable"], "dedup_scope": st["dedup_scope"],
           "layout": layout, "pack_bytes": st["pack_bytes"]}
    cfg.update(extra or {})
    return cfg


def build_objects(scale: float, quick: bool) -> dict:
    """Two phases of objects per tenant: one corpus shared by every tenant (identical bytes) and one private corpus."""
    tw = WORKLOAD["throughput"]
    out_dir = WORK / "objects"
    if out_dir.exists():
        shutil.rmtree(out_dir)
    phases = {}
    for phase, sseed, pbase in (("ingest", tw["shared_seed_ingest"], tw["private_seed_base_ingest"]),
                                ("mixed", tw["shared_seed_mixed"], tw["private_seed_base_mixed"])):
        shared = build_corpus(out_dir / f"{phase}_shared", sseed, scale=scale)
        ops = []
        priv = {}
        for k, t in enumerate(tw["tenants"]):
            priv[t] = build_corpus(out_dir / f"{phase}_{t}", pbase + k, scale=scale)
        nfiles = len(shared["files"])
        for i in range(nfiles):
            for t in tw["tenants"]:
                f = shared["files"][i]
                ops.append((t, f"{phase}/shared/{f['name']}", str(out_dir / f"{phase}_shared" / f["file"]), f["sha256"], f["size"]))
                g = priv[t]["files"][i]
                ops.append((t, f"{phase}/private/{g['name']}", str(out_dir / f"{phase}_{t}" / g["file"]), g["sha256"], g["size"]))
        phases[phase] = ops
    return phases


def catalog_bytes(root: Path) -> int:
    return sum(f.stat().st_size for f in root.glob("catalog.sqlite*") if f.is_file())


def monitor(root: Path, interval: float, stop: threading.Event, out: list, meta: dict) -> None:
    db = None
    t0 = time.time()
    while not stop.is_set():
        try:
            if db is None and (root / "catalog.sqlite").exists():
                db = sqlite3.connect(f"file:{root / 'catalog.sqlite'}?mode=ro", uri=True, timeout=5)
            if db is not None:
                na, lb = db.execute("SELECT COUNT(*), COALESCE(SUM(size),0) FROM assets").fetchone()
                nc, ub = db.execute("SELECT COUNT(*), COALESCE(SUM(size),0) FROM chunks").fetchone()
                out.append({**meta, "t_s": time.time() - t0, "assets": na, "logical_bytes": lb, "unique_chunks": nc, "unique_chunk_bytes": ub,
                            "catalog_file_bytes": catalog_bytes(root), "load1m": os.getloadavg()[0]})
        except sqlite3.Error:
            pass
        stop.wait(interval)
    if db is not None:
        db.close()


def run_procs(procs: list, start, out_q, n_expect: int) -> list:
    for p in procs:
        p.start()
    time.sleep(0.3)
    t0 = time.perf_counter()
    start.set()
    got = [out_q.get() for _ in range(n_expect)]
    wall = time.perf_counter() - t0
    for p in procs:
        p.join()
    bad = [p.exitcode for p in procs if p.exitcode != 0]
    if bad:
        raise RuntimeError(f"worker exit codes {bad}")
    return got, wall


def phase_writers(root, cfg, ops, W, readers=0, read_plan=None, n_reads=0):
    """Run W writers on `ops` (partitioned round-robin) and optionally R readers until the writers finish."""
    start, stop, q = CTX.Event(), CTX.Event(), CTX.Queue()
    wprocs = [CTX.Process(target=cw.writer, args=(str(root), cfg, [o[:3] for o in ops[j::W]], j, start, q)) for j in range(W)]
    rq = CTX.Queue()
    rprocs = [CTX.Process(target=cw.reader, args=(str(root), cfg, read_plan, 100 + j, n_reads, start, stop, rq)) for j in range(readers)]
    for p in wprocs + rprocs:
        p.start()
    time.sleep(0.3)
    t0 = time.perf_counter()
    start.set()
    wrows = [r for _ in range(W) for r in q.get()]
    wall = time.perf_counter() - t0
    stop.set()
    rrows = [r for _ in range(readers) for r in rq.get()]
    for p in wprocs + rprocs:
        p.join()
    bad = [p.exitcode for p in wprocs + rprocs if p.exitcode != 0]
    if bad:
        raise RuntimeError(f"worker exit codes {bad}")
    return wrows, rrows, wall


def phase_readers(root, cfg, plan, R, n_reads):
    start, stop, q = CTX.Event(), CTX.Event(), CTX.Queue()
    procs = [CTX.Process(target=cw.reader, args=(str(root), cfg, plan, 200 + j, n_reads, start, stop, q)) for j in range(R)]
    got, wall = run_procs(procs, start, q, R)
    return [r for g in got for r in g], wall


def verify_all(s, expected: list) -> dict:
    ok = bad = err = 0
    t0 = time.perf_counter()
    for t, n, sha in expected:
        try:
            out = s.get(Principal("owner", t), t, n)
            if hashlib.sha256(out).hexdigest() == sha:
                ok += 1
            else:
                bad += 1
        except Exception:
            err += 1
    return {"verify_s": time.perf_counter() - t0, "verify_ok": ok, "verify_wrong_bytes": bad, "verify_errors": err}


def throughput(a) -> None:
    tw = WORKLOAD["throughput"]
    q = a.quick
    scale = 0.05 if q else tw["corpus_scale"]
    writers = [1, 2] if q else tw["writers"]
    readers = [0, 2] if q else tw["mixed_readers"]
    repeats = 1 if q else tw["repeats"]
    n_read = 10 if q else tw["reads_per_reader_readonly"]
    layouts = tw["layouts"]
    reset(["conc_trials.csv", "conc_ops.csv", "conc_index_growth.csv"])
    phases = build_objects(scale, q)
    logical = {ph: sum(o[4] for o in ops) for ph, ops in phases.items()}
    rng = np.random.default_rng(tw["plan_seed"])
    plan = []
    for rep in range(repeats):
        cells = [(lay, W, R) for lay in layouts for W in writers for R in readers]
        plan += [(rep, *cells[i]) for i in rng.permutation(len(cells))]
    root = WORK / "store"
    loads = []
    for idx, (rep, lay, W, R) in enumerate(plan, 1):
        load0 = gate(a.allow_loaded or q, a.wait_quiet_min, "concurrency trial")
        if root.exists():
            shutil.rmtree(root)
        root.mkdir(parents=True)
        cfg = store_cfg(lay)
        meta = {"plan_index": idx, "repeat": rep, "layout": lay, "writers": W, "mixed_readers": R}
        samples: list = []
        mstop = threading.Event()
        mon = threading.Thread(target=monitor, args=(root, tw["monitor_interval_s"], mstop, samples, meta), daemon=True)
        mon.start()
        t_trial = time.time()
        w1, _, wall1 = phase_writers(root, cfg, phases["ingest"], W)
        load_mid1 = os.getloadavg()[0]
        plan_a = [(o[0], o[1], o[3]) for o in phases["ingest"]]
        w2, r2, wall2 = phase_writers(root, cfg, phases["mixed"], W, readers=R, read_plan=plan_a)
        load_mid2 = os.getloadavg()[0]
        plan_all = plan_a + [(o[0], o[1], o[3]) for o in phases["mixed"]]
        r3, wall3 = phase_readers(root, cfg, plan_all, W, n_read)
        mstop.set()
        mon.join()
        s = cw.open_service(str(root), cfg)
        st0 = s.stats()
        t0 = time.perf_counter()
        rec = s.recover()
        rec_s = time.perf_counter() - t0
        t0 = time.perf_counter()
        sc = s.scrub()
        scrub_s = time.perf_counter() - t0
        ver = verify_all(s, plan_all)
        st = s.stats()
        dup_assets = s.db.execute("SELECT COUNT(*) FROM (SELECT tenant,name FROM assets GROUP BY tenant,name HAVING COUNT(*)>1)").fetchone()[0]
        uniq_bytes = s.db.execute("SELECT COALESCE(SUM(size),0) FROM chunks").fetchone()[0]
        s.close()
        load1 = os.getloadavg()[0]
        loads += [load0, load1]
        valid = int(max(load0, load1) <= limit())
        for rows, ph in ((w1, "ingest"), (w2, "mixed"), (r2, "mixed"), (r3, "readonly")):
            for r in rows:
                r.update(meta, phase=ph, t_rel_s=r["t_wall"] - t_trial, valid=valid)
                r.pop("t_wall")
        append_csv("conc_ops.csv", w1 + w2 + r2 + r3)
        for smp in samples:
            smp["valid"] = valid
        append_csv("conc_index_growth.csv", samples)
        row = {**meta, "valid": valid, "load1m_start": load0, "load1m_after_ingest": load_mid1, "load1m_after_mixed": load_mid2, "load1m_end": load1,
               "ncpu": os.cpu_count(), "logical_ingest_bytes": logical["ingest"], "logical_mixed_bytes": logical["mixed"],
               "ingest_ops": len(w1), "ingest_wall_s": wall1, "mixed_write_ops": len(w2), "mixed_wall_s": wall2, "mixed_read_ops": len(r2),
               "readonly_ops": len(r3), "readonly_wall_s": wall3, "readonly_bytes": sum(r["bytes"] for r in r3),
               "read_failures": sum(1 - r["ok"] for r in r2 + r3), "logical_bytes": st["logical_bytes"], "unique_chunk_bytes": uniq_bytes,
               "unique_chunks": st["unique_chunks"], "chunk_bytes": st0["chunk_bytes"], "chunk_alloc_bytes": st0["chunk_alloc_bytes"],
               "manifest_bytes": st0["manifest_bytes"], "manifest_alloc_bytes": st0["manifest_alloc_bytes"], "index_bytes": st["index_bytes"],
               "db_file_bytes": st["db_file_bytes"], "db_alloc_bytes": st["db_alloc_bytes"], "chunk_bytes_after_recover": st["chunk_bytes"],
               "recover_s": rec_s, "recover_dead_records": rec.get("dead_records", 0), "recover_dead_bytes": rec.get("dead_bytes", 0),
               "recover_tail_truncated": rec.get("tail_bytes_truncated", 0), "recover_orphans": rec.get("orphans_removed", 0),
               "scrub_s": scrub_s, "scrub_checked": sc["checked"], "scrub_bad": len(sc["bad"]), "duplicate_versions": dup_assets, **ver}
        append_csv("conc_trials.csv", [row])
        print(f"[{idx}/{len(plan)}] {lay} W={W} R={R} rep={rep} ingest {logical['ingest'] / 2**20 / wall1:.1f} MiB/s load {load0:.1f}->{load1:.1f} valid={valid}",
              file=sys.stderr, flush=True)
    shutil.rmtree(root, ignore_errors=True)
    return {"trials": len(plan), "load_min": min(loads), "load_max": max(loads), "logical_bytes_per_phase": logical, "scale": scale}


def leakage(a) -> dict:
    lw = WORKLOAD["leakage"]
    q = a.quick
    runs = 2 if q else lw["runs"]
    sizes = [65536] if q else lw["sizes"]
    n_per = 4 if q else lw["probes_per_class"]
    bgs = [0, 2] if q else lw["background_workers"]
    reset(["conc_leakage_probes.csv", "conc_leakage_blocks.csv"])
    A, B, C = Principal("victim", "ta"), Principal("attacker", "tb"), Principal("sybil", "tc")
    cells = [(cfg, lay, nb) for cfg in lw["configs"] for lay in lw["layouts"] for nb in bgs]
    rng_plan = np.random.default_rng(lw["plan_seed"])
    root = WORK / "leak"
    loads = []
    for run in range(runs):
        for size in sizes:
            load0 = gate(a.allow_loaded or q, a.wait_quiet_min, "leakage block")
            order = [cells[i] for i in rng_plan.permutation(len(cells))]
            probes, blocks = [], []
            for ci, (cfg_name, lay, nb) in enumerate(order):
                if root.exists():
                    shutil.rmtree(root)
                cfg = store_cfg(lay, lw["configs"][cfg_name])
                s = cw.open_service(str(root), cfg)
                start, stop, bq = CTX.Event(), CTX.Event(), CTX.Queue()
                procs = [CTX.Process(target=cw.background, args=(str(root), cfg, f"bg{j}", 1000 * run + 7, lw["background_object_bytes"], start, stop, bq))
                         for j in range(nb)]
                for p in procs:
                    p.start()
                time.sleep(0.3)
                start.set()
                time.sleep(lw["background_warmup_s"] if nb else 0.0)
                rng = np.random.default_rng([run, size, 77])
                plan = [lv for lv in (0.0, 1.0) for _ in range(n_per)]
                rng.shuffle(plan)
                lb = os.getloadavg()[0]
                for i, lv in enumerate(plan):
                    base = rng.bytes(size)
                    payload = base if lv == 1.0 else rng.bytes(size)
                    s.ingest(A, f"v{i}", base)
                    t0 = time.perf_counter()
                    s.ingest(B, f"p{i}", payload)
                    t1 = time.perf_counter() - t0
                    lt1 = dict(s.last_timing)
                    t0 = time.perf_counter()
                    s.ingest(C, f"q{i}", payload)
                    t2 = time.perf_counter() - t0
                    probes.append({"config": cfg_name, "layout": lay, "background": nb, "run": run, "object_bytes": size, "cell_order": ci, "order": i,
                                   "present": int(lv == 1.0), "t_first_s": t1, "t_second_tenant_s": t2, "db_lock_s": lt1.get("db_lock_s", 0.0),
                                   "append_lock_s": lt1.get("append_lock_s", 0.0), "store_lock_s": lt1.get("store_lock_s", 0.0)})
                stop.set()
                bg = [bq.get() for _ in range(nb)]
                for p in procs:
                    p.join()
                st = s.stats()
                s.close()
                blocks.append({"config": cfg_name, "layout": lay, "background": nb, "run": run, "object_bytes": size, "cell_order": ci,
                               "bg_ingests": sum(x["ingests"] for x in bg), "bg_gets": sum(x["gets"] for x in bg), "load1m_cell_start": lb,
                               "load1m_cell_end": os.getloadavg()[0], "logical_bytes": st["logical_bytes"], "chunk_bytes": st["chunk_bytes"]})
            load1 = os.getloadavg()[0]
            loads += [load0, load1]
            valid = int(max(load0, load1) <= limit())
            for r in probes + blocks:
                r.update(valid=valid, load1m_block_start=load0, load1m_block_end=load1)
            append_csv("conc_leakage_probes.csv", probes)
            append_csv("conc_leakage_blocks.csv", blocks)
            print(f"leakage run={run} size={size} load {load0:.1f}->{load1:.1f} valid={valid}", file=sys.stderr, flush=True)
    shutil.rmtree(root, ignore_errors=True)
    return {"runs": runs, "sizes": sizes, "probes_per_class": n_per, "background_levels": bgs, "load_min": min(loads), "load_max": max(loads)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("what", nargs="+", choices=["throughput", "leakage"])
    ap.add_argument("--quick", action="store_true")
    ap.add_argument("--allow-loaded", action="store_true")
    ap.add_argument("--wait-quiet-min", type=float, default=WORKLOAD["exclusion"]["gate_wait_min_per_unit"])
    a = ap.parse_args()
    sp = common.RAW / "conc_summary.json"
    doc = json.loads(sp.read_text()) if sp.exists() else {}
    doc["workload_sha256"] = hashlib.sha256((Path(__file__).parent / "concurrency_workload.json").read_bytes()).hexdigest()
    doc["host"] = {"cpu": common.sh("sysctl", "-n", "machdep.cpu.brand_string"), "logical_cpus": os.cpu_count(),
                   "memory_bytes": common.sh("sysctl", "-n", "hw.memsize"), "platform": sys.platform, "python": sys.version.split()[0],
                   "sqlite": sqlite3.sqlite_version, "dedicated": False}
    for w in a.what:
        prov0 = {k: v for k, v in common.provenance().items() if k != "code_changed_paths"}
        t0 = time.time()
        res = throughput(a) if w == "throughput" else leakage(a)
        doc[w] = {**res, "mode": "quick" if a.quick else "full", "allow_loaded": bool(a.allow_loaded), "elapsed_s": time.time() - t0,
                  "provenance_start": prov0, "provenance_end": {k: v for k, v in common.provenance().items() if k != "code_changed_paths"}}
        common.dump_json(sp, doc)


if __name__ == "__main__":
    main()
