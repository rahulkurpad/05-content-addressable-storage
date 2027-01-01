#!/usr/bin/env bash
# Build the named manuscript, the anonymous manuscript and the supplement with the pinned Tectonic engine, copy them
# to submission/, and write submission/SHA256SUMS over every package file except itself and READINESS_CHECKLIST.md (a
# status record, not a submitted file). The build is deterministic: same engine, same inputs, same bytes.
# Usage: TECTONIC=/path/to/tectonic scripts/build_submission.sh
set -euo pipefail
cd "$(dirname "$0")/.."
TECTONIC=${TECTONIC:-tectonic}
WANT="0.17.0"
if ! command -v "$TECTONIC" >/dev/null 2>&1 || [[ "$("$TECTONIC" --version | awk '{print $2}')" != "$WANT" ]]; then
  echo "Tectonic $WANT not found (set TECTONIC=/path/to/tectonic)." >&2
  exit 1
fi
export SOURCE_DATE_EPOCH=1798000000
for doc in paper paper_anonymous supplement; do
  (cd paper && "$TECTONIC" --keep-logs "$doc.tex" >/dev/null 2>"$doc.build.log" || { tail -30 "$doc.build.log" >&2; exit 1; })
done
cp paper/paper.pdf submission/manuscript_named.pdf
cp paper/paper_anonymous.pdf submission/manuscript_anonymous.pdf
cp paper/supplement.pdf submission/supplement.pdf
(cd submission && LC_ALL=C ls | grep -v -x -e SHA256SUMS -e READINESS_CHECKLIST.md | xargs shasum -a 256 > SHA256SUMS)
cat submission/SHA256SUMS
"$TECTONIC" --version
