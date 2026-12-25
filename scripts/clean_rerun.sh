#!/usr/bin/env bash
# Rerun every timed and leakage experiment from a clean committed tree: the main timed benchmark, the security
# experiments, and the packed-layout byte-model, integrity, leakage and timing experiments, then the analysis.
# Each stage writes start and end records (code ids, code_dirty_vs_parent, load, time, exact command) to
# results/raw/rerun_provenance.json under clean_<stage>_start / clean_<stage>_end.
# Timed stages wait for the load gate (2 per logical core) for up to WAIT_QUIET_MIN minutes (default 240) and never override it.
# Needs .venv from scripts/reproduce.sh and the extended real corpora (bench/fetch_extended.py verifies or downloads them).
# Usage: scripts/clean_rerun.sh
set -euo pipefail
cd "$(dirname "$0")/.."
PY=.venv/bin/python
WAIT=${WAIT_QUIET_MIN:-240}
if [[ -n "$(git status --porcelain -- .)" ]]; then
  echo "study tree has uncommitted changes; commit before a clean rerun" >&2
  exit 2
fi

stage() {
  local label=$1 files=$2
  shift 2
  echo "== $label: $*" >&2
  "$PY" bench/record_env.py --stage rerun --label "clean_${label}_start" --files "$files" --note "$*"
  "$@"
  "$PY" bench/record_env.py --stage rerun --label "clean_${label}_end" --files "$files" --note "$*"
}

stage tests tests "$PY" -m pytest -q -p no:cacheprovider
"$PY" bench/record_env.py --stage start --mode full
stage data bench/gen_data.py,bench/fetch_extended.py,src/casx/datagen.py sh -c "$PY bench/gen_data.py --seeds 6 --scale 0.5 && $PY bench/fetch_extended.py"
stage main bench/run_main.py,bench/trial.py "$PY" bench/run_main.py --seeds 6 --repeats 2 --wait-quiet-min "$WAIT"
stage security bench/run_security.py "$PY" bench/run_security.py --wait-quiet-min "$WAIT"
stage pack_model_integrity bench/run_pack.py "$PY" bench/run_pack.py model integrity
stage pack_leakage bench/run_pack.py "$PY" bench/run_pack.py leakage --wait-quiet-min "$WAIT"
stage pack_layout bench/run_pack.py,bench/trial.py "$PY" bench/run_pack.py layout --repeats 2 --real-repeats 2 --wait-quiet-min "$WAIT"
"$PY" bench/record_env.py --stage end
stage analyze bench/analyze.py,bench/analyze_pack.py,bench/analyze_macros.py,bench/stats_extra.py "$PY" bench/analyze.py
