"""Simulated storage failures and recovery, verified after every case. Local files only; all data synthetic.

Cases (each for both layouts and every seed in bench/concurrency_workload.json):
  kill      a child process ingesting one object is terminated with os._exit at a named point: half-written object or
            record, before/after fsync, before/after rename (file layout), before/after the pack fsync, inside the SQLite
            transaction before COMMIT, after COMMIT
  truncate  committed data cut short: a pack file truncated inside the last record's payload or header or at its start,
            the manifest pack truncated, an uncommitted pack tail cut; file layout: a chunk file halved or emptied,
            a manifest file halved
  torn_wal  committed but unchecked-pointed SQLite WAL frames lost (WAL truncated after its header, at half, inside the last
            frame) or corrupted (one byte of the last frame flipped); control with the WAL intact
  conc_kill four writer processes sharing the store, all terminated with SIGKILL a fixed delay after every worker has opened
            the store

After each case the coordinator reopens the store, classifies every expected asset (exact bytes, detected error, silent
wrong bytes, absent), checks every visible asset's manifest against its digest, times recover() and scrub(), checks
that recovery left no temp files, orphan files or unlocated pack tails, re-ingests the interrupted object and scrubs
again. These are process-termination and file-damage simulations; they do not test power loss or device behaviour.
Outputs results/raw/fail_cases.csv and fail_summary.json.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

import common
from casx import CasService, ChunkerSpec, Principal
from casx.hashing import ALGO_NAMES
from casx.manifest import parse_manifest
from casx.pack import HEADER
from failure_child import loop_object, loop_tenant

WORKLOAD = json.loads((Path(__file__).parent / "concurrency_workload.json").read_text())
FW = WORKLOAD["failures"]
SPEC = ChunkerSpec("cdcm", 8192)
CHILD = str(Path(__file__).parent / "failure_child.py")
WORK = common.DATA / "failure_work"


def svc(root, layout) -> CasService:
    return CasService(root, SPEC, layout=layout, durable=FW["durable"], shared=True)


def objects(seed: int) -> list:
    pp = FW["prepopulate"]
    rng = np.random.default_rng([seed, 1])
    pool = [rng.bytes(pp["object_bytes"]) for _ in range(pp["objects_per_tenant"])]
    out = []
    cut = int(pp["object_bytes"] * pp["shared_fraction"])
    for t in pp["tenants"]:
        for j in range(pp["objects_per_tenant"]):
            out.append((t, f"base/{j}", pool[j][:cut] + rng.bytes(pp["object_bytes"] - cut)))
    return out


def prepopulate(root: Path, layout: str, seed: int) -> list:
    s = svc(root, layout)
    exp = []
    for t, n, d in objects(seed):
        s.ingest(Principal("owner", t), n, d)
        exp.append((t, n, hashlib.sha256(d).hexdigest()))
    s.close()
    return exp


def victim(seed: int) -> bytes:
    return np.random.default_rng([seed, 2]).bytes(FW["victim_bytes"])


def classify(s: CasService, expected: list) -> dict:
    c = {"exact": 0, "detected": 0, "silent_wrong": 0, "absent": 0}
    for t, n, sha in expected:
        if s.db.execute("SELECT 1 FROM assets WHERE tenant=? AND name=?", (t, n)).fetchone() is None:
            c["absent"] += 1
            continue
        try:
            out = s.get(Principal("owner", t), t, n)
        except Exception:
            c["detected"] += 1
            continue
        c["exact" if hashlib.sha256(out).hexdigest() == sha else "silent_wrong"] += 1
    return c


def manifests_ok(s: CasService) -> tuple[int, int]:
    ok = bad = 0
    for tenant, a, md in s.db.execute("SELECT tenant, algo, manifest FROM assets").fetchall():
        try:
            raw = s.store.read("manifests", s._scope(tenant), ALGO_NAMES[a], md.hex(), verify=False)
            parse_manifest(raw, expected_digest=md.hex())
            ok += 1
        except Exception:
            bad += 1
    return ok, bad


def leftovers(s: CasService) -> int:
    """Temp files, unindexed object files (file layout) or bytes past the last located record (pack layout)."""
    if s.layout == "file":
        live_c = {(r[0], ALGO_NAMES[r[1]], r[2].hex()) for r in s.db.execute("SELECT scope,algo,digest FROM chunks")}
        live_m = {(s._scope(r[0]), ALGO_NAMES[r[1]], r[2].hex()) for r in s.db.execute("SELECT tenant,algo,manifest FROM assets")}
        n = len(list((s.store.root / "tmp").iterdir()))
        n += sum((sc, al, h) not in live_c for sc, al, h, _ in s.store.iter_objects("chunks"))
        n += sum((sc, al, h) not in live_m for sc, al, h, _ in s.store.iter_objects("manifests"))
        return n
    ends = {(k, sc, n): e for k, sc, n, e in s.db.execute("SELECT kind, scope, pack, MAX(offset+length) FROM pack_loc GROUP BY kind, scope, pack")}
    return sum(max(0, p.stat().st_size - ends.get((kd, sc, n), 0)) for kd, sc, n, p in s.store.pack_files())


def check(root: Path, layout: str, expected: list, extra: list, vname: str | None, vdata: bytes | None) -> dict:
    """expected: assets committed before the case; extra: assets that may or may not have committed (sha known)."""
    s = svc(root, layout)
    pre = classify(s, expected)
    pre_x = classify(s, extra)
    t0 = time.perf_counter()
    rec = s.recover()
    rec_s = time.perf_counter() - t0
    t0 = time.perf_counter()
    sc = s.scrub()
    scrub_s = time.perf_counter() - t0
    t0 = time.perf_counter()
    post = classify(s, expected)
    post_x = classify(s, extra)
    verify_s = time.perf_counter() - t0
    mok, mbad = manifests_ok(s)
    left = leftovers(s)
    reingest_ok = ""
    if vname is not None:
        t, n = vname
        nn = n if s.db.execute("SELECT 1 FROM assets WHERE tenant=? AND name=?", (t, n)).fetchone() is None else n + ".again"
        s.ingest(Principal("owner", t), nn, vdata)
        try:
            reingest_ok = int(s.get(Principal("owner", t), t, nn) == vdata)
        except Exception:
            reingest_ok = 0
    final_bad = len(s.scrub()["bad"])
    s.close()
    out = {f"pre_{k}": v for k, v in pre.items()}
    out.update({f"post_{k}": v for k, v in post.items()})
    out.update({f"extra_pre_{k}": v for k, v in pre_x.items()})
    out.update({f"extra_post_{k}": v for k, v in post_x.items()})
    out.update(recover_s=rec_s, scrub_s=scrub_s, verify_s=verify_s, scrub_bad=len(sc["bad"]), manifests_ok=mok, manifests_bad=mbad, leftovers_after_recover=left,
               orphans_removed=rec.get("orphans_removed", 0), tmp_removed=rec.get("tmp_removed", 0), tail_truncated=rec.get("tail_bytes_truncated", 0),
               dead_bytes=rec.get("dead_bytes", 0), reingest_ok=reingest_ok, final_scrub_bad=final_bad)
    return out


def n_writes(layout: str, seed: int, root: Path) -> int:
    """Store writes the victim ingest performs (new chunk objects plus the manifest), counted on a copy of the store."""
    cp = root.parent / "count"
    if cp.exists():
        shutil.rmtree(cp)
    shutil.copytree(root, cp)
    hits = []
    s = CasService(cp, SPEC, layout=layout, durable=False, shared=True,
                   fault=lambda p, i: hits.append(i) if p in ("blob_after_rename", "pack_after_record") else None)
    s.ingest(Principal("owner", "ta"), "victim", victim(seed))
    s.close()
    shutil.rmtree(cp)
    return len(hits)


def kill_points(layout: str, nw: int) -> list:
    mid, last = nw // 2, nw - 1
    if layout == "file":
        pts = [("blob_mid_write", 0), ("blob_mid_write", mid), ("blob_before_fsync", 0), ("blob_after_fsync", mid), ("blob_after_rename", mid),
               ("blob_mid_write", last), ("blob_after_rename", last)]
    else:
        pts = [("pack_mid_record", 0), ("pack_mid_record", mid), ("pack_after_record", mid), ("pack_mid_record", last), ("pack_after_record", last),
               ("pack_before_fsync", 0), ("pack_after_fsync", 0)]
    return pts + [("in_commit", 0), ("after_commit", 0)]


def child_ingest(root: Path, layout: str, point: str, idx: int, datafile: Path) -> int:
    return subprocess.run([sys.executable, CHILD, "ingest", str(root), layout, "1" if FW["durable"] else "0", point, str(idx), "ta", "victim", str(datafile)],
                          capture_output=True).returncode


def fresh(layout: str, seed: int) -> tuple[Path, list]:
    root = WORK / "store"
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True)
    return root, prepopulate(root, layout, seed)


def case_kill(layout: str, seed: int) -> list:
    rows = []
    root, exp = fresh(layout, seed)
    nw = n_writes(layout, seed, root)
    vd = victim(seed)
    vf = WORK / "victim.bin"
    vf.write_bytes(vd)
    vsha = hashlib.sha256(vd).hexdigest()
    for point, idx in kill_points(layout, nw):
        root, exp = fresh(layout, seed)
        rc = child_ingest(root, layout, point, idx, vf)
        r = check(root, layout, exp, [("ta", "victim", vsha)], ("ta", "victim"), vd)
        expect = "victim_committed" if point == "after_commit" else "victim_absent"
        ok = (r["post_exact"] == len(exp) and r["post_silent_wrong"] == 0 and r["leftovers_after_recover"] == 0 and r["manifests_bad"] == 0
              and r["final_scrub_bad"] == 0 and r["reingest_ok"] == 1
              and (r["extra_post_exact"] == 1 if expect == "victim_committed" else r["extra_post_absent"] == 1))
        rows.append({"family": "kill", "case": f"{point}#{'0' if idx == 0 else ('last' if idx == nw - 1 else 'mid')}", "point": point, "idx": idx,
                     "writes": nw, "exit_code": rc, "expected": expect, "as_expected": int(ok), **r})
    return rows


def last_record(s: CasService, kind: str):
    k = {"chunks": 1, "manifests": 2}[kind]
    return s.db.execute("SELECT scope, pack, offset, length FROM pack_loc WHERE kind=? ORDER BY pack DESC, offset DESC LIMIT 1", (k,)).fetchone()


def case_truncate(layout: str, seed: int) -> list:
    rows = []
    vd = victim(seed)
    vsha = hashlib.sha256(vd).hexdigest()
    variants = ["cut_payload", "cut_header", "cut_record", "cut_manifest", "cut_dead_tail"] if layout == "pack" else \
        ["halve_chunk_file", "empty_chunk_file", "halve_manifest_file"]
    for v in variants:
        root, exp = fresh(layout, seed)
        s = svc(root, layout)
        vf = WORK / "victim.bin"
        vf.write_bytes(vd)
        expect = "detected_loss"
        if v == "cut_dead_tail":
            s.close()
            nw = n_writes(layout, seed, root)
            child_ingest(root, layout, "pack_mid_record", nw // 2, vf)
            s = svc(root, layout)
            sc, n, off, ln = last_record(s, "chunks")
            p = s.store.pack_path(1, sc, n)
            s.close()
            size = p.stat().st_size
            end = off + ln
            with open(p, "r+b") as f:
                f.truncate(end + (size - end) // 2)
            expect = "victim_absent"
        else:
            s.ingest(Principal("owner", "ta"), "victim", vd)
            if layout == "pack":
                kind = "manifests" if v == "cut_manifest" else "chunks"
                sc, n, off, ln = last_record(s, kind)
                p = s.store.pack_path(1 if kind == "chunks" else 2, sc, n)
                cut = {"cut_payload": off + ln // 2, "cut_header": off - HEADER.size // 2, "cut_record": off - HEADER.size, "cut_manifest": off + ln // 2}[v]
                s.close()
                with open(p, "r+b") as f:
                    f.truncate(cut)
            else:
                _, a, md, _ = s._row(Principal("owner", "ta"), "ta", "victim", None)
                man = s._load_manifest("", "sha256", md.hex(), True)
                if v == "halve_manifest_file":
                    p = s.store._path("manifests", "", "sha256", md.hex())
                else:
                    p = s.store._path("chunks", "", "sha256", man.chunks[len(man.chunks) // 2][0])
                s.close()
                b = p.read_bytes()
                p.write_bytes(b"" if v == "empty_chunk_file" else b[: len(b) // 2])
        r = check(root, layout, exp, [("ta", "victim", vsha)], None, None)
        if expect == "detected_loss":
            ok = r["post_exact"] == len(exp) and r["post_silent_wrong"] == 0 and r["extra_post_detected"] == 1 and r["scrub_bad"] >= 1 \
                and r["extra_post_silent_wrong"] == 0
        else:
            ok = r["post_exact"] == len(exp) and r["extra_post_absent"] == 1 and r["leftovers_after_recover"] == 0 and r["final_scrub_bad"] == 0
        rows.append({"family": "truncate", "case": v, "point": "", "idx": "", "writes": "", "exit_code": "", "expected": expect, "as_expected": int(ok), **r})
    return rows


def case_torn_wal(layout: str, seed: int) -> list:
    rows = []
    n_late, nbytes = 6, 65536
    rng = np.random.default_rng(seed + 500)
    late = [hashlib.sha256(rng.bytes(nbytes)).hexdigest() for _ in range(n_late)]
    for v in ("wal_intact", "wal_header_only", "wal_half", "wal_last_frame_half", "wal_flip_last_frame"):
        root, exp = fresh(layout, seed)
        out = subprocess.run([sys.executable, CHILD, "nocheckpoint", str(root), layout, "1" if FW["durable"] else "0", "tb", "late", str(n_late), str(seed + 500),
                              str(nbytes)], capture_output=True, text=True)
        acked = len(out.stdout.split())
        wal = root / "catalog.sqlite-wal"
        size = wal.stat().st_size
        page = 4096 + 24
        if v == "wal_header_only":
            os.truncate(wal, 32)
        elif v == "wal_half":
            os.truncate(wal, 32 + ((size - 32) // page // 2) * page + page // 2)
        elif v == "wal_last_frame_half":
            os.truncate(wal, size - page // 2)
        elif v == "wal_flip_last_frame":
            with open(wal, "r+b") as f:
                f.seek(size - page // 2)
                b = f.read(1)
                f.seek(size - page // 2)
                f.write(bytes([b[0] ^ 0xFF]))
        extra = [("tb", f"late{i}", late[i]) for i in range(n_late)]
        r = check(root, layout, exp, extra, None, None)
        s = svc(root, layout)
        present = [s.db.execute("SELECT 1 FROM assets WHERE tenant='tb' AND name=?", (f"late{i}",)).fetchone() is not None for i in range(n_late)]
        s.close()
        k = sum(present)
        prefix = int(present == [True] * k + [False] * (n_late - k))
        ok = r["post_exact"] == len(exp) and r["extra_post_silent_wrong"] == 0 and r["extra_post_detected"] == 0 and prefix and \
            r["leftovers_after_recover"] == 0 and r["final_scrub_bad"] == 0 and (k == n_late if v == "wal_intact" else True)
        rows.append({"family": "torn_wal", "case": v, "point": "", "idx": "", "writes": n_late, "exit_code": out.returncode,
                     "expected": "committed_prefix_survives", "as_expected": int(ok), "wal_bytes": size, "late_acked": acked, "late_surviving": k,
                     "late_prefix": prefix, **r})
    return rows


def case_conc_kill(layout: str, seed: int) -> list:
    rows = []
    ck = FW["concurrent_kill"]
    nbytes = 131072
    for d in ck["delays_s"]:
        root, exp = fresh(layout, seed)
        procs = [subprocess.Popen([sys.executable, CHILD, "loop", str(root), layout, "1" if FW["durable"] else "0", str(w), str(seed), str(nbytes)],
                                  stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True) for w in range(ck["writers"])]
        for p in procs:
            if p.stdout.readline().strip() != "ready":
                raise RuntimeError("loop worker did not start")
        time.sleep(d)
        for p in procs:
            p.send_signal(signal.SIGKILL)
        acked = 0
        for p in procs:
            outp, _ = p.communicate()
            acked += len(outp.split())
        s = svc(root, layout)
        names = [r[0] for r in s.db.execute("SELECT name FROM assets WHERE name LIKE 'w%'").fetchall()]
        s.close()
        extra = []
        for nm in names:
            w, i = (int(x) for x in nm[1:].split("_"))
            extra.append((loop_tenant(w), nm, hashlib.sha256(loop_object(seed, w, i, nbytes)).hexdigest()))
        r = check(root, layout, exp, extra, None, None)
        ok = r["post_exact"] == len(exp) and r["extra_post_exact"] == len(extra) and len(extra) >= acked and r["leftovers_after_recover"] == 0 \
            and r["final_scrub_bad"] == 0 and r["manifests_bad"] == 0
        rows.append({"family": "conc_kill", "case": f"kill_after_{d}s", "point": "", "idx": "", "writes": ck["writers"], "exit_code": -9,
                     "expected": "committed_survive", "as_expected": int(ok), "late_acked": acked, "late_surviving": len(extra), **r})
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--quick", action="store_true")
    ap.add_argument("--allow-loaded", action="store_true")
    ap.add_argument("--wait-quiet-min", type=float, default=WORKLOAD["exclusion"]["gate_wait_min_per_unit"])
    a = ap.parse_args()
    import run_concurrency as rc

    seeds = FW["seeds"][:1] if a.quick else FW["seeds"]
    prov0 = {k: v for k, v in common.provenance().items() if k != "code_changed_paths"}
    rows, units = [], []
    for seed in seeds:
        for layout in ("file", "pack"):
            load0 = rc.gate(a.allow_loaded or a.quick, a.wait_quiet_min, "failure unit")
            t0 = time.time()
            got = case_kill(layout, seed) + case_truncate(layout, seed) + case_torn_wal(layout, seed) + case_conc_kill(layout, seed)
            load1 = os.getloadavg()[0]
            valid = int(max(load0, load1) <= rc.limit())
            for g in got:
                g.update(seed=seed, layout=layout, valid=valid, load1m_unit_start=load0, load1m_unit_end=load1)
            rows += got
            units.append({"seed": seed, "layout": layout, "cases": len(got), "as_expected": sum(g["as_expected"] for g in got), "valid": valid,
                          "load1m_start": load0, "load1m_end": load1, "elapsed_s": time.time() - t0})
            print(f"failures seed={seed} {layout}: {units[-1]['as_expected']}/{len(got)} as expected, load {load0:.1f}->{load1:.1f}", file=sys.stderr, flush=True)
    keys = []
    for r in rows:
        keys += [k for k in r if k not in keys]
    p = common.RAW / "fail_cases.csv"
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=keys)
        w.writeheader()
        w.writerows(rows)
    shutil.rmtree(WORK, ignore_errors=True)
    common.dump_json(common.RAW / "fail_summary.json", {
        "mode": "quick" if a.quick else "full", "units": units, "cases": len(rows), "as_expected": sum(r["as_expected"] for r in rows),
        "silent_wrong_total": sum(int(r["post_silent_wrong"]) + int(r["extra_post_silent_wrong"]) for r in rows),
        "workload_sha256": hashlib.sha256((Path(__file__).parent / "concurrency_workload.json").read_bytes()).hexdigest(),
        "provenance_start": prov0, "provenance_end": {k: v for k, v in common.provenance().items() if k != "code_changed_paths"}})


if __name__ == "__main__":
    main()
