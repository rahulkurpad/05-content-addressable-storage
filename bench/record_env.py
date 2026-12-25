"""Record the environment and the git object ids of the code that produced the results.

`--stage start` writes results/raw/environment.json; `--stage end` re-reads the ids and records whether the
code changed while the experiments ran. `--stage rerun --label L --files A,B` records, in results/raw/rerun_provenance.json,
the code ids and the git blob id of each listed file for a later partial rerun (for example the dedup sweeps).
scripts/verify_provenance.py checks the ids against a commit.
"""

import argparse
import json
import os
import time

import common


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--stage", choices=["start", "end", "rerun"], required=True)
    ap.add_argument("--mode", default="full")
    ap.add_argument("--label", default="")
    ap.add_argument("--files", default="", help="comma-separated paths relative to the study directory")
    ap.add_argument("--note", default="")
    a = ap.parse_args()
    if a.stage == "rerun":
        rp = common.RAW / "rerun_provenance.json"
        doc = json.loads(rp.read_text()) if rp.exists() else {}
        blobs = {f: common.sh("git", "hash-object", str(common.STUDY / f)) for f in a.files.split(",") if f}
        doc[a.label] = {**{k: v for k, v in common.provenance().items() if k != "code_changed_paths"}, "file_blobs": blobs, "note": a.note,
                        "loadavg": list(os.getloadavg()), "ncpu": os.cpu_count(),
                        "recorded_at": time.strftime("%Y-%m-%dT%H:%M:%S%z")}
        common.dump_json(rp, doc)
        return
    p = common.RAW / "environment.json"
    if a.stage == "start":
        env = common.env_metadata()
        env["run_mode"] = a.mode
        common.dump_json(p, env)
    else:
        env = json.loads(p.read_text())
        now = common.provenance()
        env["code_object_ids_end"] = now["code_object_ids"]
        env["code_unchanged_during_run"] = now["code_object_ids"] == env["code_object_ids"]
        top = common.sh("git", "-C", str(common.STUDY), "rev-parse", "--show-toplevel")
        changed = []
        for path, old in env["code_object_ids"].items():
            new = now["code_object_ids"][path]
            if old != new:
                diff = common.sh("git", "-C", top, "diff-tree", "-r", "--name-only", old, new)
                changed += [f"{path}/{f}" for f in diff.splitlines()] if diff else [path]
        env["code_changed_during_run"] = changed
        env["loadavg_at_end"] = list(os.getloadavg())
        common.dump_json(p, env)


if __name__ == "__main__":
    main()
