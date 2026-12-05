#!/bin/bash
# Figure 3 (Section 5.6): the four re-implemented literature formulations on
# the 23 benchmark instances, run as published (no heuristic warm start).
#   walk    IP3c of Matsypura et al. (2019)
#   bokler  edge model of Bokler et al. (2020)
#   cut     cutset model of Marzo et al. (2022)
#   cec     cycle-elimination model of Marzo et al. (2022)
#
# Usage: bash scripts/run_literature.sh [TIME_LIMIT]     (default: 3600 s)

TIME_LIMIT="${1:-3600}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
OUT="${ROOT}/output"
mkdir -p "${OUT}"

for f in "${ROOT}"/data/benchmark/*.dat; do
  for model in walk bokler cut cec; do
    echo "[${model}] $(basename "${f}")"
    python "${ROOT}/src/lip_literature.py" "${f}" --model "${model}" \
      --total_time_limit "${TIME_LIMIT}" \
      --excel "${OUT}/results_literature.xlsx" --log_dir "${OUT}/logs/literature" \
      || echo "  failed on $(basename "${f}"), continuing"
  done
done
echo "Results written to ${OUT}"
