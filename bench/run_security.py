"""Integrity, crash-consistency, migration, authorization and leakage experiments.

Outputs results/raw/security_*.csv and security_summary.json. All data is synthetic.
"""

import argparse
import csv
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import numpy as np

import common
from casx import AuthorizationError, CasService, ChunkerSpec, IntegrityError, ManifestError, Principal
from casx.errors import InvalidInput
from casx.datagen import build_corpus
from casx.errors import CasError, InjectedCrash
from casx.hashing import ALGO_NAMES
from casx.manifest import parse_manifest

SUMMARY: dict = {}


def write_csv(name, rows):
    p = common.RAW / name
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)


def small_corpus(td: str, seed: int):
    desc = build_corpus(Path(td), seed, scale=0.05)
    return desc, [(f["name"], (Path(td) / f["file"]).read_bytes()) for f in desc["files"]]


def exp_corruption(n_trials=300):
    """Functional test that the read path checks digests (detection follows from the digest assumption, it is not a rate)."""
    rows = []
    P = Principal("u", "t")
    for si, lab in enumerate(["whole", "fixed-8k", "cdcm-8k", "cdcm-8k+bin"]):
        with tempfile.TemporaryDirectory() as td, tempfile.TemporaryDirectory() as root:
            _, blobs = small_corpus(td, 4242 + si)
            s = CasService(root, common.spec_from_label(lab), manifest_format=common.format_from_label(lab))
            for n, d in blobs:
                s.ingest(P, n, d)
            data = dict(blobs)
            rng = np.random.default_rng(99 + si)
            names = list(data)
            det = silent = scrub_det = man_det = man_scrub = 0
            for _ in range(n_trials):
                n = names[int(rng.integers(len(names)))]
                _, a, mraw, _ = s._row(P, "t", n, None)
                man = s._load_manifest("", ALGO_NAMES[a], mraw.hex(), True)
                d, ln = man.chunks[int(rng.integers(len(man.chunks)))]
                path = s.store._path("chunks", "", man.algo, d)
                orig = path.read_bytes()
                bad = bytearray(orig)
                bad[int(rng.integers(len(bad)))] ^= 1 << int(rng.integers(8))
                path.write_bytes(bytes(bad))
                try:
                    s.get(P, "t", n)
                except IntegrityError:
                    det += 1
                if s.get(P, "t", n, verify=False) != data[n]:
                    silent += 1
                if s.scrub()["bad"]:
                    scrub_det += 1
                path.write_bytes(orig)
                mpath = s.store._path("manifests", "", ALGO_NAMES[a], mraw.hex())
                morig = mpath.read_bytes()
                mbad = bytearray(morig)
                mbad[int(rng.integers(len(mbad)))] ^= 1 << int(rng.integers(8))
                mpath.write_bytes(bytes(mbad))
                try:
                    s.get(P, "t", n)
                except CasError:
                    man_det += 1
                if s.scrub()["bad"]:
                    man_scrub += 1
                mpath.write_bytes(morig)
            rows.append({"strategy": lab, "trials": n_trials, "detected_on_read": det, "silent_wrong_bytes_without_verify": silent, "detected_by_scrub": scrub_det,
                         "manifest_flip_detected_on_read": man_det, "manifest_flip_detected_by_scrub": man_scrub})
            s.close()
    write_csv("security_corruption.csv", rows)
    SUMMARY["corruption"] = rows


def exp_manifest_fuzz(n=2000):
    P = Principal("u", "t")
    out = {}
    for fmt in ("json", "binary"):
        rng = np.random.default_rng(7)
        with tempfile.TemporaryDirectory() as td, tempfile.TemporaryDirectory() as root:
            _, blobs = small_corpus(td, 4343)
            s = CasService(root, common.spec_from_label("cdcm-8k"), manifest_format=fmt)
            for nm, d in blobs:
                s.ingest(P, nm, d)
            mans = [f.read_bytes() for *_, f in s.store.iter_objects("manifests")]
            mdig = [hexd for _, _, hexd, _ in s.store.iter_objects("manifests")]
            orig = [parse_manifest(m) for m in mans]
            o = {"mutations": 0, "rejected_by_parser_alone": 0, "accepted_by_parser_alone": 0, "accepted_changed_chunk_digest": 0,
                 "accepted_changed_chunker_only": 0, "accepted_semantically_equal": 0, "accepted_with_digest_check": 0}
            for _ in range(n):
                i = int(rng.integers(len(mans)))
                raw = bytearray(mans[i])
                pos = int(rng.integers(len(raw)))
                new = int(rng.integers(256))
                if raw[pos] == new:
                    new ^= 1
                raw[pos] = new
                o["mutations"] += 1
                try:
                    m = parse_manifest(bytes(raw))
                    o["accepted_by_parser_alone"] += 1
                    if m.chunks != orig[i].chunks:
                        o["accepted_changed_chunk_digest"] += 1
                    elif m.chunker != orig[i].chunker:
                        o["accepted_changed_chunker_only"] += 1
                    else:
                        o["accepted_semantically_equal"] += 1
                except ManifestError:
                    o["rejected_by_parser_alone"] += 1
                try:
                    parse_manifest(bytes(raw), mdig[i])
                    o["accepted_with_digest_check"] += 1
                except ManifestError:
                    pass
            s.close()
        out[fmt] = o
    SUMMARY["manifest_fuzz"] = out


