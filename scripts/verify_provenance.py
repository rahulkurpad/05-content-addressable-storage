"""Check recorded code object ids against the code in a commit (default HEAD).

Usage: python scripts/verify_provenance.py [commit]

Records checked:
  results/raw/environment.json        code at the start and end of the clean rerun (scripts/clean_rerun.sh)
  results/raw/security_summary.json   code at the start and end of the security experiments
  results/raw/pack_summary.json       code at the end of each packed-layout experiment (run_pack.py)
  results/raw/rerun_provenance.json   per-stage start and end records of the clean rerun (code ids, dirty flag, load,
                                      command) and the blob ids of the files behind the dedup-sweep reruns
Exits non-zero if any recorded id differs from the commit or any clean-rerun record was taken with dirty code.
"""

import json
import subprocess
import sys
from pathlib import Path

study = Path(__file__).resolve().parent.parent
commit = sys.argv[1] if len(sys.argv) > 1 else "HEAD"
top = subprocess.run(["git", "-C", str(study), "rev-parse", "--show-toplevel"], capture_output=True, text=True, check=True).stdout.strip()
rel = json.loads((study / "results" / "raw" / "environment.json").read_text())["study_path"]


def check(label: str, ids: dict) -> int:
    bad = 0
    print(f"[{label}]")
    for path, want in ids.items():
        got = subprocess.run(["git", "-C", top, "rev-parse", f"{commit}:{rel}/{path}"], capture_output=True, text=True).stdout.strip()
        ok = got == want
        bad += not ok
        print(f"  {'ok ' if ok else 'DIFF'} {path} recorded={want[:12]} commit={got[:12]}")
    return bad


env = json.loads((study / "results" / "raw" / "environment.json").read_text())
bad = check("clean rerun (start)", env["code_object_ids"])
bad += check("clean rerun (end)", env.get("code_object_ids_end") or env["code_object_ids"])
bad += bool(env.get("code_dirty_vs_parent"))
secdoc = json.loads((study / "results" / "raw" / "security_summary.json").read_text())
for key in ("provenance_start", "provenance"):
    if secdoc.get(key):
        bad += check(f"security experiments ({key})", secdoc[key]["code_object_ids"])
        bad += bool(secdoc[key].get("code_dirty_vs_parent"))


def check_blobs(label: str, blobs: dict) -> int:
    bad = 0
    print(f"[{label}: files]")
    for path, want in blobs.items():
        got = subprocess.run(["git", "-C", top, "rev-parse", f"{commit}:{rel}/{path}"], capture_output=True, text=True).stdout.strip()
        bad += got != want
        print(f"  {'ok ' if got == want else 'DIFF'} {path} recorded={want[:12]} commit={got[:12]}")
    return bad


pack = study / "results" / "raw" / "pack_summary.json"
if pack.exists():
    for key, prov in json.loads(pack.read_text()).get("provenance", {}).items():
        bad += check(f"packed-layout experiment '{key}'", prov["code_object_ids"]) + bool(prov.get("code_dirty_vs_parent"))
rerun = study / "results" / "raw" / "rerun_provenance.json"
if rerun.exists():
    for key, prov in json.loads(rerun.read_text()).items():
        print(f"[rerun '{key}'] {prov.get('note', '')}")
        if key.startswith("clean_"):
            print(f"  code_dirty_vs_parent={prov['code_dirty_vs_parent']} load1m={prov['loadavg'][0]:.1f} at {prov.get('recorded_at')}")
            bad += bool(prov["code_dirty_vs_parent"]) + check(f"rerun '{key}': code", prov["code_object_ids"])
        bad += check_blobs(f"rerun '{key}'", prov["file_blobs"])
print("parent commit at clean-rerun start:", env["parent_commit"], "| run mode:", env.get("run_mode"), "| code dirty:", env.get("code_dirty_vs_parent"))
print("files changed between start and end:", env.get("code_changed_during_run", "not recorded"))
sys.exit(1 if bad else 0)
