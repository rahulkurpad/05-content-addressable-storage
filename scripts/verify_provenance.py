"""Check recorded code object ids against the code in a commit (default HEAD).

Usage: python scripts/verify_provenance.py [commit] [--conc-commit COMMIT]

Records checked:
  results/raw/environment.json        code at the start and end of the clean rerun (scripts/clean_rerun.sh)
  results/raw/security_summary.json   code at the start and end of the security experiments
  results/raw/pack_summary.json       code at the end of each packed-layout experiment (run_pack.py)
  results/raw/rerun_provenance.json   per-stage start and end records of the clean rerun (code ids, dirty flag, load,
                                      command) and the blob ids of the files behind the dedup-sweep reruns
  results/raw/conc_summary.json       code at the start and end of the concurrency throughput and leakage runs
  results/raw/fail_summary.json       code at the start and end of the failure experiments
Records of the concurrency and failure runs (the two summaries and the rerun records labelled conc_*) are checked
against --conc-commit (default: the first argument); every other record against the first argument.
Exits non-zero if any recorded id differs from the commit or any clean-rerun record was taken with dirty code.
"""

import json
import subprocess
import sys
from pathlib import Path

study = Path(__file__).resolve().parent.parent
args = sys.argv[1:]
conc_commit = None
if "--conc-commit" in args:
    i = args.index("--conc-commit")
    conc_commit = args[i + 1]
    del args[i : i + 2]
commit = args[0] if args else "HEAD"
conc_commit = conc_commit or commit
top = subprocess.run(["git", "-C", str(study), "rev-parse", "--show-toplevel"], capture_output=True, text=True, check=True).stdout.strip()
rel = json.loads((study / "results" / "raw" / "environment.json").read_text())["study_path"]


def _rev(c: str, path: str) -> str:
    return subprocess.run(["git", "-C", top, "rev-parse", f"{c}:{rel}/{path}"], capture_output=True, text=True).stdout.strip()


def check(label: str, ids: dict, against: str | None = None) -> int:
    bad = 0
    c = against or commit
    print(f"[{label}] vs {c}")
    for path, want in ids.items():
        got = _rev(c, path)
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


def check_blobs(label: str, blobs: dict, against: str | None = None) -> int:
    bad = 0
    c = against or commit
    print(f"[{label}: files] vs {c}")
    for path, want in blobs.items():
        got = _rev(c, path)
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
        against = conc_commit if key.startswith("conc_") else commit
        if key.startswith(("clean_", "conc_")):
            print(f"  code_dirty_vs_parent={prov['code_dirty_vs_parent']} load1m={prov['loadavg'][0]:.1f} at {prov.get('recorded_at')}")
            bad += bool(prov["code_dirty_vs_parent"]) + check(f"rerun '{key}': code", prov["code_object_ids"], against)
        bad += check_blobs(f"rerun '{key}'", prov["file_blobs"], against)
conc = study / "results" / "raw" / "conc_summary.json"
if conc.exists():
    cdoc = json.loads(conc.read_text())
    for part in ("throughput", "leakage"):
        for key in ("provenance_start", "provenance_end"):
            if part in cdoc:
                bad += check(f"concurrency {part} ({key})", cdoc[part][key]["code_object_ids"], conc_commit) + bool(cdoc[part][key]["code_dirty_vs_parent"])
fail = study / "results" / "raw" / "fail_summary.json"
if fail.exists():
    fdoc = json.loads(fail.read_text())
    for key in ("provenance_start", "provenance_end"):
        bad += check(f"failure experiments ({key})", fdoc[key]["code_object_ids"], conc_commit) + bool(fdoc[key]["code_dirty_vs_parent"])
print("parent commit at clean-rerun start:", env["parent_commit"], "| run mode:", env.get("run_mode"), "| code dirty:", env.get("code_dirty_vs_parent"))
print("files changed between start and end:", env.get("code_changed_during_run", "not recorded"))
sys.exit(1 if bad else 0)