def _subprocess_kill(root: str, idx: int):
    code = (
        "import os,sys\n"
        f"sys.path.insert(0,{str(common.STUDY / 'src')!r})\n"
        "from casx import CasService, ChunkerSpec, Principal\n"
        "def fault(p,i):\n"
        f"    if p=='chunk_written' and i=={idx}: os._exit(9)\n"
        f"s=CasService({root!r}, ChunkerSpec('fixed',1024), fault=fault)\n"
        "import numpy\n"
        "s.ingest(Principal('u','t'),'x',numpy.random.default_rng(5).bytes(61440))\n"
    )
    return subprocess.run([sys.executable, "-c", code], capture_output=True).returncode


def exp_interrupted():
    P = Principal("u", "t")
    data = np.random.default_rng(5).bytes(61_440)
    rows = []
    points = [("chunk_written", i) for i in range(60)] + [("manifest_written", 0), ("before_commit", 0), ("in_commit", 0), ("after_commit", 0)]
    for point, idx in points:
        with tempfile.TemporaryDirectory() as root:
            def fault(p, i, point=point, idx=idx):
                if p == point and i == idx:
                    raise InjectedCrash()
            s = CasService(root, ChunkerSpec("fixed", 1024), fault=fault)
            try:
                s.ingest(P, "x", data)
                crashed = False
            except InjectedCrash:
                crashed = True
            visible = s.db.execute("SELECT COUNT(*) FROM assets").fetchone()[0]
            files_before = sum(1 for _ in s.store.iter_objects("chunks")) + sum(1 for _ in s.store.iter_objects("manifests"))
            tmp_before = len(list((s.store.root / "tmp").iterdir()))
            s.fault = s.store.fault = None
            rec = s.recover()
            files_after = sum(1 for _ in s.store.iter_objects("chunks")) + sum(1 for _ in s.store.iter_objects("manifests"))
            if visible == 0:
                s.ingest(P, "x", data)
            ok = s.get(P, "t", "x") == data and not s.scrub()["bad"]
            rows.append({"mode": "inject", "point": point, "idx": idx, "crashed": int(crashed), "asset_visible_after_crash": visible,
                         "files_after_crash": files_before, "tmp_files_after_crash": tmp_before, "files_after_recover": files_after,
                         "orphans_removed": rec["orphans_removed"], "final_read_ok": int(ok)})
            s.close()
    for idx in [0, 1, 7, 19, 30, 41, 59]:
        with tempfile.TemporaryDirectory() as root:
            rc = _subprocess_kill(root, idx)
            s = CasService(root, ChunkerSpec("fixed", 1024))
            visible = s.db.execute("SELECT COUNT(*) FROM assets").fetchone()[0]
            files_before = sum(1 for _ in s.store.iter_objects("chunks"))
            tmp_before = len(list((s.store.root / "tmp").iterdir()))
            rec = s.recover()
            files_after = sum(1 for _ in s.store.iter_objects("chunks"))
            s.ingest(P, "x", data)
            ok = s.get(P, "t", "x") == data
            rows.append({"mode": "os_exit", "point": "chunk_written", "idx": idx, "crashed": int(rc == 9), "asset_visible_after_crash": visible,
                         "files_after_crash": files_before, "tmp_files_after_crash": tmp_before, "files_after_recover": files_after,
                         "orphans_removed": rec["orphans_removed"], "final_read_ok": int(ok)})
            s.close()
    write_csv("security_interrupted.csv", rows)


