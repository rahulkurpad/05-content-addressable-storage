#!/usr/bin/env bash
# Run the concurrency, contention-leakage and failure experiments from a clean committed tree, then their analysis.
# Workload, concurrency levels and the exclusion rule are frozen in bench/concurrency_workload.json. Every unit waits for
# the load gate (2 per logical core) for up to gate_wait_min_per_unit minutes; a unit that still starts above the limit,
# or ends above it, is kept in the raw files with valid=0 and excluded from the statistics.
# Each stage writes start and end records to results/raw/rerun_provenance.json under conc_<stage>_start / conc_<stage>_end.
# Needs .venv from scripts/reproduce.sh. Usage: scripts/concurrency_rerun.sh
set -euo pipefail
cd "$(dirname "$0")/.."
PY=.venv/bin/python
if [[ -n "$(git status --porcelain -- .)" ]]; then
  echo "study tree has uncommitted changes; commit before a clean rerun" >&2
  exit 2
fi

stage() {
  local label=$1 files=$2
  shift 2
  echo "== $label: $*" >&2
  "$PY" bench/record_env.py --stage rerun --label "conc_${label}_start" --files "$files" --note "$*"
  "$@"
  "$PY" bench/record_env.py --stage rerun --label "conc_${label}_end" --files "$files" --note "$*"
}

stage tests tests/test_concurrency.py,tests/test_failures.py "$PY" -m pytest -q -p no:cacheprovider
stage failures bench/run_failures.py,bench/failure_child.py,bench/concurrency_workload.json "$PY" bench/run_failures.py
stage throughput bench/run_concurrency.py,bench/conc_workers.py,bench/concurrency_workload.json "$PY" bench/run_concurrency.py throughput
stage leakage bench/run_concurrency.py,bench/conc_workers.py,bench/concurrency_workload.json "$PY" bench/run_concurrency.py leakage
stage analyze bench/analyze_concurrency.py,bench/stats_extra.py "$PY" bench/analyze_concurrency.py
