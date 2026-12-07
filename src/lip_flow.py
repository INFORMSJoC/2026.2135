from __future__ import annotations

"""
Flow-Based Induced-Path Model (Compact Formulation 3)
======================================================

Works on ANY graph (bipartite or not).  Auto-detects bipartiteness and adds
a tighter balance equality when applicable.

All output (heuristic log, model info, Gurobi solver log, summary) is
written to a single log file per instance.  Nothing is printed to the
console except a one-line status.

Pipeline:
    Stage 1: Heuristic warm start   (optional, up to heuristic_time_limit s)
    Stage 2: Flow-based MIP         (remaining time up to total_time_limit)

Features:
    - Valid inequalities (4-cycle and common-neighbor cuts): controlled by --valid_ineq
    - Optional warm-start heuristic: controlled by --use_heuristic
    - MIPFocus=1, Cuts=2 always

Dependencies:
    gurobipy, networkx, openpyxl
    lip_common  (shared utilities)
"""

import argparse
import os
import sys
import time as _time
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, FrozenSet, List, Optional, Set, Tuple

import gurobipy as gp
import networkx as nx
from gurobipy import GRB

# ---------------------------------------------------------------------------
_SCRIPT_DIR = str(Path(__file__).resolve().parent)
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

from lip_common import (
    read_graph,
    verify_induced_path,
    compute_heuristic_warm_start,
    _canon_edge,
    enumerate_induced_four_cycles,
    enumerate_common_neighbor_pairs,
)

try:
    from openpyxl import Workbook, load_workbook
    from openpyxl.styles import Font
    _HAS_OPENPYXL = True
except ImportError:
    _HAS_OPENPYXL = False

Node = int
Edge = Tuple[Node, Node]


# ============================================================================
#  Stdout-to-file redirect helper
# ============================================================================

class _LogRedirect:
    """Redirect sys.stdout to a file.  Supports pausing (so Gurobi can
    open the same file via LogFile) and resuming in append mode."""

    def __init__(self, path: str) -> None:
        self._path = path
        self._orig = sys.stdout
        self._fh = open(path, "w", encoding="utf-8")
        sys.stdout = self._fh

    def pause(self) -> None:
        """Flush, close file, restore original stdout."""
        self._fh.flush()
        self._fh.close()
        sys.stdout = self._orig

    def resume(self) -> None:
        """Reopen in append mode and redirect stdout again."""
        self._fh = open(self._path, "a", encoding="utf-8")
        sys.stdout = self._fh

    def close(self) -> None:
        """Restore original stdout and close file."""
        self._fh.flush()
        self._fh.close()
        sys.stdout = self._orig


# ============================================================================
#  Warm-start injection for the flow model
# ============================================================================

def apply_flow_warm_start(
    G: nx.Graph,
    x: Dict[Node, gp.Var],
    z: Dict[Edge, gp.Var],
    endpt: Dict[Node, gp.Var],
    g: Dict[Node, gp.Var],
    f: Dict[Tuple[Node, Node], gp.Var],
    f_root: Dict[Node, gp.Var],
    edges: List[Edge],
    adj: Dict[Node, FrozenSet[Node]],
    nodes: List[Node],
    warm_path: List[Node],
) -> bool:
    """Set MIP Start values for all variables from a known induced path.

    Flow is directed along the path from warm_path[0] (root) to
    warm_path[-1].  At arc (vi -> vi+1) the flow value is (k - i),
    enough to supply 1 unit to every downstream vertex.

    Returns True if applied, False if skipped.
    """
    if not warm_path or len(warm_path) < 2:
        return False
    if not verify_induced_path(G, warm_path):
        return False

    k = len(warm_path) - 1          # number of edges
    path_set = set(warm_path)
    root = warm_path[0]

    # Canonical path edges
    path_edges_canon: Set[Edge] = set()
    for i in range(k):
        path_edges_canon.add(_canon_edge(warm_path[i], warm_path[i + 1]))

    # Directed flow values along the path
    path_flow: Dict[Tuple[Node, Node], float] = {}
    for i in range(k):
        path_flow[(warm_path[i], warm_path[i + 1])] = float(k - i)

    # ---- Set x ----
    for v in nodes:
        x[v].Start = 1.0 if v in path_set else 0.0

    # ---- Set z ----
    for e in edges:
        z[e].Start = 1.0 if e in path_edges_canon else 0.0

    # ---- Set endpt ----
    ep0, ep1 = warm_path[0], warm_path[-1]
    for v in nodes:
        endpt[v].Start = 1.0 if (v == ep0 or v == ep1) else 0.0

    # ---- Set g (flow root) ----
    for v in nodes:
        g[v].Start = 1.0 if v == root else 0.0

    # ---- Set f_root ----
    for v in nodes:
        f_root[v].Start = float(k + 1) if v == root else 0.0

    # ---- Set f (directed arc flows) ----
    for u, v in edges:
        for a, b in [(u, v), (v, u)]:
            f[a, b].Start = path_flow.get((a, b), 0.0)

    return True