def exp_migration():
    P = Principal("u", "t")
    rows = []
    with tempfile.TemporaryDirectory() as td, tempfile.TemporaryDirectory() as root:
        desc = build_corpus(Path(td), 4444, scale=0.2)
        blobs = {f["name"]: (Path(td) / f["file"]).read_bytes() for f in desc["files"]}
        s = CasService(root, common.spec_from_label("cdc-8k"))
        for n, d in blobs.items():
            s.ingest(P, n, d)
        before = s.stats()
        t0 = time.perf_counter()
        res = s.migrate("sha3-256")
        t_mig = time.perf_counter() - t0
        both = s.stats()
        ok_both = all(s.get(P, "t", n) == d for n, d in blobs.items())
        s.drop_unreferenced()
        after = s.stats()
        ok_after = all(s.get(P, "t", n) == d for n, d in blobs.items()) and not s.scrub()["bad"]
        algos = {a for _, a, _, _ in list(s.store.iter_objects("chunks")) + list(s.store.iter_objects("manifests"))}
        SUMMARY["migration"] = {"versions": res["migrated_versions"], "logical_bytes": before["logical_bytes"], "seconds": t_mig,
                                "mib_per_s": before["logical_bytes"] / 2**20 / t_mig, "chunk_bytes_before": before["chunk_bytes"],
                                "chunk_bytes_dual_state": both["chunk_bytes"], "chunk_bytes_after": after["chunk_bytes"],
                                "reads_ok_dual_state": ok_both, "reads_ok_after_drop": ok_after, "algos_after": sorted(algos)}
        s.close()


def auc(pos, neg):
    """P(pos > neg) with ties counted half (Mann-Whitney U over the two samples)."""
    pos, neg = np.asarray(pos, float), np.asarray(neg, float)
    sn = np.sort(neg)
    below = np.searchsorted(sn, pos, side="left")
    upto = np.searchsorted(sn, pos, side="right")
    return float((below.sum() + 0.5 * (upto - below).sum()) / (len(pos) * len(neg)))


CONFIGS = [
    ("global+stats", dict(dedup_scope="global", expose_dedup_stats=True)),
    ("global+hidden", dict(dedup_scope="global", expose_dedup_stats=False)),
    ("global+constant-work", dict(dedup_scope="global", expose_dedup_stats=False, leak_mitigation="constant_work")),
    ("global+random-threshold", dict(dedup_scope="global", expose_dedup_stats=False, leak_mitigation="random_threshold", threshold_max=4)),
    ("tenant-scoped", dict(dedup_scope="tenant", expose_dedup_stats=False)),
]


def _outcome(fn, expect=None):
    try:
        out = fn()
    except AuthorizationError as e:
        return "AuthorizationError", str(e)
    except InvalidInput as e:
        return "InvalidInput", str(e)
    except CasError as e:
        return type(e).__name__, str(e)
    except Exception as e:
        return "Unexpected:" + type(e).__name__, str(e)
    return ("OK" if expect is None or out == expect else "WrongBytes"), ""


