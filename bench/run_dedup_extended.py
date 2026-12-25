"""Deterministic deduplication sweeps for the extended real corpora (raster, lidar, CAD).

Same computation as run_dedup.exp_real_corpus, with a shorter label set: Rabin is left out (it is about eight
times slower in this implementation and made little difference on the other corpora), and the Gear-based
families keep enough nominal sizes to bracket the realized mean of fixed-8k for the matched comparison.
Outputs results/raw/real_<corpus>_sweep.csv and real_<corpus>_files.csv.
"""

import argparse
import json
import sys

import common
import run_dedup

LABELS = (["whole"] + [f"fixed-{s}k" for s in (4, 8, 16, 64)] + [f"cdcm-{s}k" for s in (3, 4, 5, 6, 8, 10, 12, 16, 64)]
          + [f"fastcdc-{s}k" for s in (6, 8, 12)])
QUICK_LABELS = ["whole", "fixed-8k", "cdcm-8k"]
EXTENDED = [c for c in run_dedup.CORPORA if c[0] in ("usgs_dem", "usgs_lpc", "nist_cad_zip", "nist_cad_ext")]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--quick", action="store_true")
    ap.add_argument("--corpora", default="")
    a = ap.parse_args()
    only = set(a.corpora.split(",")) - {""}
    for corpus, sub, sweep_csv, files_csv in EXTENDED:
        if only and corpus not in only:
            continue
        cj = common.DATA / sub / "corpus.json"
        if not cj.exists():
            print(f"{corpus}: not downloaded; run bench/fetch_extended.py", file=sys.stderr)
            continue
        desc = json.loads(cj.read_text())
        files = desc["files"][:3] if a.quick else desc["files"]
        rows, frows = [], []
        blobs = [(f, (common.DATA / sub / f["file"]).read_bytes()) for f in files]
        run_dedup.sweep_corpus(blobs, QUICK_LABELS if a.quick else LABELS, rows, frows, corpus=corpus)
        run_dedup.write_csv(sweep_csv, [r for r in rows if "_kind_row" not in r])
        run_dedup.write_csv(files_csv, frows)


if __name__ == "__main__":
    main()