# ============================================================================
#  Result container
# ============================================================================

@dataclass
class FlowLIPResult:
    instance_name: str = ""
    num_vertices: int = 0
    num_edges: int = 0
    is_bipartite: bool = False
    four_cycle_cuts: int = 0
    common_neighbor_cuts: int = 0
    model_vars: int = 0
    model_constrs: int = 0
    heuristic_length: int = 0
    heuristic_time: float = 0.0
    heuristic_valid: bool = False
    warm_start_applied: bool = False
    objective: Optional[float] = None
    best_bound: Optional[float] = None
    mip_gap: Optional[float] = None
    solve_time: float = 0.0
    status: int = 0
    path_length: int = 0
    path_valid: bool = False
    path: Optional[List[Node]] = None
    total_time: float = 0.0


# ============================================================================
#  Solver
# ============================================================================

def solve_flow_lip(
    G: nx.Graph,
    *,
    total_time_limit: float = 3600.0,
    heuristic_time_limit: float = 360.0,
    use_heuristic: bool = False,
    valid_ineq: bool = False,
    instance_name: str = "",
    log_dir: Optional[str] = None,
) -> FlowLIPResult:
    """Build and solve the flow-based induced-subgraph path MIP.

    Stage 1: heuristic warm start  (optional, up to heuristic_time_limit s)
    Stage 2: flow MIP              (remaining time)

    All output is written to a single log file per instance.
    """
    t_global = _time.perf_counter()

    result = FlowLIPResult(
        instance_name=instance_name,
        num_vertices=G.number_of_nodes(),
        num_edges=G.number_of_edges(),
    )

    def _elapsed():
        return _time.perf_counter() - t_global

    def _remaining():
        return max(0.0, total_time_limit - _elapsed())

    # ------------------------------------------------------------------
    #  Set up log file and redirect stdout
    # ------------------------------------------------------------------
    base = Path(instance_name).stem if instance_name else "flow_lip"
    if log_dir:
        os.makedirs(log_dir, exist_ok=True)
        log_path = str(Path(log_dir) / f"{base}.txt")
    else:
        log_path = str(Path(_SCRIPT_DIR) / f"{base}.txt")

    log = _LogRedirect(log_path)   # stdout now goes to log file

    # ------------------------------------------------------------------
    #  Graph setup
    # ------------------------------------------------------------------
    nodes = sorted(G.nodes())
    edges = [_canon_edge(u, v) for u, v in G.edges()]
    n = len(nodes)
    adj: Dict[Node, FrozenSet[Node]] = {
        v: frozenset(G.neighbors(v)) for v in nodes
    }

    # Bipartite detection
    bip = nx.is_bipartite(G)
    result.is_bipartite = bip
    L: List[Node] = []
    R: List[Node] = []
    if bip:
        L_set, R_set = nx.bipartite.sets(G)
        L = sorted(L_set)
        R = sorted(R_set)

    print(f"\n{'='*64}")
    print(f"  Flow-based LIP solver for {instance_name}")
    print(f"  |V|={n}, |E|={len(edges)}, bipartite={bip}")
    print(f"  use_heuristic={use_heuristic}, valid_ineq={valid_ineq}")
    print(f"{'='*64}")

    # ==================================================================
    #  Stage 1: Heuristic warm start (optional)
    # ==================================================================
    warm_path: List[Node] = []
    if use_heuristic:
        print(f"\n  Stage 1: Heuristic warm start  "
              f"(budget {heuristic_time_limit:.0f}s)")
        print(f"  {'-'*58}")

        heur_budget = min(heuristic_time_limit, _remaining())
        warm = compute_heuristic_warm_start(
            G, verbose=True, time_limit=heur_budget,
        )
        result.heuristic_length = warm.length
        result.heuristic_time = warm.elapsed_seconds
        result.heuristic_valid = verify_induced_path(G, warm.path)
        warm_path = warm.path

        print(f"\n  Heuristic: {warm.length} vertices, "
              f"valid={result.heuristic_valid}, "
              f"time={warm.elapsed_seconds:.2f}s")
    else:
        print(f"\n  Stage 1: Heuristic warm start DISABLED")
        print(f"  {'-'*58}")

    # ==================================================================
    #  Enumerate upfront cuts (only if valid_ineq enabled)
    # ==================================================================
    four_cycles = []
    cn_pairs = []

    if valid_ineq:
        print(f"\n  Enumerating induced 4-cycles ...")
        t0 = _time.perf_counter()
        four_cycles = enumerate_induced_four_cycles(adj, nodes)
        print(f"  {len(four_cycles)} induced 4-cycles  "
              f"({_time.perf_counter() - t0:.3f}s)")
        result.four_cycle_cuts = len(four_cycles)

        print(f"  Enumerating common-neighbor pairs ...")
        t0 = _time.perf_counter()
        cn_pairs = enumerate_common_neighbor_pairs(adj, nodes)
        print(f"  {len(cn_pairs)} pairs with >= 2 common neighbors  "
              f"({_time.perf_counter() - t0:.3f}s)")
        result.common_neighbor_cuts = len(cn_pairs)
    else:
        print(f"\n  Valid inequalities DISABLED (no cuts will be added)")

    # ==================================================================
    #  Stage 2: Build MIP
    # ==================================================================
    mip_budget = _remaining()
    print(f"\n  Stage 2: Flow MIP  (budget {mip_budget:.0f}s)")
    print(f"  {'-'*58}")
    print(f"  Building MIP ...")

    model = gp.Model("flow_lip")
    model.Params.OutputFlag = 1     # enable logging (needed for LogFile)
    model.Params.LogToConsole = 0   # suppress console output
    model.Params.TimeLimit = mip_budget
    model.Params.MIPFocus = 1       # focus on finding feasible solutions
    model.Params.Cuts = 2           # aggressive cuts to tighten bound

    # ---- Variables ---------------------------------------------------
    x = model.addVars(nodes, vtype=GRB.BINARY, name="x")
    z = model.addVars(edges, vtype=GRB.BINARY, name="z")
    endpt = model.addVars(nodes, vtype=GRB.BINARY, name="ep")
    g = model.addVars(nodes, vtype=GRB.BINARY, name="g")

    f: Dict[Tuple[Node, Node], gp.Var] = {}
    for u, v in edges:
        f[u, v] = model.addVar(lb=0.0, vtype=GRB.CONTINUOUS,
                                name=f"f_{u}_{v}")
        f[v, u] = model.addVar(lb=0.0, vtype=GRB.CONTINUOUS,
                                name=f"f_{v}_{u}")

    f_root = model.addVars(nodes, lb=0.0, vtype=GRB.CONTINUOUS, name="fr")

    model.update()

    # ---- Objective ---------------------------------------------------
    model.setObjective(gp.quicksum(x[v] for v in nodes), GRB.MAXIMIZE)

    # ---- (1) Induced-edge activation:  z_uv = x_u · x_v -------------
    for u, v in edges:
        model.addConstr(z[u, v] <= x[u], name=f"zlu_{u}_{v}")
        model.addConstr(z[u, v] <= x[v], name=f"zlv_{u}_{v}")
        model.addConstr(z[u, v] >= x[u] + x[v] - 1, name=f"zge_{u}_{v}")

    # ---- (2) Path degree:  Σ z_incident = 2x − endpt ----------------
    for v in nodes:
        incident = [z[_canon_edge(v, u)] for u in adj[v]]
        model.addConstr(
            gp.quicksum(incident) == 2 * x[v] - endpt[v],
            name=f"deg_{v}",
        )

    # ---- (3) Exactly two endpoints -----------------------------------
    model.addConstr(
        gp.quicksum(endpt[v] for v in nodes) == 2,
        name="two_endpoints",
    )
    for v in nodes:
        model.addConstr(endpt[v] <= x[v], name=f"epl_{v}")

    # ---- (4) Single-commodity flow connectivity ----------------------
    model.addConstr(
        gp.quicksum(g[v] for v in nodes) == 1,
        name="one_root",
    )
    for v in nodes:
        model.addConstr(g[v] <= x[v], name=f"gl_{v}")

    for u, v in edges:
        model.addConstr(f[u, v] <= n * z[u, v], name=f"fc_{u}_{v}")
        model.addConstr(f[v, u] <= n * z[u, v], name=f"fc_{v}_{u}")

    for v in nodes:
        model.addConstr(f_root[v] <= n * g[v], name=f"frc_{v}")

    for v in nodes:
        inflow = gp.quicksum(f[u, v] for u in adj[v]) + f_root[v]
        outflow = gp.quicksum(f[v, u] for u in adj[v])
        model.addConstr(inflow - outflow == x[v], name=f"fb_{v}")

    # ---- (5) Bipartite balance (only if bipartite) -------------------
    if bip and L and R:
        model.addConstr(
            2 * gp.quicksum(x[v] for v in L)
            - 2 * gp.quicksum(x[v] for v in R)
            == gp.quicksum(endpt[v] for v in L)
            - gp.quicksum(endpt[v] for v in R),
            name="bip_balance",
        )

    # ---- (6) Valid inequalities (only if valid_ineq enabled) ---------
    if valid_ineq:
        # 4-cycle cuts:  Σ_{v∈C} x_v ≤ 3
        for idx, (a, b, c, d) in enumerate(four_cycles):
            model.addConstr(
                x[a] + x[b] + x[c] + x[d] <= 3,
                name=f"C4_{idx}",
            )

        # Common-neighbor cuts
        for idx, ((u, v), cn_list) in enumerate(cn_pairs):
            k = len(cn_list)
            model.addConstr(
                gp.quicksum(x[w] for w in cn_list)
                + (k - 1) * x[u] + (k - 1) * x[v]
                <= 2 * k - 1,
                name=f"CN_{idx}",
            )

    model.update()
    result.model_vars = model.NumVars
    result.model_constrs = model.NumConstrs
    print(f"  Model: {model.NumVars} variables, "
          f"{model.NumConstrs} constraints")

    # ---- Warm start --------------------------------------------------
    if use_heuristic and warm_path:
        if verify_induced_path(G, warm_path) and len(warm_path) >= 2:
            ws_ok = apply_flow_warm_start(
                G, x, z, endpt, g, f, f_root,
                edges, adj, nodes, warm_path,
            )
            result.warm_start_applied = ws_ok
            print(f"  Warm start applied: {ws_ok}  "
                  f"(heuristic path = {len(warm_path)} vertices)")
        else:
            print(f"  Warm start skipped  "
                  f"(heuristic length={len(warm_path)}, "
                  f"valid={verify_induced_path(G, warm_path)})")
    else:
        print(f"  Warm start skipped  "
              f"(use_heuristic={use_heuristic})")

    print(f"\n  Solving ...\n")

    # ------------------------------------------------------------------
    #  Pause stdout redirect so Gurobi can write to the same log file
    # ------------------------------------------------------------------
    log.pause()

    model.Params.LogFile = log_path    # Gurobi appends to same file

    t_solve = _time.perf_counter()
    model.optimize()
    result.solve_time = _time.perf_counter() - t_solve
    result.status = model.Status

    # ------------------------------------------------------------------
    #  Resume stdout redirect for post-solve output
    # ------------------------------------------------------------------
    log.resume()

    # ---- Extract solution --------------------------------------------
    if model.SolCount > 0:
        result.objective = model.ObjVal
        try:
            result.best_bound = model.ObjBound
            result.mip_gap = model.MIPGap
        except Exception:
            pass

        selected_verts = sorted(v for v in nodes if x[v].X > 0.5)
        selected_edges = [(u, v) for u, v in edges if z[u, v].X > 0.5]
        endpoints = sorted(v for v in nodes if endpt[v].X > 0.5)

        if len(endpoints) == 2 and len(selected_verts) >= 2:
            H = nx.Graph()
            H.add_nodes_from(selected_verts)
            H.add_edges_from(selected_edges)
            try:
                path = list(nx.shortest_path(
                    H, source=endpoints[0], target=endpoints[1],
                ))
                if set(path) == set(selected_verts):
                    result.path = path
                    result.path_length = len(path)
                    result.path_valid = verify_induced_path(G, path)
                else:
                    result.path = path
                    result.path_length = len(path)
                    result.path_valid = False
            except nx.NetworkXNoPath:
                result.path_length = len(selected_verts)
                result.path_valid = False
        else:
            result.path_length = len(selected_verts)
            result.path_valid = False
    else:
        try:
            result.best_bound = model.ObjBound
        except Exception:
            pass

    result.total_time = _elapsed()

    # ---- Summary (goes to log file) ----------------------------------
    obj_str = (f"{result.objective:.0f}"
               if result.objective is not None else "N/A")
    bnd_str = (f"{result.best_bound:.4f}"
               if result.best_bound is not None else "N/A")
    gap_str = (f"{result.mip_gap * 100:.2f}%"
               if result.mip_gap is not None else "N/A")
    _STATUS = {
        1: "LOADED", 2: "OPTIMAL", 3: "INFEASIBLE", 4: "INF_OR_UNBD",
        5: "UNBOUNDED", 6: "CUTOFF", 7: "ITERATION_LIMIT",
        8: "NODE_LIMIT", 9: "TIME_LIMIT", 10: "SOLUTION_LIMIT",
        11: "INTERRUPTED", 12: "NUMERIC", 13: "SUBOPTIMAL",
    }

    print(f"\n{'='*64}")
    print(f"  SUMMARY for {instance_name}")
    print(f"{'='*64}")
    print(f"  |V|={n}  |E|={len(edges)}  bipartite={bip}")
    if use_heuristic:
        print(f"  Heuristic LB           : {result.heuristic_length} vertices  "
              f"({result.heuristic_time:.2f}s)")
    else:
        print(f"  Heuristic LB           : DISABLED")
    print(f"  Warm start applied     : {result.warm_start_applied}")
    print(f"  4-cycle cuts           : {result.four_cycle_cuts}")
    print(f"  Common-neighbor cuts   : {result.common_neighbor_cuts}")
    print(f"  Model                  : {result.model_vars} vars, "
          f"{result.model_constrs} constrs")
    print(f"  Objective (LB)         : {obj_str}")
    print(f"  Best bound (UB)        : {bnd_str}")
    print(f"  MIP gap                : {gap_str}")
    print(f"  Gurobi status          : "
          f"{_STATUS.get(result.status, result.status)}")
    print(f"  Path length            : {result.path_length} vertices")
    print(f"  Path valid             : {result.path_valid}")
    print(f"  MIP solve time         : {result.solve_time:.2f}s")
    print(f"  Total wall time        : {result.total_time:.2f}s")
    if result.path and len(result.path) <= 60:
        print(f"  Path                   : {result.path}")
    print(f"{'='*64}\n")

    # ------------------------------------------------------------------
    #  Close log redirect; restore original stdout
    # ------------------------------------------------------------------
    log.close()

    return result


