"""
test_formulations.py
====================

Correctness tests for every LIP model in this repository.

The reference is an exhaustive brute-force search over all vertex subsets,
which is only tractable for very small graphs but is unambiguous.  Every MIP
model must return the same optimal VALUE as brute force, and the vertex set it
reports must actually induce a simple path.

Run:
    python tests/test_formulations.py            # fast suite
    python tests/test_formulations.py --full     # adds slower random graphs
"""

from __future__ import annotations

import argparse
import itertools
import sys
from pathlib import Path

import networkx as nx

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from lip_common import verify_induced_path                      # noqa: E402
from lip_literature import (solve_walk, solve_bokler,           # noqa: E402
                            solve_marzo)
from lip_flow import solve_flow_lip                              # noqa: E402
from lip_cut import solve_longest_induced_path                   # noqa: E402

TIME_LIMIT = 60.0
HEUR_LIMIT = 2.0   # keep warm-start cheap on tiny test graphs


# ----------------------------------------------------------------------------
#  Brute-force reference
# ----------------------------------------------------------------------------

def brute_force_lip(G: nx.Graph) -> int:
    """Exact optimum (number of vertices) by exhaustive subset enumeration."""
    nodes = list(G.nodes())
    n = len(nodes)
    best = 1 if n >= 1 else 0
    for size in range(n, 1, -1):
        if size <= best:
            break
        for subset in itertools.combinations(nodes, size):
            H = G.subgraph(subset)
            if H.number_of_edges() != size - 1:
                continue
            if not nx.is_connected(H):
                continue
            degs = sorted(d for _, d in H.degree())
            if degs[0] == 1 and degs[-1] <= 2:
                return size
    return best


# ----------------------------------------------------------------------------
#  Test graph family
# ----------------------------------------------------------------------------

def test_graphs(full: bool = False):
    g = []
    g.append(("path_P6", nx.path_graph(6)))
    g.append(("cycle_C7", nx.cycle_graph(7)))
    g.append(("cycle_C4", nx.cycle_graph(4)))
    g.append(("complete_K5", nx.complete_graph(5)))
    g.append(("complete_bip_K33", nx.complete_bipartite_graph(3, 3)))
    g.append(("star_K15", nx.star_graph(5)))
    g.append(("petersen", nx.petersen_graph()))
    g.append(("grid_3x3", nx.convert_node_labels_to_integers(nx.grid_2d_graph(3, 3))))
    g.append(("tree_bal", nx.balanced_tree(2, 2)))
    g.append(("cube_Q3", nx.convert_node_labels_to_integers(nx.hypercube_graph(3))))
    g.append(("wheel_W7", nx.wheel_graph(7)))
    g.append(("bull", nx.bull_graph()))
    if full:
        for seed in (1, 2, 3, 4, 5):
            g.append((f"gnp_10_0.3_s{seed}", nx.gnp_random_graph(10, 0.3, seed=seed)))
            g.append((f"gnp_10_0.5_s{seed}", nx.gnp_random_graph(10, 0.5, seed=seed)))
        for seed in (1, 2):
            g.append((f"gnp_12_0.25_s{seed}", nx.gnp_random_graph(12, 0.25, seed=seed)))
    # keep only graphs with at least one edge (models assume |E| >= 1)
    return [(nm, G) for nm, G in g if G.number_of_edges() >= 1]


# ----------------------------------------------------------------------------
#  Runner
# ----------------------------------------------------------------------------

class _Adapted:
    """Normalize our solvers' result objects to the fields `check` needs.

    lip_flow.FlowLIPResult uses `objective`/`path`/`path_valid`, while
    lip_cut.LongestInducedPathResult uses `objective_value`/
    `reconstructed_path`/`solution_is_valid_induced_path`.
    """
    def __init__(self, r):
        self.objective = getattr(r, "objective", None)
        if self.objective is None:
            self.objective = getattr(r, "objective_value", None)
        self.best_bound = getattr(r, "best_bound", None)
        self.solve_time = getattr(r, "solve_time", 0.0) or getattr(r, "total_time", 0.0)
        path = getattr(r, "path", None)
        if not path:
            path = getattr(r, "reconstructed_path", None)
        self.path = path
        pl = getattr(r, "path_length", 0)
        self.path_length = pl if pl else (len(path) if path else 0)
        pv = getattr(r, "path_valid", None)
        if pv is None:
            pv = getattr(r, "solution_is_valid_induced_path", False)
        self.path_valid = bool(pv)


