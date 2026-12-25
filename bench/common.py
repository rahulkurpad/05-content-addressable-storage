from __future__ import annotations

import json
import math
import os
import platform
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import numpy as np

STUDY = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(STUDY / "src"))
_OUT = os.environ.get("CASX_RESULTS")
if _OUT:
    ROOT = Path(_OUT).resolve()
    RAW, FIG, GENERATED, DATA = ROOT / "raw", ROOT / "figures", ROOT / "paper_generated", ROOT / "data_generated"
else:
    RAW, FIG, GENERATED, DATA = STUDY / "results" / "raw", STUDY / "results" / "figures", STUDY / "paper" / "generated", STUDY / "data" / "generated"
REAL = STUDY / "data" / "generated" / "real_ne"

from casx.chunking import ChunkerSpec  # noqa: E402

STRATEGIES = ["none", "whole", "fixed-4k", "fixed-8k", "fixed-16k", "fixed-64k", "cdc-4k", "cdc-8k", "cdc-16k", "cdc-64k",
              "cdcm-8k", "fastcdc-8k", "rabin-8k", "cdc-8k+bin"]
CPU_LOAD_LIMIT_PER_CORE = 2.0


def spec_from_label(label: str) -> ChunkerSpec:
    label = label.split("+")[0]
    if label == "whole":
        return ChunkerSpec("whole")
    kind, size = label.split("-")
    return ChunkerSpec(kind, int(size[:-1]) * 1024)


def format_from_label(label: str) -> str:
    return "binary" if label.endswith("+bin") else "json"


_T975 = {1: 12.706, 2: 4.303, 3: 3.182, 4: 2.776, 5: 2.571, 6: 2.447, 7: 2.365, 8: 2.306, 9: 2.262, 10: 2.228, 11: 2.201, 12: 2.179,
         13: 2.160, 14: 2.145, 15: 2.131, 16: 2.120, 17: 2.110, 18: 2.101, 19: 2.093, 20: 2.086, 21: 2.080, 22: 2.074, 23: 2.069,
         24: 2.064, 25: 2.060, 26: 2.056, 27: 2.052, 28: 2.048, 29: 2.045}


def t_ci(values) -> tuple[float, float, float]:
    """Mean and two-sided 95% Student-t interval over independent seeds."""
    v = np.asarray(values, dtype=float)
    v = v[~np.isnan(v)]
    n = len(v)
    if n == 0:
        return float("nan"), float("nan"), float("nan")
    m = float(v.mean())
    if n < 2:
        return m, float("nan"), float("nan")
    t = _T975.get(n - 1, 1.96)
    h = t * float(v.std(ddof=1)) / math.sqrt(n)
    return m, m - h, m + h


def paired_ci(a, b) -> tuple[float, float, float]:
    return t_ci(np.asarray(a, float) - np.asarray(b, float))


def sh(*cmd, cwd=None, env=None) -> str:
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=60, cwd=cwd, env=env).stdout.strip()
    except Exception:
        return ""


CODE_PATHS = ["src", "bench", "tests", "scripts", "pyproject.toml", "requirements.in", "requirements.lock"]


def provenance() -> dict:
    """Commit the working tree is based on, whether code differs from it, and git object ids of the code inputs.

    The ids are computed from the working tree through a temporary index, so they equal the ids a commit
    containing exactly this code will have (checked by scripts/verify_provenance.py).
    """
    top = sh("git", "-C", str(STUDY), "rev-parse", "--show-toplevel")
    rel = os.path.relpath(STUDY, top)
    paths = [f"{rel}/{p}" for p in CODE_PATHS]
    head = sh("git", "-C", top, "rev-parse", "HEAD")
    dirty_files = sh("git", "-C", top, "status", "--porcelain", "--", *paths).splitlines()
    with tempfile.TemporaryDirectory() as td:
        env = dict(os.environ, GIT_INDEX_FILE=str(Path(td) / "idx"))
        sh("git", "-C", top, "add", "-A", "--", *paths, env=env)
        tree = sh("git", "-C", top, "write-tree", env=env)
        ids = {p: sh("git", "-C", top, "rev-parse", f"{tree}:{rel}/{p}") for p in CODE_PATHS}
    return {"parent_commit": head, "code_dirty_vs_parent": bool(dirty_files), "code_changed_paths": dirty_files, "code_object_ids": ids,
            "study_path": rel}


def env_metadata() -> dict:
    import sqlite3

    import matplotlib

    return {
        "python": sys.version,
        "python_tested": f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}",
        "platform": platform.platform(),
        "machine": platform.machine(),
        "cpu": sh("sysctl", "-n", "machdep.cpu.brand_string") or platform.processor(),
        "logical_cpus": sh("sysctl", "-n", "hw.ncpu"),
        "memory_bytes": sh("sysctl", "-n", "hw.memsize"),
        "numpy": np.__version__,
        "matplotlib": matplotlib.__version__,
        "sqlite": sqlite3.sqlite_version,
        "filesystem": sh("df", "-T", "apfs", str(STUDY)) or sh("df", str(STUDY)),
        "tectonic": sh(os.environ.get("TECTONIC", "tectonic"), "--version"),
        "loadavg_at_record": list(os.getloadavg()),
        **provenance(),
    }


def host_quiet(limit_per_core: float = CPU_LOAD_LIMIT_PER_CORE) -> tuple[bool, float, float]:
    ncpu = os.cpu_count() or 1
    load = os.getloadavg()[0]
    return load <= limit_per_core * ncpu, load, limit_per_core * ncpu


def wait_quiet(allow_loaded: bool, wait_quiet_min: float, what: str) -> float:
    """Block until the host passes the load gate or the wait expires; returns the one-minute load at the start."""
    deadline = time.time() + 60 * wait_quiet_min
    while True:
        quiet, load, limit = host_quiet()
        if quiet or allow_loaded:
            return load
        if time.time() > deadline:
            print(f"host load {load:.1f} exceeds {limit:.0f} (2 per core); refusing {what}", file=sys.stderr)
            raise SystemExit(3)
        time.sleep(30)


def dump_json(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=1, sort_keys=True))