# ============================================================================
#  Excel output
# ============================================================================

_EXCEL_COLUMNS = [
    "Instance",
    "|V|",
    "|E|",
    "Bipartite",
    "Heuristic LB",
    "Heuristic time (s)",
    "Warm start",
    "4-cycle cuts",
    "CN cuts",
    "Model vars",
    "Model constrs",
    "Objective (LB)",
    "Best bound (UB)",
    "MIP gap (%)",
    "Gurobi status",
    "Path length",
    "Path valid",
    "MIP time (s)",
    "Total time (s)",
]


def _excel_header_matches(ws, expected) -> bool:
    """True if the sheet's header row equals *expected*.

    Both solvers append rows positionally, so writing into a workbook created
    by the other solver would silently shift every value into the wrong
    column.  Callers use this to detect that case and divert to a new file.
    """
    header = [c.value for c in ws[1]] if ws.max_row >= 1 else []
    return list(header)[:len(expected)] == list(expected)


def _divert_path(excel_path: str, tag: str) -> str:
    """Return a sibling path with *tag* inserted before the extension."""
    root, ext = os.path.splitext(excel_path)
    return f"{root}_{tag}{ext}"


def save_results_to_excel(
    result: FlowLIPResult,
    excel_path: str,
) -> None:
    if not _HAS_OPENPYXL:
        print(f"  [warning] openpyxl not available; skipping Excel output")
        return

    if os.path.exists(excel_path):
        wb = load_workbook(excel_path)
        ws = wb.active
        if not _excel_header_matches(ws, _EXCEL_COLUMNS):
            # The file was written by the other solver, whose columns differ.
            # Appending here would corrupt the data, so divert to a new file.
            excel_path = _divert_path(excel_path, "flow")
            print(f"    [note] existing workbook has a different schema; "
                  f"writing to {excel_path} instead")
            if os.path.exists(excel_path):
                wb = load_workbook(excel_path); ws = wb.active
            else:
                wb = Workbook(); ws = wb.active; ws.title = "Results"
                ws.append(_EXCEL_COLUMNS)
                from openpyxl.styles import Font as _GuardFont
                for cell in ws[1]:
                    cell.font = _GuardFont(bold=True)
    else:
        wb = Workbook()
        ws = wb.active
        ws.title = "Flow LIP"
        ws.append(_EXCEL_COLUMNS)
        for cell in ws[1]:
            cell.font = Font(bold=True)

    obj = f"{result.objective:.0f}" if result.objective is not None else "N/A"
    bnd = f"{result.best_bound:.4f}" if result.best_bound is not None else "N/A"
    gap = f"{result.mip_gap * 100:.2f}" if result.mip_gap is not None else "N/A"

    ws.append([
        result.instance_name,
        result.num_vertices,
        result.num_edges,
        result.is_bipartite,
        result.heuristic_length,
        round(result.heuristic_time, 2),
        result.warm_start_applied,
        result.four_cycle_cuts,
        result.common_neighbor_cuts,
        result.model_vars,
        result.model_constrs,
        obj,
        bnd,
        gap,
        result.status,
        result.path_length,
        result.path_valid,
        round(result.solve_time, 2),
        round(result.total_time, 2),
    ])
    wb.save(excel_path)


