#!/bin/bash
# Figure 4 (Section 5.7): CUT+H+V and FLOW+H+V on the 44-instance extended
# test bed (regenerate it with: python src/generate_instances.py).
#
# Usage: bash scripts/run_extended.sh [TIME_LIMIT] [HEUR_LIMIT]
#        defaults: 3600 s in total, of which at most 360 s for the heuristic

TIME_LIMIT="${1:-3600}"
HEUR_LIMIT="${2:-360}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
OUT="${ROOT}/output"
mkdir -p "${OUT}"

for f in "${ROOT}"/data/extended/*.dat; do
  base="$(basename "${f}")"
  echo "[FLOW+H+V] ${base}"
  python "${ROOT}/src/lip_flow.py" "${f}" --use_heuristic --valid_ineq \
    --total_time_limit "${TIME_LIMIT}" --heuristic_time_limit "${HEUR_LIMIT}" \
    --excel "${OUT}/results_ext_FLOW_H_V.xlsx" --log_dir "${OUT}/logs/extended" \
    || echo "  failed on ${base}, continuing"
  echo "[CUT+H+V] ${base}"
  python "${ROOT}/src/lip_cut.py" "${f}" --use_heuristic --valid_ineq \
    --total_time_limit "${TIME_LIMIT}" --heuristic_time_limit "${HEUR_LIMIT}" \
    --excel "${OUT}/results_ext_CUT_H_V.xlsx" --log_dir "${OUT}/logs/extended" \
    || echo "  failed on ${base}, continuing"
done
echo "Results written to ${OUT}"