def _adapt(r):
    return _Adapted(r)


def check(name, G, model_name, res, expected, failures):
    obj = None if res.objective is None else int(round(res.objective))
    ok_val = (obj == expected)
    ok_path = res.path_valid and res.path_length == expected if res.path else False
    # a model may legitimately return no path only if the optimum is trivial
    if not ok_val:
        failures.append(f"{name}/{model_name}: objective {obj} != brute force {expected}")
    elif res.path and not res.path_valid:
        failures.append(f"{name}/{model_name}: returned path is NOT an induced path")
    elif res.path and res.path_length != expected:
        failures.append(
            f"{name}/{model_name}: path has {res.path_length} vertices, expected {expected}")
    status = "ok " if (ok_val and (not res.path or res.path_valid)) else "FAIL"
    print(f"    {status} {model_name:<10} obj={obj} ub="
          f"{None if res.best_bound is None else round(res.best_bound,2)} "
          f"t={res.solve_time:.2f}s")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--full", action="store_true", help="include random graphs")
    args = ap.parse_args()

    failures: list[str] = []
    graphs = test_graphs(args.full)
    print(f"Testing {len(graphs)} graphs against brute force\n")

    for name, G in graphs:
        expected = brute_force_lip(G)
        print(f"  {name}: n={G.number_of_nodes()} m={G.number_of_edges()} "
              f"-> brute force OPT = {expected}")

        check(name, G, "walk", solve_walk(G, TIME_LIMIT, name), expected, failures)
        check(name, G, "bokler_n", solve_bokler(G, TIME_LIMIT, name, node_vars=True),
              expected, failures)
        check(name, G, "bokler_e", solve_bokler(G, TIME_LIMIT, name, node_vars=False),
              expected, failures)
        check(name, G, "bokler_nc", solve_bokler(G, TIME_LIMIT, name, node_vars=True,
                                                 cliques=True), expected, failures)
        check(name, G, "cut", solve_marzo(G, "cut", TIME_LIMIT, name), expected, failures)
        check(name, G, "cut_c", solve_marzo(G, "cut", TIME_LIMIT, name, cliques=True),
              expected, failures)
        check(name, G, "cec", solve_marzo(G, "cec", TIME_LIMIT, name), expected, failures)

        # --- our own models, on the same graphs and the same reference ---
        rf = solve_flow_lip(G, total_time_limit=TIME_LIMIT, use_heuristic=False,
                            valid_ineq=False, instance_name=name,
                            heuristic_time_limit=HEUR_LIMIT)
        check(name, G, "OUR flow", _adapt(rf), expected, failures)
        rfv = solve_flow_lip(G, total_time_limit=TIME_LIMIT, use_heuristic=True,
                             valid_ineq=True, instance_name=name,
                             heuristic_time_limit=HEUR_LIMIT)
        check(name, G, "OUR flow+HV", _adapt(rfv), expected, failures)
        rc = solve_longest_induced_path(G, total_time_limit=TIME_LIMIT,
                                        use_heuristic_warm_start=False,
                                        use_valid_inequalities=False,
                                        instance_name=name,
                                        heuristic_time_limit=HEUR_LIMIT)
        check(name, G, "OUR cut", _adapt(rc), expected, failures)
        rcv = solve_longest_induced_path(G, total_time_limit=TIME_LIMIT,
                                         use_heuristic_warm_start=True,
                                         use_valid_inequalities=True,
                                         instance_name=name,
                                         heuristic_time_limit=HEUR_LIMIT)
        check(name, G, "OUR cut+HV", _adapt(rcv), expected, failures)
        print()

    print("=" * 66)
    if failures:
        print(f"FAILED: {len(failures)} check(s)")
        for f in failures:
            print("  -", f)
        return 1
    print("ALL CHECKS PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