# ============================================================================
#  CLI
# ============================================================================

def main() -> None:
    parser = argparse.ArgumentParser(
        description="Flow-based induced-subgraph path model (compact formulation 3)",
    )
    parser.add_argument(
        "graph",
        help="Path to graph file",
    )
    parser.add_argument(
        "--total_time_limit",
        type=float,
        default=3600.0,
        help="Total wall-clock budget in seconds (default: 3600).",
    )
    parser.add_argument(
        "--heuristic_time_limit",
        type=float,
        default=360.0,
        help="Max seconds for heuristic warm start (default: 360).",
    )
    parser.add_argument(
        "--use_heuristic",
        action="store_true",
        help="Enable heuristic warm start (default: disabled).",
    )
    parser.add_argument(
        "--valid_ineq",
        action="store_true",
        help="Enable valid inequalities (4-cycle and CN cuts) (default: disabled).",
    )
    parser.add_argument(
        "--excel",
        type=str,
        default=None,
        help="Path to Excel results file.",
    )
    parser.add_argument(
        "--log_dir",
        type=str,
        default=None,
        help="Directory for log files (default: script dir).",
    )
    args = parser.parse_args()

    G = read_graph(args.graph)
    instance_name = Path(args.graph).name

    result = solve_flow_lip(
        G,
        total_time_limit=args.total_time_limit,
        heuristic_time_limit=args.heuristic_time_limit,
        use_heuristic=args.use_heuristic,
        valid_ineq=args.valid_ineq,
        instance_name=instance_name,
        log_dir=args.log_dir,
    )

    # Console: one-line status only (stdout is restored here)
    obj_str = (f"{result.objective:.0f}"
               if result.objective is not None else "N/A")
    gap_str = (f"{result.mip_gap * 100:.2f}%"
               if result.mip_gap is not None else "N/A")
    base = Path(instance_name).stem
    log_dir_resolved = args.log_dir if args.log_dir else _SCRIPT_DIR
    print(f"  {instance_name}: obj={obj_str}  gap={gap_str}  "
          f"time={result.total_time:.1f}s  "
          f"log={os.path.join(log_dir_resolved, base + '.txt')}")

    script_dir = Path(__file__).resolve().parent
    excel_path = (
        args.excel if args.excel
        else str(script_dir / "flow_lip_results.xlsx")
    )
    save_results_to_excel(result, excel_path)


if __name__ == "__main__":
    main()
