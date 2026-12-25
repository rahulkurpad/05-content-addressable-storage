"""Deterministic (non-timing) deduplication experiments computed from chunk digests.

These replay exactly the chunking and hashing of the service without writing chunk files, so they can sweep
many parameters quickly. Outputs: results/raw/dedup_*.csv. `--quick` shrinks every experiment.
"""

import argparse
import csv
import hashlib
import json
import sys
import tempfile
from pathlib import Path

import numpy as np

import common
from casx.chunking import chunk_lengths
from casx.datagen import EDITS, KINDS, apply_edit, build_corpus, make_base
from casx.manifest import Manifest
from casx.pack import DEFAULT_PACK_BYTES, HEADER

SIZES_K = [2, 4, 8, 16, 32, 64, 128]
BLOCK = 4096
PACK_HEADER = HEADER.size
PACK_BYTES = DEFAULT_PACK_BYTES
CDC_FAMILIES = ("cdc", "cdcm", "fastcdc", "rabin")
MATCHED_SIZES = [4, 8, 16, 64]


def sweep_labels(quick=False):
    sizes = [4, 8, 64] if quick else SIZES_K
    out = ["whole"] + [f"{k}-{s}k" for k in ("fixed", "cdc") for s in sizes]
    return out + [f"{k}-{s}k" for k in ("cdcm", "fastcdc", "rabin") for s in ([8] if quick else MATCHED_SIZES)]


def chunks(data: bytes, label: str):
    spec = common.spec_from_label(label)
    out, pos = [], 0
    for n in chunk_lengths(data, spec):
        out.append((hashlib.sha256(data[pos : pos + n]).hexdigest(), n))
        pos += n
    return out


