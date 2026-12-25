"""File-per-chunk against packed layout at the same chunker: storage, metadata, timing, integrity and leakage.

Subcommands (default: all):
  layout     every (corpus, layout, chunker, repeat) as a fresh-process trial (bench/trial.py), shuffled; writes
             results/raw/pack_layout_trials.csv (synthetic seeds) and pack_layout_real_trials.csv (extended real corpora). Byte counts are deterministic; timings carry the load at each trial
             and are diagnostic unless the trial is marked quiet (one-minute load <= 2 per logical CPU).
  model      checks that the byte model in run_dedup.py equals the pack files the service writes (pack_model_check.json)
  integrity  bit flips in payloads and record headers, interrupted ingest at every write point, process kills and
             torn records, for both layouts; writes pack_corruption.csv and pack_interrupted.csv
  leakage    the cross-tenant presence experiment of run_security.py for both layouts; writes pack_leakage_probes.csv
All data are local; no network access.
"""

import argparse
import csv
import json
import os
import random
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import numpy as np

import common
import run_dedup
from casx import CasService, ChunkerSpec, IntegrityError, Principal
from casx.datagen import build_corpus
from casx.errors import CasError, InjectedCrash
from casx.hashing import ALGO_NAMES
from casx.pack import HEADER

SUMMARY_PATH = common.RAW / "pack_summary.json"
LAYOUTS = ("file", "pack")
SYN_STRATEGIES = ["fixed-8k", "cdcm-8k", "fixed-64k", "cdcm-64k"]
REAL_CORPORA = ["real_usgs_dem", "real_usgs_lpc", "real_nist_cad_ext"]
REAL_STRATEGIES = ["fixed-8k", "cdcm-8k"]


def write_csv(name, rows):
    p = common.RAW / name
    p.parent.mkdir(parents=True, exist_ok=True)
    keys = sorted({k for r in rows for k in r})
    with open(p, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=keys)
        w.writeheader()
        w.writerows(rows)
    print("wrote", p, len(rows), file=sys.stderr)


def summary_update(key, value):
    doc = json.loads(SUMMARY_PATH.read_text()) if SUMMARY_PATH.exists() else {}
    doc[key] = value
    doc.setdefault("provenance", {})[key] = {k: v for k, v in common.provenance().items() if k != "code_changed_paths"}
    common.dump_json(SUMMARY_PATH, doc)


def exp_layout(seeds, repeats, real_repeats, allow_loaded, wait_quiet_min, part):
    deadline = time.time() + 60 * wait_quiet_min
    while True:
        quiet, load, limit = common.host_quiet()
        if quiet or allow_loaded:
            break
        if time.time() > deadline:
            print(f"host load {load:.1f} exceeds {limit:.0f} (2 per core); refusing timing run", file=sys.stderr)
            raise SystemExit(3)
        time.sleep(30)
    plan = []
    if part == "synthetic":
        plan += [(f"seed_{s}", s, r, lay, st) for s in seeds for r in range(repeats) for lay in LAYOUTS for st in SYN_STRATEGIES]
    for c in (REAL_CORPORA if part == "real" else []):
        if (common.DATA / c / "corpus.json").exists():
            plan += [(c, 0, r, lay, st) for r in range(real_repeats) for lay in LAYOUTS for st in REAL_STRATEGIES]
    random.Random(20261224).shuffle(plan)
    work = Path(tempfile.mkdtemp(prefix="casx_pack_"))
    out_csv = "pack_layout_trials.csv" if part == "synthetic" else "pack_layout_real_trials.csv"
    rows = []
    for done, (corpus, seed, rep, lay, strat) in enumerate(plan, 1):
        r = subprocess.run([sys.executable, str(Path(__file__).parent / "trial.py"), "--strategy", strat, "--corpus", str(common.DATA / corpus),
                            "--work", str(work / "w"), "--seed", str(seed), "--repeat", str(rep), "--layout", lay],
                           capture_output=True, text=True, check=True)
        row = json.loads(r.stdout.strip().splitlines()[-1])
        row.update({"corpus": corpus, "plan_index": done})
        row["quiet"] = int(max(row["loadavg_1m_start"], row["loadavg_1m_end"]) <= common.CPU_LOAD_LIMIT_PER_CORE * row["ncpu"])
        rows.append(row)
        print(f"[{done}/{len(plan)}] {corpus} {lay} {strat} rep={rep} load={row['loadavg_1m_end']:.1f}", file=sys.stderr, flush=True)
        if done % 10 == 0 or done == len(plan):
            write_csv(out_csv, rows)
    shutil.rmtree(work, ignore_errors=True)
    write_csv(out_csv, rows)
    summary_update(f"layout_{part}", {"trials": len(rows), "quiet": sum(r["quiet"] for r in rows), "finished": time.strftime("%Y-%m-%dT%H:%M:%S%z")})


