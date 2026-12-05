#!/bin/bash
# Table 3 (Section 5.8): all six MIP models on the 144-instance test bed of
# Matsypura et al. (2019): our CUT+H+V and FLOW+H+V, and the four literature
# formulations run as published.
#
# Usage: bash scripts/run_matsypura2019.sh [TIME_LIMIT] [HEUR_LIMIT]
#        defaults: 3600 s in total, of which at most 360 s for the heuristic

TIME_LIMIT="${1:-3600}"
HEUR_LIMIT="${2:-360}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
OUT="${ROOT}/output"
LOGS="${OUT}/logs/matsypura2019"
mkdir -p "${OUT}"

for f in "${ROOT}"/data/matsypura2019/*.dat; do
  base="$(basename "${f}")"
  echo "[FLOW+H+V] ${base}"
  python "${ROOT}/src/lip_flow.py" "${f}" --use_heuristic --valid_ineq \
    --total_time_limit "${TIME_LIMIT}" --heuristic_time_limit "${HEUR_LIMIT}" \
    --excel "${OUT}/results_matsypura2019_FLOW_H_V.xlsx" --log_dir "${LOGS}" \
    || echo "  failed on ${base}, continuing"
  echo "[CUT+H+V] ${base}"
  python "${ROOT}/src/lip_cut.py" "${f}" --use_heuristic --valid_ineq \
    --total_time_limit "${TIME_LIMIT}" --heuristic_time_limit "${HEUR_LIMIT}" \
    --excel "${OUT}/results_matsypura2019_CUT_H_V.xlsx" --log_dir "${LOGS}" \
    || echo "  failed on ${base}, continuing"
  for model in walk bokler cut cec; do
    echo "[${model}] ${base}"
    python "${ROOT}/src/lip_literature.py" "${f}" --model "${model}" \
      --total_time_limit "${TIME_LIMIT}" \
      --excel "${OUT}/results_matsypura2019_literature.xlsx" --log_dir "${LOGS}" \
      || echo "  failed on ${base}, continuing"
  done
done
echo "Results written to ${OUT}"
