#!/bin/bash
# Table 2 and Section EC.9: both formulations under the 2x2 factorial design
# (heuristic warm start H, valid inequalities V) on the 23 benchmark instances.
#
# Usage: bash scripts/run_mip_benchmark.sh [TIME_LIMIT] [HEUR_LIMIT]
#        defaults: 3600 s in total, of which at most 360 s for the heuristic

TIME_LIMIT="${1:-3600}"
HEUR_LIMIT="${2:-360}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
OUT="${ROOT}/output"
mkdir -p "${OUT}"

CONFIGS=(
  "CUT|lip_cut.py|"
  "CUT_Valid_ineq|lip_cut.py|--valid_ineq"
  "CUT_Heur|lip_cut.py|--use_heuristic"
  "CUT_Heur_Valid_ineq|lip_cut.py|--use_heuristic --valid_ineq"
  "FLOW|lip_flow.py|"
  "FLOW_Valid_ineq|lip_flow.py|--valid_ineq"
  "FLOW_Heur|lip_flow.py|--use_heuristic"
  "FLOW_Heur_Valid_ineq|lip_flow.py|--use_heuristic --valid_ineq"
)

for config in "${CONFIGS[@]}"; do
  IFS='|' read -r name solver flags <<< "${config}"
  for f in "${ROOT}"/data/benchmark/*.dat; do
    echo "[${name}] $(basename "${f}")"
    python "${ROOT}/src/${solver}" "${f}" ${flags} \
      --total_time_limit "${TIME_LIMIT}" --heuristic_time_limit "${HEUR_LIMIT}" \
      --excel "${OUT}/results_${name}.xlsx" --log_dir "${OUT}/logs/benchmark/${name}" \
      || echo "  failed on $(basename "${f}"), continuing"
  done
done
echo "Results written to ${OUT}"
