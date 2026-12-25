"""Generate the benchmark corpora: data/generated/seed_<n>/ plus results/raw/datasets.json."""

import argparse
import shutil
import sys

import common
from casx.datagen import build_corpus


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seeds", type=int, default=6)
    ap.add_argument("--scale", type=float, default=0.5)
    a = ap.parse_args()
    summary = []
    for s in range(1, a.seeds + 1):
        d = common.DATA / f"seed_{s}"
        if d.exists():
            shutil.rmtree(d)
        desc = build_corpus(d, seed=s, scale=a.scale)
        summary.append({k: v for k, v in desc.items()} )
        print(f"seed {s}: {desc['logical_bytes'] / 2**20:.1f} MiB, {len(desc['files'])} files", file=sys.stderr)
    common.dump_json(common.RAW / "datasets.json", {"scale": a.scale, "corpora": summary})


if __name__ == "__main__":
    main()