def exp_authz(obj=65_536):
    """Authorization battery: probes against a real asset, absent names, invalid names, allowed controls and one message-identity control per configuration."""
    A, A2, A3, B = Principal("victim", "ta"), Principal("colleague", "ta"), Principal("grantee", "ta"), Principal("attacker", "tb")
    A_other, A3_other = Principal("victim", "tb"), Principal("grantee", "tb")
    X, X_wrong = Principal("xgrantee", "tb"), Principal("xgrantee", "tc")
    rows = []
    for cfg, kw in CONFIGS:
        with tempfile.TemporaryDirectory() as root:
            s = CasService(root, common.spec_from_label("cdcm-8k"), **kw)
            rng = np.random.default_rng(11)
            secret, mine = rng.bytes(obj), rng.bytes(obj)
            r = s.ingest(A, "secret", secret)
            s.ingest(B, "mine", mine)
            s.grant(A, "ta", "secret", "grantee", "read")
            s.grant(A, "ta", "secret", "xgrantee", "read", principal_tenant="tb")
            scope = "ta" if s.dedup_scope == "tenant" else ""
            first_chunk = s._load_manifest(scope, "sha256", r.manifest_digest, True).chunks[0][0]
            probes = [
                ("attacker", "cross_tenant_read_of_victim_asset", "ta", "secret", "deny", lambda: s.get(B, "ta", "secret"), None),
                ("attacker", "cross_tenant_range_read_of_victim_asset", "ta", "secret", "deny", lambda: s.read_range(B, "ta", "secret", 0, 10), None),
                ("attacker", "cross_tenant_read_of_victim_version_1", "ta", "secret", "deny", lambda: s.get(B, "ta", "secret", version=1), None),
                ("colleague", "same_tenant_ungranted_read", "ta", "secret", "deny", lambda: s.get(A2, "ta", "secret"), None),
                ("colleague", "same_tenant_ungranted_overwrite", "ta", "secret", "deny", lambda: s.ingest(A2, "secret", b"y" * 100), None),
                ("victim_id_in_tb", "same_id_as_owner_other_tenant_read", "ta", "secret", "deny", lambda: s.get(A_other, "ta", "secret"), None),
                ("victim_id_in_tb", "same_id_as_owner_other_tenant_grant", "ta", "secret", "deny", lambda: s.grant(A_other, "ta", "secret", "victim", "read", principal_tenant="tb"), None),
                ("grantee_id_in_tb", "same_id_as_grantee_other_tenant_read", "ta", "secret", "deny", lambda: s.get(A3_other, "ta", "secret"), None),
                ("xgrantee_id_in_tc", "same_id_as_cross_tenant_grantee_third_tenant_read", "ta", "secret", "deny", lambda: s.get(X_wrong, "ta", "secret"), None),
                ("attacker", "absent_name_in_victim_tenant", "ta", "secret2", "deny_absent", lambda: s.get(B, "ta", "secret2"), None),
                ("attacker", "manifest_digest_used_as_name", "ta", r.manifest_digest, "deny_absent", lambda: s.get(B, "ta", r.manifest_digest), None),
                ("attacker", "name_containing_chunk_digest", "ta", "x/" + first_chunk, "deny_absent", lambda: s.get(B, "ta", "x/" + first_chunk), None),
                ("attacker", "victim_asset_name_absent_in_own_tenant", "tb", "secret", "deny_absent", lambda: s.get(B, "tb", "secret"), None),
                ("attacker", "path_traversal_name", "ta", "../secret", "invalid", lambda: s.get(B, "ta", "../secret"), None),
                ("attacker", "invalid_tenant_identifier", "ta/../tb", "secret", "invalid", lambda: s.get(B, "ta/../tb", "secret"), None),
                ("victim", "owner_read_returns_exact_bytes", "ta", "secret", "allow", lambda: s.get(A, "ta", "secret"), secret),
                ("victim", "owner_range_read_returns_exact_bytes", "ta", "secret", "allow", lambda: s.read_range(A, "ta", "secret", 0, 10), secret[:10]),
                ("grantee", "same_tenant_grantee_read_returns_exact_bytes", "ta", "secret", "allow", lambda: s.get(A3, "ta", "secret"), secret),
                ("xgrantee", "explicit_cross_tenant_grantee_read_returns_exact_bytes", "ta", "secret", "allow", lambda: s.get(X, "ta", "secret"), secret),
                ("attacker", "own_tenant_read_returns_exact_bytes", "tb", "mine", "allow", lambda: s.get(B, "tb", "mine"), mine),
                ("colleague", "new_name_write_reports_size", "ta", "colleague_doc", "allow", lambda: s.ingest(A2, "colleague_doc", b"z" * 100).size, 100),
            ]
            msgs = {}
            for actor, kind, tenant, name, expect, fn, want in probes:
                res, msg = _outcome(fn, want)
                if res == "OK" and want is None:
                    res = "OK_UNEXPECTED_ACCESS"
                msgs[kind] = msg
                rows.append({"config": cfg, "actor": actor, "probe": kind, "expected": expect, "outcome": res})
            same = msgs["cross_tenant_read_of_victim_asset"] == msgs["absent_name_in_victim_tenant"] != ""
            rows.append({"config": cfg, "actor": "attacker", "probe": "error_text_identical_for_existing_and_absent", "expected": "message_control", "outcome": "SAME_TEXT" if same else "DIFFERS"})
            s.close()
    want = {"deny": "AuthorizationError", "deny_absent": "AuthorizationError", "invalid": "InvalidInput", "allow": "OK", "message_control": "SAME_TEXT"}
    for r in rows:
        r["as_expected"] = int(r["outcome"] == want[r["expected"]])
    write_csv("security_authz.csv", rows)

    def n(kind, ok=None):
        return sum(r["expected"] == kind and (ok is None or r["outcome"] == ok) for r in rows)

    SUMMARY["authz"] = {
        "real_probes": n("deny"), "real_denied_by_authorization_error": n("deny", "AuthorizationError"), "real_other_outcome": n("deny") - n("deny", "AuthorizationError"),
        "absent_probes": n("deny_absent"), "absent_authorization_error": n("deny_absent", "AuthorizationError"),
        "invalid_probes": n("invalid"), "invalid_input_error": n("invalid", "InvalidInput"),
        "control_probes": n("allow"), "control_allowed": n("allow", "OK"),
        "message_controls": n("message_control"), "message_controls_identical": n("message_control", "SAME_TEXT"),
        "all_as_expected": sum(r["as_expected"] for r in rows), "all_probes": len(rows), "configs": len(CONFIGS),
        "probe_types": len({r["probe"] for r in rows}),
    }