def exp_model(seeds):
    """The run_dedup byte model must equal what PackStore writes (apparent and allocated bytes)."""
    P = Principal("bench", "bench")
    out = []
    for seed in seeds:
        d = common.DATA / f"seed_{seed}"
        desc = json.loads((d / "corpus.json").read_text())
        blobs = [(f, (d / f["file"]).read_bytes()) for f in desc["files"]]
        for lab in ("fixed-8k", "cdcm-8k"):
            rows = []
            run_dedup.sweep_corpus(blobs, [lab], rows)
            m = [r for r in rows if "_kind_row" not in r][0]
            with tempfile.TemporaryDirectory() as root:
                s = CasService(root, common.spec_from_label(lab), layout="pack")
                for f, data in blobs:
                    s.ingest(P, f["name"], data)
                got = {"pack_chunk_bytes": s.store.bytes_on_disk("chunks"), "pack_chunk_alloc_bytes": s.store.bytes_on_disk("chunks", True),
                       "pack_manifest_bytes": s.store.bytes_on_disk("manifests"), "pack_manifest_alloc_bytes": s.store.bytes_on_disk("manifests", True)}
                s.close()
            exact = ("pack_chunk_bytes", "pack_manifest_bytes")
            out.append({"seed": seed, "strategy": lab, **{k: [m[k], v] for k, v in got.items()}, "apparent_equal": all(m[k] == got[k] for k in exact),
                        "alloc_excess_pct": 100 * (got["pack_chunk_alloc_bytes"] / m["pack_chunk_alloc_bytes"] - 1)})
    ex = [o["alloc_excess_pct"] for o in out]
    summary_update("model_check", {"cases": len(out), "apparent_all_equal": all(o["apparent_equal"] for o in out),
                                   "alloc_excess_pct_min": min(ex), "alloc_excess_pct_max": max(ex), "rows": out})


def _flip(path: Path, pos: int, bit: int) -> bytes:
    raw = path.read_bytes()
    bad = bytearray(raw)
    bad[pos] ^= 1 << bit
    path.write_bytes(bytes(bad))
    return raw


def _locate(s, P, name):
    _, a, mraw, _ = s._row(P, "t", name, None)
    return s._load_manifest("", ALGO_NAMES[a], mraw.hex(), True)


def exp_corruption(n_trials):
    """One bit flip per trial in a random chunk's payload, and for the pack layout also in its record header.

    For a header flip, `records_unparseable_after` counts the located records that follow it in the same pack:
    a sequential header scan, which rebuilding a lost index would need, cannot get past the damaged header.
    """
    P = Principal("u", "t")
    rows = []
    for si, lab in enumerate(["fixed-8k", "cdcm-8k"]):
        for lay in LAYOUTS:
            with tempfile.TemporaryDirectory() as td, tempfile.TemporaryDirectory() as root:
                desc = build_corpus(Path(td), 4242 + si, scale=0.05)
                blobs = {f["name"]: (Path(td) / f["file"]).read_bytes() for f in desc["files"]}
                s = CasService(root, common.spec_from_label(lab), layout=lay, pack_bytes=1 << 20)
                for n, d in blobs.items():
                    s.ingest(P, n, d)
                rng = np.random.default_rng(99 + si)
                names = list(blobs)
                for region in (["payload"] if lay == "file" else ["payload", "header"]):
                    c = {"detected_on_read": 0, "silent_wrong_bytes_without_verify": 0, "detected_by_scrub": 0, "read_ok": 0, "records_unparseable_after": 0}
                    for _ in range(n_trials):
                        n = names[int(rng.integers(len(names)))]
                        man = _locate(s, P, n)
                        d, ln = man.chunks[int(rng.integers(len(man.chunks)))]
                        if lay == "file":
                            path, pos = s.store._path("chunks", "", man.algo, d), int(rng.integers(ln))
                        else:
                            k, (pk, off, _) = s.store._locate("chunks", "", man.algo, d)
                            path = s.store.pack_path(k[0], "", pk)
                            pos = off + int(rng.integers(ln)) if region == "payload" else off - HEADER.size + int(rng.integers(HEADER.size))
                            c["records_unparseable_after"] += s.db.execute(
                                "SELECT COUNT(*) FROM pack_loc WHERE kind=1 AND scope='' AND pack=? AND offset>?", (pk, off)).fetchone()[0] if region == "header" else 0
                        orig = _flip(path, pos, int(rng.integers(8)))
                        s.store.close_fds()
                        try:
                            ok = s.get(P, "t", n) == blobs[n]
                            c["read_ok"] += int(ok)
                        except IntegrityError:
                            c["detected_on_read"] += 1
                        if s.get(P, "t", n, verify=False) != blobs[n]:
                            c["silent_wrong_bytes_without_verify"] += 1
                        if s.scrub()["bad"]:
                            c["detected_by_scrub"] += 1
                        path.write_bytes(orig)
                        s.store.close_fds()
                    rows.append({"layout": lay, "strategy": lab, "region": region, "trials": n_trials, **c})
                s.close()
    write_csv("pack_corruption.csv", rows)


