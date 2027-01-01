"""Child process for the failure experiments. Exits with os._exit(9) at a named fault point, so the parent sees the
store exactly as a terminated process left it (no cleanup, no SQLite close, no checkpoint).

Usage: failure_child.py ingest ROOT LAYOUT DURABLE POINT IDX TENANT NAME DATAFILE
       failure_child.py nocheckpoint ROOT LAYOUT DURABLE TENANT PREFIX N SEED BYTES
       failure_child.py loop ROOT LAYOUT DURABLE WORKER SEED BYTES
"""

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import numpy as np  # noqa: E402

from casx import CasService, ChunkerSpec, Principal  # noqa: E402

SPEC = ChunkerSpec("cdcm", 8192)


def loop_tenant(worker: int) -> str:
    return f"k{worker % 2}"


def loop_object(seed: int, worker: int, i: int, nbytes: int) -> bytes:
    """Object i of a loop worker: half the time a shared base (so workers deduplicate against each other) plus a private tail."""
    rng = np.random.default_rng([seed, worker, i])
    if rng.random() < 0.5:
        return np.random.default_rng([seed, 99, int(rng.integers(4))]).bytes(nbytes) + rng.bytes(nbytes // 4)
    return rng.bytes(nbytes)


def main():
    cmd, root, layout, durable = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4] == "1"
    if cmd == "ingest":
        point, idx, tenant, name, datafile = sys.argv[5], int(sys.argv[6]), sys.argv[7], sys.argv[8], sys.argv[9]

        def fault(p, i):
            if p == point and i == idx:
                os._exit(9)

        s = CasService(root, SPEC, layout=layout, durable=durable, shared=True, fault=fault)
        s.ingest(Principal("owner", tenant), name, Path(datafile).read_bytes())
        os._exit(0)
    if cmd == "nocheckpoint":
        tenant, prefix, n, seed, nbytes = sys.argv[5], sys.argv[6], int(sys.argv[7]), int(sys.argv[8]), int(sys.argv[9])
        s = CasService(root, SPEC, layout=layout, durable=durable, shared=True)
        s.db.execute("PRAGMA wal_autocheckpoint=0")
        rng = np.random.default_rng(seed)
        for i in range(n):
            s.ingest(Principal("owner", tenant), f"{prefix}{i}", rng.bytes(nbytes))
            print(i, flush=True)
        os._exit(0)
    if cmd == "loop":
        worker, seed, nbytes = int(sys.argv[5]), int(sys.argv[6]), int(sys.argv[7])
        s = CasService(root, SPEC, layout=layout, durable=durable, shared=True)
        print("ready", flush=True)
        i = 0
        while True:
            s.ingest(Principal("owner", loop_tenant(worker)), f"w{worker}_{i}", loop_object(seed, worker, i, nbytes))
            print(i, flush=True)
            i += 1
    raise SystemExit(f"unknown command {cmd}")


if __name__ == "__main__":
    main()