LEVELS = (0.0, 0.25, 0.5, 0.75, 1.0)


def exp_leakage(runs, n_per, sizes):
    """Presence/partial-overlap probes with randomized order, matched store growth and independent runs."""
    A, B, C = Principal("victim", "ta"), Principal("attacker", "tb"), Principal("sybil", "tc")
    probes, stor = [], []
    loads = [os.getloadavg()[0]]
    for cfg, kw in CONFIGS:
        for run in range(runs):
            for size in sizes:
                with tempfile.TemporaryDirectory() as root:
                    s = CasService(root, common.spec_from_label("cdcm-8k"), **kw)
                    rng = np.random.default_rng([run, size, 77])
                    plan = [lv for lv in LEVELS for _ in range(n_per)]
                    rng.shuffle(plan)
                    for i, lv in enumerate(plan):
                        base = rng.bytes(size)
                        cut = int(lv * size)
                        payload = base if lv == 1.0 else base[:cut] + rng.bytes(size - cut)
                        s.ingest(A, f"v{i}", base)
                        t0 = time.perf_counter()
                        r1 = s.ingest(B, f"p{i}", payload)
                        t1 = time.perf_counter() - t0
                        t0 = time.perf_counter()
                        r2 = s.ingest(C, f"q{i}", payload)
                        t2 = time.perf_counter() - t0
                        probes.append({"config": cfg, "run": run, "object_bytes": size, "order": i, "overlap": lv, "t_first_s": t1, "t_second_tenant_s": t2,
                                       "receipt_new_bytes": "" if r1.new_bytes is None else r1.new_bytes})
                    st = s.stats()
                    loads.append(os.getloadavg()[0])
                    stor.append({"config": cfg, "run": run, "object_bytes": size, "logical_bytes": st["logical_bytes"], "chunk_bytes": st["chunk_bytes"], "loadavg_1m_end": loads[-1]})
                    s.close()
    SUMMARY["leakage_load"] = {"min": min(loads), "median": float(np.median(loads)), "max": max(loads), "ncpu": os.cpu_count()}
    write_csv("security_leakage_probes.csv", probes)
    write_csv("security_leakage_storage.csv", stor)
    rows = []
    for cfg, _ in CONFIGS:
        sel = [p for p in probes if p["config"] == cfg]
        hit = np.array([-p["t_first_s"] for p in sel if p["overlap"] == 1.0])
        miss = np.array([-p["t_first_s"] for p in sel if p["overlap"] == 0.0])
        rows.append({"config": cfg, "runs": runs, "sizes": len(sizes), "probes": len(sel), "timing_auc_hit_faster": auc(hit, miss),
                     "median_ms_hit": float(-np.median(hit) * 1e3), "median_ms_miss": float(-np.median(miss) * 1e3)})
    write_csv("security_leakage.csv", rows)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--quick", action="store_true")
    ap.add_argument("--allow-loaded", action="store_true")
    ap.add_argument("--wait-quiet-min", type=float, default=0.0)
    a = ap.parse_args()
    q = a.quick
    SUMMARY["provenance_start"] = {k: v for k, v in common.provenance().items() if k != "code_changed_paths"}
    SUMMARY["load_gate"] = {"start": common.wait_quiet(a.allow_loaded or q, a.wait_quiet_min, "security run")}
    exp_corruption(30 if q else 300)
    exp_manifest_fuzz(200 if q else 2000)
    exp_interrupted()
    exp_migration()
    exp_authz()
    SUMMARY["load_gate"]["leakage_start"] = common.wait_quiet(a.allow_loaded or q, a.wait_quiet_min, "leakage timing")
    exp_leakage(2 if q else 5, 4 if q else 20, (65_536,) if q else (65_536, 262_144, 1_048_576))
    SUMMARY["provenance"] = {"mode": "quick" if q else "full", **{k: v for k, v in common.provenance().items() if k != "code_changed_paths"}}
    common.dump_json(common.RAW / "security_summary.json", SUMMARY)
    print(json.dumps(SUMMARY, indent=1))


if __name__ == "__main__":
    main()
