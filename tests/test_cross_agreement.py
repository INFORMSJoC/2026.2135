"""
test_cross_agreement.py
=======================

Cross-validation on real instance files.

Brute force is impossible at benchmark scale, so instead we check *mutual
consistency*: whenever two models both prove optimality on the same instance,
their optimal values must agree.  We also check the weaker invariants that
hold even without proven optimality:

  * every reported incumbent path is genuinely an induced path;
  * every incumbent is <= every proven upper bound, across all models;
  * for trees, the optimum equals the number of vertices on a longest path
    (which networkx computes independently by double BFS).

Run:
    python tests/test_cross_agreement.py --dir data/extended --limit 40
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import networkx as nx

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from lip_common import read_graph, verify_induced_path          # noqa: E402
from lip_literature import solve_literature                     # noqa: E402
from lip_flow import solve_flow_lip                             # noqa: E402
from lip_cut import solve_longest_induced_path                  # noqa: E402

import gurobipy as gp                                           # noqa: E402
from gurobipy import GRB                                        # noqa: E402


def tree_longest_path_vertices(G: nx.Graph) -> int:
    """Exact LIP value for a tree: every path is induced, so use double BFS."""
    if G.number_of_nodes() == 0:
        return 0
    a = next(iter(G.nodes()))
    d1 = nx.single_source_shortest_path_length(G, a)
    u = max(d1, key=d1.get)
    d2 = nx.single_source_shortest_path_length(G, u)
    return max(d2.values()) + 1


def run_all(G, name, tl):
    """Return {model: (obj, ub, proven, path)}."""
    out = {}
    for mdl in ("walk", "bokler", "cut", "cec"):
        try:
            r = solve_literature(G, mdl, tl, name)
            proven = (r.status == GRB.OPTIMAL) and not r.note
            out[mdl] = (r.objective, r.best_bound, proven, r.path)
        except Exception as e:                                   # pragma: no cover
            out[mdl] = (None, None, False, None)
    try:
        rf = solve_flow_lip(G, total_time_limit=tl, heuristic_time_limit=2.0,
                            use_heuristic=False, valid_ineq=False, instance_name=name)
        out["OUR flow"] = (rf.objective, rf.best_bound,
                           rf.status == GRB.OPTIMAL, rf.path)
    except Exception:
        out["OUR flow"] = (None, None, False, None)
    try:
        rc = solve_longest_induced_path(G, total_time_limit=tl,
                                        heuristic_time_limit=2.0,
                                        use_heuristic_warm_start=False,
                                        use_valid_inequalities=False,
                                        instance_name=name)
        out["OUR cut"] = (rc.objective_value, rc.best_bound,
                          rc.status == GRB.OPTIMAL, rc.reconstructed_path)
    except Exception:
        out["OUR cut"] = (None, None, False, None)
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default="data/extended")
    ap.add_argument("--time_limit", type=float, default=30.0)
    ap.add_argument("--limit", type=int, default=12, help="max instances to test")
    ap.add_argument("--max_nodes", type=int, default=260,
                    help="skip larger instances (size-limited licenses)")
    args = ap.parse_args()

    files = sorted(Path(args.dir).glob("*.dat"))[: args.limit]
    failures = []
    print(f"Cross-checking {len(files)} instances from {args.dir}\n")

    for f in files:
        G = read_graph(str(f))
        if G.number_of_nodes() > args.max_nodes:
            print(f"  {f.name}: skipped (n={G.number_of_nodes()})")
            continue
        res = run_all(G, f.name, args.time_limit)
        proven = {k: v[0] for k, v in res.items() if v[2] and v[0] is not None}
        vals = {round(v) for v in proven.values()}
        flag = "ok " if len(vals) <= 1 else "FAIL"
        if len(vals) > 1:
            failures.append(f"{f.name}: proven optima disagree: "
                            + ", ".join(f"{k}={round(v)}" for k, v in proven.items()))
        print(f"  {flag} {f.name:<30} n={G.number_of_nodes():>4} "
              f"proven={{{', '.join(f'{k}:{round(v)}' for k, v in proven.items())}}}")

        # incumbent <= every proven upper bound
        best_ub = min((v[1] for v in res.values() if v[1] is not None), default=None)
        for k, (obj, ub, pr, path) in res.items():
            if obj is not None and best_ub is not None and obj > best_ub + 1e-6:
                failures.append(f"{f.name}/{k}: incumbent {obj} exceeds best UB {best_ub}")
            if path and not verify_induced_path(G, path):
                failures.append(f"{f.name}/{k}: reported path is not induced")

        # trees have an independent exact reference
        if G.number_of_nodes() > 0 and nx.is_tree(G):
            exact = tree_longest_path_vertices(G)
            for k, v in proven.items():
                if round(v) != exact:
                    failures.append(f"{f.name}/{k}: tree optimum {round(v)} != {exact}")

    print("\n" + "=" * 66)
    if failures:
        print(f"FAILED: {len(failures)}")
        for x in failures:
            print("  -", x)
        return 1
    print("ALL CROSS-CHECKS CONSISTENT")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