def _kill_child(root: str, idx: int, layout: str) -> int:
    code = (
        "import os,sys\n"
        f"sys.path.insert(0,{str(common.STUDY / 'src')!r})\n"
        "from casx import CasService, ChunkerSpec, Principal\n"
        "def fault(p,i):\n"
        f"    if p=='chunk_written' and i=={idx}: os._exit(9)\n"
        f"s=CasService({root!r}, ChunkerSpec('fixed',1024), fault=fault, layout={layout!r})\n"
        "import numpy\n"
        "s.ingest(Principal('u','t'),'x',numpy.random.default_rng(5).bytes(61440))\n"
    )
    return subprocess.run([sys.executable, "-c", code], capture_output=True).returncode


def _store_bytes(s) -> int:
    return s.store.bytes_on_disk("chunks") + s.store.bytes_on_disk("manifests")


def exp_interrupted():
    """Interrupt a 60-chunk ingest after a committed 5 KiB asset, at every write point, for both layouts."""
    P = Principal("u", "t")
    data = np.random.default_rng(5).bytes(61_440)
    keep = np.random.default_rng(6).bytes(5_000)
    points = [("chunk_written", i) for i in range(60)] + [("manifest_written", 0), ("before_commit", 0), ("in_commit", 0), ("after_commit", 0)]
    rows = []
    for lay in LAYOUTS:
        for point, idx in points:
            with tempfile.TemporaryDirectory() as root:
                s = CasService(root, ChunkerSpec("fixed", 1024), layout=lay)
                s.ingest(P, "keep", keep)
                base = _store_bytes(s)

                def fault(p, i, point=point, idx=idx):
                    if p == point and i == idx:
                        raise InjectedCrash()
                s.fault = s.store.fault = fault
                try:
                    s.ingest(P, "x", data)
                    crashed = 0
                except InjectedCrash:
                    crashed = 1
                visible = s.db.execute("SELECT COUNT(*) FROM assets WHERE name='x'").fetchone()[0]
                garbage = _store_bytes(s) - base
                s.fault = s.store.fault = None
                rec = s.recover()
                after = _store_bytes(s) - base
                if visible == 0:
                    s.ingest(P, "x", data)
                ok = s.get(P, "t", "x") == data and s.get(P, "t", "keep") == keep and not s.scrub()["bad"]
                rows.append({"layout": lay, "mode": "inject", "point": point, "idx": idx, "crashed": crashed, "asset_visible_after_crash": visible,
                             "unreferenced_bytes_after_crash": garbage if not visible else 0, "bytes_after_recover_minus_base": after,
                             "tail_bytes_truncated": rec.get("tail_bytes_truncated", ""), "orphans_removed": rec.get("orphans_removed", ""), "final_read_ok": int(ok)})
                s.close()
        for idx in [0, 1, 7, 19, 30, 41, 59]:
            with tempfile.TemporaryDirectory() as root:
                rc = _kill_child(root, idx, lay)
                s = CasService(root, ChunkerSpec("fixed", 1024), layout=lay)
                visible = s.db.execute("SELECT COUNT(*) FROM assets").fetchone()[0]
                garbage = _store_bytes(s)
                rec = s.recover()
                after = _store_bytes(s)
                s.ingest(P, "x", data)
                ok = s.get(P, "t", "x") == data and not s.scrub()["bad"]
                rows.append({"layout": lay, "mode": "os_exit", "point": "chunk_written", "idx": idx, "crashed": int(rc == 9), "asset_visible_after_crash": visible,
                             "unreferenced_bytes_after_crash": garbage, "bytes_after_recover_minus_base": after,
                             "tail_bytes_truncated": rec.get("tail_bytes_truncated", ""), "orphans_removed": rec.get("orphans_removed", ""), "final_read_ok": int(ok)})
                s.close()
    with tempfile.TemporaryDirectory() as root:
        s = CasService(root, ChunkerSpec("fixed", 1024), layout="pack")
        s.ingest(P, "keep", keep)
        _, _, n, p = next(s.store.pack_files("chunks"))
        with open(p, "ab") as f:
            f.write(HEADER.pack(b"CXR1", 1, 1, 1024, b"\0" * 32) + b"\1" * 300)
        rec = s.recover()
        s.ingest(P, "x", data)
        ok = s.get(P, "t", "x") == data and s.get(P, "t", "keep") == keep and not s.scrub()["bad"]
        rows.append({"layout": "pack", "mode": "torn_record", "point": "append", "idx": 0, "crashed": 1, "asset_visible_after_crash": 0,
                     "unreferenced_bytes_after_crash": HEADER.size + 300, "bytes_after_recover_minus_base": "", "tail_bytes_truncated": rec["tail_bytes_truncated"],
                     "orphans_removed": "", "final_read_ok": int(ok)})
        s.close()
    write_csv("pack_interrupted.csv", rows)


