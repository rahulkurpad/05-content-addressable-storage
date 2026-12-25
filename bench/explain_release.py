"""Explain files that whole-file addressing stores again but chunking almost fully deduplicates.

For every real-corpus file whose whole-file new bytes equal its size while fixed-8k stores under 1% of it,
compare it byte by byte with the same file in the previous release and record how many bytes differ, where, and
in how many 8 KiB blocks. Writes results/raw/real_release_diff.json. Needs the downloaded real corpus.
"""

import csv
import json
import sys

import numpy as np

import common


def main():
    cj = common.REAL / "corpus.json"
    files_csv = common.RAW / "real_files.csv"
    if not cj.exists() or not files_csv.exists():
        print("real corpus or real_files.csv missing; run bench/fetch_real.py and bench/run_dedup.py first", file=sys.stderr)
        return
    entries = json.loads(cj.read_text())["files"]
    order = [e["name"] for e in entries]
    by_name = {e["name"]: e for e in entries}
    new = {}
    with open(files_csv) as f:
        for r in csv.DictReader(f):
            new[(r["strategy"], r["name"])] = int(r["new_bytes"])
    out = []
    for name in order:
        tag, base = name.split("/")
        size = by_name[name]["size"]
        if new[("whole", name)] != size or new[("fixed-8k", name)] >= 0.01 * size:
            continue
        prev = [n for n in order if n.endswith("/" + base) and order.index(n) < order.index(name)]
        if not prev:
            continue
        a = np.fromfile(common.REAL / by_name[prev[-1]]["file"], np.uint8)
        b = np.fromfile(common.REAL / by_name[name]["file"], np.uint8)
        rec = {"file": name, "previous": prev[-1], "size": int(size), "same_length": bool(len(a) == len(b)),
               "whole_new_bytes": int(size), "fixed_8k_new_bytes": new[("fixed-8k", name)], "cdcm_8k_new_bytes": new[("cdcm-8k", name)]}
        if len(a) == len(b):
            d = np.nonzero(a != b)[0]
            rec.update({"differing_bytes": int(len(d)), "first_difference_offset": int(d[0]), "last_difference_offset": int(d[-1]),
                        "blocks_8k_touched": int(len(set((d // 8192).tolist()))), "header_date_bytes_differ": bool(any(x < 4 for x in d))})
        out.append(rec)
    common.dump_json(common.RAW / "real_release_diff.json", {"files": out})
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
