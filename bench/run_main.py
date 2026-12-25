"""Main timed benchmark: every strategy x seed x repeat, fully shuffled, each in a fresh subprocess.

Refuses to run while the one-minute load average exceeds 2 per logical core unless --allow-loaded is given
(then results are labelled non-headline). --wait-quiet-min waits for a quiet host before starting.
"""

import argparse
import csv
import json
import random
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import common


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seeds", type=int, default=6)
    ap.add_argument("--repeats", type=int, default=3)
    ap.add_argument("--strategies", default=",".join(common.STRATEGIES))
    ap.add_argument("--out", default=str(common.RAW / "main_trials.csv"))
    ap.add_argument("--allow-loaded", action="store_true")
    ap.add_argument("--wait-quiet-min", type=float, default=0.0)
    a = ap.parse_args()
    deadline = time.time() + 60 * a.wait_quiet_min
    while True:
        quiet, load, limit = common.host_quiet()
        if quiet or a.allow_loaded:
            break
        if time.time() > deadline:
            print(f"host load {load:.1f} exceeds {limit:.0f} (2 per core); refusing headline timing run", file=sys.stderr)
            raise SystemExit(3)
        time.sleep(30)
    work = Path(tempfile.mkdtemp(prefix="casx_bench_"))
    strategies = a.strategies.split(",")
    plan = [(seed, rep, s) for seed in range(1, a.seeds + 1) for rep in range(a.repeats) for s in strategies]
    random.Random(20261223).shuffle(plan)
    rows = []
    for done, (seed, rep, strat) in enumerate(plan, 1):
        r = subprocess.run(
            [sys.executable, str(Path(__file__).parent / "trial.py"), "--strategy", strat, "--corpus", str(common.DATA / f"seed_{seed}"),
             "--work", str(work / "w"), "--seed", str(seed), "--repeat", str(rep)],
            capture_output=True, text=True, check=True)
        row = json.loads(r.stdout.strip().splitlines()[-1])
        row["plan_index"] = done
        row["quiet"] = int(max(row["loadavg_1m_start"], row["loadavg_1m_end"]) <= common.CPU_LOAD_LIMIT_PER_CORE * row["ncpu"])
        rows.append(row)
        print(f"[{done}/{len(plan)}] {strat} seed={seed} rep={rep} load={row['loadavg_1m_end']:.1f}", file=sys.stderr, flush=True)
    shutil.rmtree(work, ignore_errors=True)
    keys = sorted({k for r in rows for k in r})
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    with open(a.out, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=keys)
        w.writeheader()
        w.writerows(rows)


if __name__ == "__main__":
    main()