LEAK_CONFIGS = [
    ("global+hidden", dict(dedup_scope="global", expose_dedup_stats=False)),
    ("global+constant-work", dict(dedup_scope="global", expose_dedup_stats=False, leak_mitigation="constant_work")),
    ("tenant-scoped", dict(dedup_scope="tenant", expose_dedup_stats=False)),
]
LEVELS = (0.0, 0.25, 0.5, 0.75, 1.0)


def exp_leakage(runs, n_per, sizes):
    """Same probe design as run_security.exp_leakage; layouts alternate inside each (config, run, size) cell."""
    A, B, C = Principal("victim", "ta"), Principal("attacker", "tb"), Principal("sybil", "tc")
    probes, stor, loads = [], [], [os.getloadavg()[0]]
    for cfg, kw in LEAK_CONFIGS:
        for run in range(runs):
            for size in sizes:
                for lay in (LAYOUTS if run % 2 == 0 else LAYOUTS[::-1]):
                    with tempfile.TemporaryDirectory() as root:
                        s = CasService(root, common.spec_from_label("cdcm-8k"), layout=lay, **kw)
                        rng = np.random.default_rng([run, size, 77])
                        plan = [lv for lv in LEVELS for _ in range(n_per)]
                        rng.shuffle(plan)
                        for i, lv in enumerate(plan):
                            base = rng.bytes(size)
                            cut = int(lv * size)
                            payload = base if lv == 1.0 else base[:cut] + rng.bytes(size - cut)
                            s.ingest(A, f"v{i}", base)
                            t0 = time.perf_counter()
                            s.ingest(B, f"p{i}", payload)
                            t1 = time.perf_counter() - t0
                            t0 = time.perf_counter()
                            s.ingest(C, f"q{i}", payload)
                            t2 = time.perf_counter() - t0
                            probes.append({"layout": lay, "config": cfg, "run": run, "object_bytes": size, "order": i, "overlap": lv, "t_first_s": t1, "t_second_tenant_s": t2})
                        st = s.stats()
                        loads.append(os.getloadavg()[0])
                        stor.append({"layout": lay, "config": cfg, "run": run, "object_bytes": size, "logical_bytes": st["logical_bytes"], "chunk_bytes": st["chunk_bytes"],
                                     "chunk_alloc_bytes": st["chunk_alloc_bytes"], "chunk_payload_bytes": st.get("chunk_payload_bytes", st["chunk_bytes"]),
                                     "loadavg_1m_end": loads[-1]})
                        s.close()
    write_csv("pack_leakage_probes.csv", probes)
    write_csv("pack_leakage_storage.csv", stor)
    summary_update("leakage_load", {"min": min(loads), "median": float(np.median(loads)), "max": max(loads), "ncpu": os.cpu_count(),
                                    "runs": runs, "probes_per_level": n_per, "sizes": list(sizes)})


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("which", nargs="*", default=["model", "integrity", "leakage", "layout"])
    ap.add_argument("--quick", action="store_true")
    ap.add_argument("--allow-loaded", action="store_true")
    ap.add_argument("--wait-quiet-min", type=float, default=0.0)
    ap.add_argument("--repeats", type=int, default=1)
    ap.add_argument("--real-repeats", type=int, default=1)
    ap.add_argument("--part", choices=("synthetic", "real", "both"), default="both")
    a = ap.parse_args()
    q = a.quick
    seeds = range(1, 3 if q else 7)
    if "model" in a.which:
        exp_model(range(1, 2 if q else 7))
    if "integrity" in a.which:
        exp_corruption(30 if q else 300)
        exp_interrupted()
    if "leakage" in a.which:
        summary_update("leakage_gate", {"load_start": common.wait_quiet(a.allow_loaded or q, a.wait_quiet_min, "leakage timing")})
        exp_leakage(2 if q else 5, 4 if q else 20, (65_536,) if q else (65_536, 262_144, 1_048_576))
    if "layout" in a.which:
        for part in (("synthetic", "real") if a.part == "both" else (a.part,)):
            exp_layout(seeds, 1 if q else a.repeats, a.real_repeats, a.allow_loaded or q, a.wait_quiet_min, part)
    if not q:
        summary_update("run", {"which": a.which, "finished": time.strftime("%Y-%m-%dT%H:%M:%S%z")})


if __name__ == "__main__":
    main()
