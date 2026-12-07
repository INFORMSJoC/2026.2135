[![INFORMS Journal on Computing Logo](https://INFORMSJoC.github.io/logos/INFORMS_Journal_on_Computing_Header.jpg)](https://pubsonline.informs.org/journal/ijoc)

# The Longest Induced Path Problem: Approximation Hardness, Primal Heuristics, and MIP Formulations

This archive is distributed in association with the [INFORMS Journal on
Computing](https://pubsonline.informs.org/journal/ijoc) under the [MIT License](LICENSE).

The software and data in this repository are a snapshot of the software and data
that were used in the research reported on in the paper
[The Longest Induced Path Problem: Approximation Hardness, Primal Heuristics, and MIP Formulations](https://doi.org/10.1287/ijoc.2026.2135)
by Samuel Kroger and Hamidreza Validi.

## Cite

To cite the contents of this repository, please cite both the paper and this repo, using their respective DOIs.

https://doi.org/10.1287/ijoc.2026.2135

https://doi.org/10.1287/ijoc.2026.2135.cd

Below is the BibTex for citing this snapshot of the repository.

```
@misc{Kroger2026,
  author =        {Samuel Kroger and Hamidreza Validi},
  publisher =     {INFORMS Journal on Computing},
  title =         {The Longest Induced Path Problem: Approximation Hardness, Primal Heuristics, and {MIP} Formulations},
  year =          {2026},
  doi =           {10.1287/ijoc.2026.2135.cd},
  url =           {https://github.com/INFORMSJoC/2026.2135},
  note =          {Available for download at https://github.com/INFORMSJoC/2026.2135},
}
```

## Description

Given a simple undirected graph, the longest induced path problem (LIP) asks
for a largest vertex subset that induces a simple path. This repository
contains the Python implementation of the methods in the paper:

* `src/lip_cut.py`: the separator-based branch-and-cut formulation (CUT),
  with a,b-separator inequalities separated lazily at integer incumbents;
* `src/lip_flow.py`: the compact single-commodity flow formulation (FLOW);
* `src/lip_common.py`: the multi-strategy primal heuristic (with its
  post-processing), the valid inequalities of Section 5.4, and shared graph
  utilities;
* `src/lip_literature.py`: our re-implementations of four formulations from
  the literature, used for the comparisons in Sections 5.6 and 5.8: IP3c of
  Matsypura et al. (2019) (`walk`), the edge model of Bökler et al. (2020)
  (`bokler`), and the cutset (`cut`) and cycle-elimination (`cec`) models of
  Marzo et al. (2022);
* `src/generate_instances.py` and `src/prepare_matsypura2019.py`: the
  instance generators of the extended test bed and of the Matsypura et al.
  (2019) test bed;
* `src/aggregate_results.py`: summaries of the raw results in the paper's gap
  convention, (UB - Obj)/UB.

The instances are described in [data/README.md](data/README.md) and the raw
results in [results/README.md](results/README.md).

## Requirements

Python 3.10 or later, a [Gurobi](https://www.gurobi.com) installation with a
valid license, and the packages in `requirements.txt`:

```
pip install -r requirements.txt
```

OR-Tools is optional; without it, the CP-SAT post-processing step of the
heuristic is skipped. The experiments in the paper used Gurobi 13.0.0 and
OR-Tools 9.10 on a machine with an Intel Core Ultra 9 285 processor
(2.50 GHz) and 64 GB of RAM. All models set the Gurobi parameters
`MIPFocus = 1` and `Cuts = 2` internally.

## Usage

Run commands from the repository root. For example:

```
python src/lip_cut.py  data/benchmark/7-cube.dat --use_heuristic --valid_ineq
python src/lip_flow.py data/benchmark/7-cube.dat --use_heuristic --valid_ineq
python src/lip_literature.py data/benchmark/7-cube.dat --model cec
python scripts/run_heuristic_only.py data/benchmark/7-cube.dat --time_limit 360
```

The two formulations accept the following options:

| Option | Default | Meaning |
|---|---|---|
| `--total_time_limit` | 3600 | total wall-clock budget in seconds |
| `--heuristic_time_limit` | 360 | maximum seconds for the heuristic warm start |
| `--use_heuristic` | off | warm start the solver with the heuristic |
| `--valid_ineq` | off | add the valid inequalities of Section 5.4 |
| `--excel` | | Excel file to which a row of results is appended |
| `--log_dir` | | folder for the per-instance log |

`src/lip_literature.py` takes `--model {walk,bokler,cut,cec}`,
`--total_time_limit`, `--excel`, and `--log_dir`.

## Replicating

Each experiment of the paper has a script in `scripts/`, as a shell script for
Linux and macOS (`bash scripts/<name>.sh`) and a batch file for Windows
(`scripts\<name>.bat`):

| Script | Experiment | Paper |
|---|---|---|
| `run_heuristic` | heuristic on the 23 benchmark instances | Figure 2, Section EC.3 |
| `run_mip_benchmark` | CUT and FLOW, eight configurations, 23 benchmark instances | Table 2, Section EC.9 |
| `run_literature` | four literature formulations, 23 benchmark instances | Figure 3 |
| `run_extended` | CUT+H+V and FLOW+H+V, 44 extended instances | Figure 4 |
| `run_matsypura2019` | all six models, 144 instances of Matsypura et al. (2019) | Table 3 |

The scripts use the paper's budget (3,600 seconds in total, of which at most
360 seconds for the heuristic) and accept the time limits as optional
arguments. They write their Excel files and logs to `output/`, so the
archived results in `results/` are never overwritten. The mean gaps of the
literature formulations in Figure 3 and the per-family results of Figure 4 are
summarized by

```
python src/aggregate_results.py --mode literature --results results
python src/aggregate_results.py --mode extended --results results
```

To regenerate the extended test bed, run `python src/generate_instances.py`.
The correctness tests compare every model against brute-force enumeration on
small graphs and check the models against each other on instance files:

```
python tests/test_formulations.py
python tests/test_cross_agreement.py
```

## Results

The raw results of all experiments, together with the solver logs, are in
`results/`. In summary:

* The heuristic improves the best published heuristic incumbent (G-HLIPP of
  Marzo et al. 2022) on 21 of the 23 benchmark instances (Figure 2).
* The best gap across the two formulations improves the best gap reported by
  Marzo et al. (2022) on 21 of the 23 benchmark instances and proves
  optimality for the three toroidal instances (Table 2).
* On the 44-instance extended test bed, 14 instances are solved to proven
  optimality, with a mean gap of 9.6% (Figure 4).
* Both formulations solve all 144 instances of the Matsypura et al. (2019)
  test bed to proven optimality (Table 3).

## Support

For questions about this repository, please contact the authors listed in
[AUTHORS](AUTHORS).