def alloc(n: int) -> int:
    return -(-n // BLOCK) * BLOCK


class PackModel:
    """Byte-exact model of casx.pack.PackStore: records (42-byte header + payload) appended to packs that roll at PACK_BYTES."""

    def __init__(self):
        self.sizes = [0]

    def add(self, n: int) -> None:
        rec = PACK_HEADER + n
        if self.sizes[-1] > 0 and self.sizes[-1] + rec > PACK_BYTES:
            self.sizes.append(0)
        self.sizes[-1] += rec

    def bytes(self) -> int:
        return sum(self.sizes)

    def alloc(self) -> int:
        return sum(alloc(x) for x in self.sizes)


def write_csv(name: str, rows: list[dict]):
    p = common.RAW / name
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    print("wrote", p, len(rows), file=sys.stderr)


def subseed(*tags) -> int:
    return int(np.random.SeedSequence(list(tags)).generate_state(1)[0] & 0x7FFFFFFF)


def exp_edit_sensitivity(seeds, size):
    labs = ["whole", "fixed-2k", "fixed-8k", "fixed-64k", "cdc-2k", "cdc-8k", "cdc-64k", "cdcm-8k", "cdcm-64k", "fastcdc-8k", "fastcdc-64k", "rabin-8k", "rabin-64k"]
    rows = []
    for seed in seeds:
        for ki, kind in enumerate(KINDS):
            base = make_base(kind, subseed(seed, ki, 0), size)
            variants = {e: apply_edit(base, e, subseed(seed, ki, 1 + EDITS.index(e))) for e in EDITS}
            for lab in labs:
                bset = {d for d, _ in chunks(base, lab)}
                for e, v in variants.items():
                    new = sum(n for d, n in chunks(v, lab) if d not in bset)
                    rows.append({"seed": seed, "kind": kind, "edit": e, "strategy": lab, "variant_bytes": len(v), "new_bytes": new})
    write_csv("dedup_edit_sensitivity.csv", rows)


def sweep_corpus(blobs, labs, rows_out, file_rows=None, **meta):
    """blobs: list of (file_desc, bytes) in ingest order. Appends one aggregate row per label."""
    for lab in labs:
        seen, uniq_bytes, uniq_alloc, n_refs, jman, bman = set(), 0, 0, 0, {}, {}
        per_kind = {}
        cpack, mpack = PackModel(), PackModel()
        for f, data in blobs:
            ch = chunks(data, lab)
            n_refs += len(ch)
            new = 0
            for d, n in ch:
                if d not in seen:
                    seen.add(d)
                    new += n
                    uniq_alloc += alloc(n)
                    cpack.add(n)
            uniq_bytes += new
            pk = per_kind.setdefault(f["kind"], [0, 0])
            pk[0] += f["size"]
            pk[1] += new
            m = Manifest("sha256", len(data), common.spec_from_label(lab).params(), tuple(ch))
            if m.digest() not in jman:
                mpack.add(len(m.canonical()))
            jman[m.digest()] = len(m.canonical())
            bman[m.digest("binary")] = len(m.canonical_binary())
            if file_rows is not None:
                file_rows.append({"strategy": lab, "name": f["name"], "size": f["size"], "new_bytes": new, "chunks": len(ch)})
        logical = sum(f["size"] for f, _ in blobs)
        rows_out.append({**meta, "strategy": lab, "logical_bytes": logical, "chunk_bytes": uniq_bytes, "chunk_alloc_bytes": uniq_alloc, "unique_chunks": len(seen),
                         "chunk_refs": n_refs, "manifest_bytes": sum(jman.values()), "manifest_bytes_binary": sum(bman.values()),
                         "manifest_alloc_bytes": sum(alloc(v) for v in jman.values()), "pack_chunk_bytes": cpack.bytes(), "pack_chunk_alloc_bytes": cpack.alloc(),
                         "pack_manifest_bytes": mpack.bytes(), "pack_manifest_alloc_bytes": mpack.alloc(), "manifests": len(jman)})
        for k, (lg, nw) in per_kind.items():
            meta_kind = {**meta, "strategy": lab, "kind": k, "logical_bytes": lg, "new_bytes": nw}
            rows_out.append({"_kind_row": 1, **meta_kind})


def exp_chunk_sweep(seeds, quick):
    rows = []
    for seed in seeds:
        desc = json.loads((common.DATA / f"seed_{seed}" / "corpus.json").read_text())
        blobs = [(f, (common.DATA / f"seed_{seed}" / f["file"]).read_bytes()) for f in desc["files"]]
        sweep_corpus(blobs, sweep_labels(quick), rows, seed=seed)
    agg = [{k: v for k, v in r.items()} for r in rows if "_kind_row" not in r]
    kinds = [{k: v for k, v in r.items() if k != "_kind_row"} for r in rows if "_kind_row" in r]
    write_csv("dedup_chunk_sweep.csv", agg)
    write_csv("dedup_by_kind.csv", kinds)


LADDER_K = [3, 5, 6, 10, 12]
CORPORA = [
    ("natural_earth", "real_ne", "real_sweep.csv", "real_files.csv"),
    ("census_zip", "real_census_zip", "real_census_zip_sweep.csv", "real_census_zip_files.csv"),
    ("census_extracted", "real_census_ext", "real_census_ext_sweep.csv", "real_census_ext_files.csv"),
    ("usgs_dem", "real_usgs_dem", "real_usgs_dem_sweep.csv", "real_usgs_dem_files.csv"),
    ("usgs_lpc", "real_usgs_lpc", "real_usgs_lpc_sweep.csv", "real_usgs_lpc_files.csv"),
    ("nist_cad_zip", "real_nist_cad_zip", "real_nist_cad_zip_sweep.csv", "real_nist_cad_zip_files.csv"),
    ("nist_cad_ext", "real_nist_cad_ext", "real_nist_cad_ext_sweep.csv", "real_nist_cad_ext_files.csv"),
]


def real_labels(quick):
    if quick:
        return ["whole", "fixed-4k", "fixed-8k", "fixed-64k", "cdc-8k", "cdcm-8k", "fastcdc-8k", "rabin-8k"]
    base = ["whole"] + [f"{k}-{s}k" for k in ("fixed", "cdc", "cdcm", "fastcdc", "rabin") for s in MATCHED_SIZES]
    return base + [f"{k}-{s}k" for k in ("cdcm", "fastcdc", "rabin") for s in LADDER_K]


def exp_real_corpus(quick, only=None):
    for corpus, sub, sweep_csv, files_csv in CORPORA:
        if only and corpus not in only:
            continue
        cj = common.DATA / sub / "corpus.json"
        if not cj.exists():
            print(f"{corpus}: not downloaded; run the fetch script", file=sys.stderr)
            continue
        desc = json.loads(cj.read_text())
        files = desc["files"][:6] if quick else desc["files"]
        blobs = [(f, (common.DATA / sub / f["file"]).read_bytes()) for f in files]
        rows, frows = [], []
        sweep_corpus(blobs, real_labels(quick), rows, frows, corpus=corpus)
        write_csv(sweep_csv, [r for r in rows if "_kind_row" not in r])
        write_csv(files_csv, frows)


def exp_dup_rate(seeds):
    rows = []
    for p in (0.0, 0.2, 0.4, 0.6, 0.8):
        for seed in seeds:
            with tempfile.TemporaryDirectory() as td:
                desc = build_corpus(Path(td), 1000 + seed, scale=0.2, p_exact=p)
                blobs = [(Path(td) / f["file"]).read_bytes() for f in desc["files"]]
                n_exact = sum(f["edit"] == "exact" for f in desc["files"])
                for lab in ["whole", "fixed-8k", "cdc-8k", "cdcm-8k"]:
                    seen, uniq = set(), 0
                    for data in blobs:
                        for d, n in chunks(data, lab):
                            if d not in seen:
                                seen.add(d)
                                uniq += n
                    rows.append({"p_exact": p, "seed": seed, "strategy": lab, "logical_bytes": desc["logical_bytes"], "chunk_bytes": uniq, "exact_files": n_exact})
    write_csv("dedup_dup_rate.csv", rows)


def exp_tenant_scope(seeds, tenants=4):
    """Random-subset tenant sharing. Each tenant holds N files: a random draw from a shared pool plus random
    draws from its own pool. mode=identical gives every tenant the same shared draw (upper bound on sharing);
    mode=random gives each tenant an independent draw (partial overlap)."""
    rows = []
    lab = "cdcm-8k"
    for common_frac in (0.0, 0.25, 0.5, 0.75):
        for seed in seeds:
            with tempfile.TemporaryDirectory() as ta, tempfile.TemporaryDirectory() as tb:
                shared = build_corpus(Path(ta), 2000 + seed, scale=0.1)
                own = [build_corpus(Path(tb) / f"t{t}", 3000 + seed * 10 + t, scale=0.1) for t in range(tenants)]
                sh = [(Path(ta) / f["file"]).read_bytes() for f in shared["files"]]
                ow = [[(Path(tb) / f"t{t}" / f["file"]).read_bytes() for f in own[t]["files"]] for t in range(tenants)]
                n_total = len(sh)
                n_shared = int(round(common_frac * n_total))
                rng = np.random.default_rng([seed, int(common_frac * 100)])
                same = rng.choice(n_total, n_shared, replace=False)
                cache = {}

                def ch(key, data):
                    if key not in cache:
                        cache[key] = chunks(data, lab)
                    return cache[key]

                for mode in ("identical", "random"):
                    logical = gb = tb_ = 0
                    global_seen, tenant_seen = set(), [set() for _ in range(tenants)]
                    for t in range(tenants):
                        pick = same if mode == "identical" else rng.choice(n_total, n_shared, replace=False)
                        own_pick = rng.choice(n_total, n_total - n_shared, replace=False)
                        items = [ch(("s", int(i)), sh[i]) for i in pick] + [ch(("o", t, int(i)), ow[t][i]) for i in own_pick]
                        sizes = [sum(n for _, n in c) for c in items]
                        logical += sum(sizes)
                        for c in items:
                            for d, n in c:
                                if d not in global_seen:
                                    global_seen.add(d)
                                    gb += n
                                if d not in tenant_seen[t]:
                                    tenant_seen[t].add(d)
                                    tb_ += n
                    rows.append({"common_frac": common_frac, "mode": mode, "seed": seed, "tenants": tenants, "logical_bytes": logical, "global_bytes": gb, "tenant_bytes": tb_})
    write_csv("dedup_tenant_scope.csv", rows)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("which", nargs="*", default=["edit", "sweep", "duprate", "tenant", "real"])
    ap.add_argument("--quick", action="store_true")
    ap.add_argument("--corpora", default="", help="comma-separated real corpora to sweep (default: all downloaded)")
    a = ap.parse_args()
    corpora = json.loads((common.RAW / "datasets.json").read_text())
    n_seeds = len(corpora["corpora"])
    q = a.quick
    if "edit" in a.which:
        exp_edit_sensitivity(range(1, (4 if q else 17)), 500_000 if q else 2_000_000)
    if "sweep" in a.which:
        exp_chunk_sweep(range(1, n_seeds + 1), q)
    if "duprate" in a.which:
        exp_dup_rate(range(1, 3 if q else 7))
    if "tenant" in a.which:
        exp_tenant_scope(range(1, 3 if q else 7))
    if "real" in a.which:
        exp_real_corpus(q, set(a.corpora.split(",")) - {""})
