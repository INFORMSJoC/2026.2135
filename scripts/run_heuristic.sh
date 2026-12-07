#!/bin/bash
# Figure 2 and Section EC.3: the multi-strategy heuristic (with post-processing)
# on the 23 benchmark instances.
#
# Usage: bash scripts/run_heuristic.sh [TIME_LIMIT]     (default: 360 s per instance)

TIME_LIMIT="${1:-360}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
OUT="${ROOT}/output"
mkdir -p "${OUT}"

for f in "${ROOT}"/data/benchmark/*.dat; do
  echo "[heuristic] $(basename "${f}")"
  python "${ROOT}/scripts/run_heuristic_only.py" "${f}" \
    --time_limit "${TIME_LIMIT}" --excel "${OUT}/results_heuristic.xlsx" \
    || echo "  failed on $(basename "${f}"), continuing"
done
echo "Results written to ${OUT}"
