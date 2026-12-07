# Results

Raw per-run results of the experiments reported in the paper, one row per
run. All runs used a 3,600-second total budget; when the heuristic warm start
is enabled, it receives at most 360 seconds of that budget.

| File | Experiment | Paper |
|---|---|---|
| `results_CUT.xlsx`, `results_CUT_Valid_ineq.xlsx`, `results_CUT_Heur.xlsx`, `results_CUT_Heur_Valid_ineq.xlsx` | separator-based formulation, four configurations, 23 benchmark instances | Table 2, Section EC.9 |
| `results_FLOW.xlsx`, `results_FLOW_Valid_ineq.xlsx`, `results_FLOW_Heur.xlsx`, `results_FLOW_Heur_Valid_ineq.xlsx` | flow-based formulation, four configurations, 23 benchmark instances | Table 2, Section EC.9 |
| `results_literature.xlsx` | four literature formulations, 23 benchmark instances (92 runs) | Figure 3 |
| `results_ext_CUT_H_V.xlsx`, `results_ext_FLOW_H_V.xlsx` | CUT+H+V and FLOW+H+V, 44 extended instances | Figure 4 |
| `results_matsypura2019_CUT_H_V.xlsx`, `results_matsypura2019_FLOW_H_V.xlsx`, `results_matsypura2019_literature.xlsx` | all six models, 144 instances of Matsypura et al. (2019) | Table 3 |

Notes:

* Configuration names: `Heur` (or `H`) is the heuristic warm start and
  `Valid_ineq` (or `V`) adds the valid inequalities of Section 5.4.
* The heuristic incumbents reported in Figure 2 and Section EC.3 are the
  `Heuristic length` and `Heuristic LB` columns of the `Heur` workbooks.
* The paper reports optimality gaps as (UB - Obj)/UB. The `MIP gap (%)`
  columns store Gurobi's own gap, (UB - Obj)/Obj; `src/aggregate_results.py`
  recomputes the gap in the paper's convention.
* Three runs on `Rand_300_27209_14811` with valid inequalities did not
  finish (out of memory or no finite bound) and have no row; see Section EC.9.

## Logs

`logs/` holds the solver logs of the same runs, in one folder per experiment
(`benchmark/<configuration>`, `literature`, `extended`, `matsypura2019`). For
the separator-based formulation, the log records the run settings and final
summary; the flow-based and literature models also record the full Gurobi
output. License lines and local file paths were removed from the logs.
