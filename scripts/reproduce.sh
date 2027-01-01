#!/usr/bin/env bash
# One-command reproduction: environment, tests, data, experiments, tables/figures, PDFs (named, anonymous, supplement).
# Usage: scripts/reproduce.sh [--quick]
#   --quick  2 seeds, 1 repeat, reduced experiments; every output goes to a scratch directory (printed at the end) and tracked files are not touched.
#            Quick mode also smoke-runs the concurrency and failure benchmark; its full, gated run is scripts/concurrency_rerun.sh.
# Environment: PYTHON (default python3.13; tested version is 3.13), TECTONIC (pinned engine 0.17.0),
#   ALLOW_LOADED=1 to run timing while load exceeds 2 per core (results are then diagnostic), WAIT_QUIET_MIN=<minutes> to wait for a quiet host.
set -euo pipefail
cd "$(dirname "$0")/.."

PY=${PYTHON:-python3.13}
TECTONIC=${TECTONIC:-tectonic}
export TECTONIC
MODE=full
SEEDS=6; REPEATS=${REPEATS:-2}; SCALE=0.5; QUICK_FLAG=""; EXTRA=""
if [[ "${1:-}" == "--quick" ]]; then
  MODE=quick; SEEDS=2; REPEATS=1; SCALE=0.1; QUICK_FLAG="--quick"
  export CASX_RESULTS="$(mktemp -d "${TMPDIR:-/tmp}/casx_quick.XXXXXX")"
  EXTRA="--allow-loaded --strategies none,whole,fixed-8k,cdc-8k,cdcm-8k,fastcdc-8k,rabin-8k,cdc-8k+bin"
elif [[ "${ALLOW_LOADED:-0}" == "1" ]]; then
  EXTRA="--allow-loaded"
else
  EXTRA="--wait-quiet-min ${WAIT_QUIET_MIN:-0}"
fi

"$PY" - <<'PYCHK'
import sys
assert sys.version_info[:2] == (3, 13), f"tested on Python 3.13 only, found {sys.version.split()[0]}"
PYCHK
"$PY" -m venv .venv
.venv/bin/python -m pip install --quiet --require-hashes -r requirements.lock
.venv/bin/python -m pytest -q -p no:cacheprovider
.venv/bin/python bench/record_env.py --stage start --mode "$MODE"
.venv/bin/python bench/gen_data.py --seeds "$SEEDS" --scale "$SCALE"
if [[ "$MODE" == "full" ]]; then .venv/bin/python bench/fetch_real.py; .venv/bin/python bench/fetch_census.py; .venv/bin/python bench/fetch_extended.py; fi
.venv/bin/python bench/run_main.py --seeds "$SEEDS" --repeats "$REPEATS" $EXTRA
.venv/bin/python bench/run_dedup.py $QUICK_FLAG --corpora natural_earth,census_zip,census_extracted
.venv/bin/python bench/run_dedup_extended.py $QUICK_FLAG
if [[ "$MODE" == "full" ]]; then .venv/bin/python bench/explain_release.py > /dev/null; .venv/bin/python bench/explain_dem.py > /dev/null; fi
PACK_EXTRA="--wait-quiet-min ${WAIT_QUIET_MIN:-0}"
if [[ "$MODE" == "quick" || "${ALLOW_LOADED:-0}" == "1" ]]; then PACK_EXTRA="--allow-loaded"; fi
.venv/bin/python bench/run_security.py $QUICK_FLAG $PACK_EXTRA > /dev/null
.venv/bin/python bench/run_pack.py $QUICK_FLAG $PACK_EXTRA
.venv/bin/python bench/analyze.py
if [[ "$MODE" == "quick" ]]; then
  .venv/bin/python bench/run_failures.py --quick
  .venv/bin/python bench/run_concurrency.py throughput leakage --quick
  .venv/bin/python bench/analyze_concurrency.py --diagnostic-include-invalid
fi
.venv/bin/python bench/record_env.py --stage end

if [[ "$MODE" == "quick" ]]; then
  echo "quick run complete; outputs in $CASX_RESULTS (tracked files untouched)"
  exit 0
fi

WANT_TECTONIC="0.17.0"
if ! command -v "$TECTONIC" >/dev/null 2>&1 || [[ "$("$TECTONIC" --version | awk '{print $2}')" != "$WANT_TECTONIC" ]]; then
  echo "PDF not built: pinned engine Tectonic $WANT_TECTONIC not found (set TECTONIC=/path/to/tectonic)." >&2
  exit 0
fi
.venv/bin/python scripts/verify_dois.py
scripts/build_submission.sh
.venv/bin/python - <<'PYPDF'
import hashlib, json, subprocess, os
from pathlib import Path
doc = {"source_date_epoch": 1798000000, "engine": subprocess.run([os.environ["TECTONIC"], "--version"], capture_output=True, text=True).stdout.strip(), "pdf_sha256": {}}
for n in ("manuscript_named", "manuscript_anonymous", "supplement"):
    doc["pdf_sha256"][n] = hashlib.sha256(Path(f"submission/{n}.pdf").read_bytes()).hexdigest()
Path("results/raw/pdf_build.json").write_text(json.dumps(doc, indent=1))
PYPDF
