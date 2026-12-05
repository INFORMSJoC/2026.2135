from __future__ import annotations

"""
Longest Induced Path CUT (Separator-based Branch-and-Cut) Formulation
======================================================================

Implements the separator-based MIP formulation (Formulation 1 from the paper):
  - Variables: y_v (vertex selected), s_v (start), t_v (terminal), x_uv (edge selected)
  - Objective: max Σ y_v
  - Constraints: one start, one terminal, s+t <= y, path-degree, symmetry breaking,
    induced-edge, edge linking, lazy a,b-separator inequalities
  - Valid inequalities (optional): induced 4-cycles, common-neighbor cuts
  - Bipartite balance equality (Proposition 8): uses s_v + t_v
  - Optional heuristic warm start

Pipeline (two stages, one total wall-clock budget):
  Stage 1: Heuristic warm start   (up to --heuristic_time_limit seconds)
  Stage 2: Separator MIP           (remaining time)

Dependencies:
  gurobipy, networkx, openpyxl
"""

import argparse
import io
import os
import sys
import time as _time
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, FrozenSet, Hashable, List, Optional, Sequence, Set, Tuple

import gurobipy as gp
import networkx as nx
import openpyxl
from gurobipy import GRB
from openpyxl import Workbook, load_workbook

# Import from lip_common
from lip_common import (
    compute_heuristic_warm_start,
    enumerate_common_neighbor_pairs,
    enumerate_induced_four_cycles,
    path_to_edge_set,
    read_graph,
    verify_induced_path,
    _canon_edge,
)

Node = Hashable
Edge = Tuple[Node, Node]


# ============================================================================
#  Log redirection (for per-instance logging)
# ============================================================================

class _LogRedirect:
    """Context manager to redirect stdout to both console and file."""

    def __init__(self, log_path: Optional[str] = None):
        self.log_path = log_path
        self.log_file = None
        self.old_stdout = None

    def __enter__(self):
        if self.log_path:
            self.log_file = open(self.log_path, "w", encoding="utf-8")
            self.old_stdout = sys.stdout
            sys.stdout = _DualWriter(self.old_stdout, self.log_file)
        return self

    def __exit__(self, *args):
        if self.log_file:
            sys.stdout = self.old_stdout
            self.log_file.close()


class _DualWriter:
    """Writer that writes to both stdout and a file."""

    def __init__(self, console, file):
        self.console = console
        self.file = file

    def write(self, message):
        self.console.write(message)
        self.file.write(message)

    def flush(self):
        self.console.flush()
        self.file.flush()


# ============================================================================
#  Minimal separator construction (Fischetti et al. MPC 2017, Algorithm 1)
# ============================================================================

def _bfs_component(node: Node, adj_Y: Dict[Node, Set[Node]]) -> Set[Node]:
    """BFS connected component of *node* in the selected-vertex adjacency."""
    comp = {node}
    queue = deque([node])
    while queue:
        u = queue.popleft()
        for v in adj_Y[u]:
            if v not in comp:
                comp.add(v)
                queue.append(v)
    return comp


def _connected_components_of_selected(
    selected: Set[Node],
    adj_full: Dict[Node, FrozenSet[Node]],
) -> List[Set[Node]]:
    """Connected components of G[Y] via BFS on the full adjacency restricted
    to *selected*."""
    adj_Y: Dict[Node, Set[Node]] = {}
    for v in selected:
        adj_Y[v] = adj_full[v].intersection(selected)

    visited: Set[Node] = set()
    comps: List[Set[Node]] = []
    for v in selected:
        if v in visited:
            continue
        comp = _bfs_component(v, adj_Y)
        visited |= comp
        comps.append(comp)
    return comps


def _open_neighborhood(
    comp: Set[Node],
    adj_full: Dict[Node, FrozenSet[Node]],
) -> Set[Node]:
    """Open neighborhood of *comp* in the full graph."""
    neigh: Set[Node] = set()
    for u in comp:
        neigh |= adj_full[u]
    neigh -= comp
    return neigh


def _restricted_bfs(
    b: Node,
    forbidden_expand: Set[Node],
    adj_full: Dict[Node, FrozenSet[Node]],
) -> Set[Node]:
    """BFS from *b* in G.  Vertices in *forbidden_expand* are reached but
    never expanded."""
    reached: Set[Node] = {b}
    queue = deque([b])
    while queue:
        u = queue.popleft()
        if u in forbidden_expand:
            continue
        for v in adj_full[u]:
            if v not in reached:
                reached.add(v)
                if v not in forbidden_expand:
                    queue.append(v)
    return reached


# ============================================================================
#  Lazy separator callback
# ============================================================================

class ABSeparatorLazyCallback:
    """Lazy-cut callback implementing integral separation of a,b-separator
    inequalities (constraint (10) in the formulation)."""

    def __init__(
        self,
        G: nx.Graph,
        y: Dict[Node, gp.Var],
        s: Dict[Node, gp.Var],
        t: Dict[Node, gp.Var],
        adj_full: Dict[Node, FrozenSet[Node]],
        is_connected_graph: bool,
        *,
        verbose: bool = False,
    ) -> None:
        self.G = G
        self.y = y
        self.s = s
        self.t = t
        self.adj_full = adj_full
        self.is_connected_graph = is_connected_graph
        self.verbose = verbose
        self.lazy_cuts_added: int = 0
        self.mipsol_calls: int = 0
        self._callback_time: float = 0.0

    def _log(self, msg: str) -> None:
        if self.verbose:
            print(msg)

    def __call__(self, model: gp.Model, where: int) -> None:
        if where != GRB.Callback.MIPSOL:
            return

        t0 = _time.perf_counter()
        self.mipsol_calls += 1

        yval = model.cbGetSolution(self.y)
        sval = model.cbGetSolution(self.s)
        tval = model.cbGetSolution(self.t)

        selected = {v for v in self.G.nodes if yval[v] > 0.5}
        starts = [v for v in self.G.nodes if sval[v] > 0.5]
        terms = [v for v in self.G.nodes if tval[v] > 0.5]

        self._log(
            f"[callback] MIPSOL #{self.mipsol_calls}: "
            f"|Y|={len(selected)}  starts={starts}  terminals={terms}"
        )

        if not selected:
            self._callback_time += _time.perf_counter() - t0
            return

        if len(starts) != 1 or len(terms) != 1:
            self._log(
                "[callback]   skipped: not exactly one start and one terminal"
            )
            self._callback_time += _time.perf_counter() - t0
            return

        comps = _connected_components_of_selected(selected, self.adj_full)
        self._log(
            f"[callback]   #components={len(comps)}  "
            f"sizes={sorted([len(c) for c in comps], reverse=True)}"
        )

        if len(comps) <= 1:
            self._log("[callback]   incumbent is connected; no cut needed")
            self._callback_time += _time.perf_counter() - t0
            return

        cuts_this_round = 0
        for i in range(len(comps)):
            for j in range(i + 1, len(comps)):
                comp_a = comps[i]
                comp_b = comps[j]

                a = min(comp_a)
                b = min(comp_b)

                if b in self.adj_full[a]:
                    self._log(
                        f"[callback]   pair ({a},{b}) adjacent in G; skipped"
                    )
                    continue

                if not self.is_connected_graph:
                    open_neigh_a = _open_neighborhood(comp_a, self.adj_full)
                    reached = _restricted_bfs(b, open_neigh_a, self.adj_full)
                    if a not in reached and not open_neigh_a.intersection(reached):
                        self._log(
                            f"[callback]   adding disconnected-graph cut: "
                            f"y[{a}] + y[{b}] <= 1"
                        )
                        model.cbLazy(self.y[a] + self.y[b] <= 1)
                        self.lazy_cuts_added += 1
                        cuts_this_round += 1
                        continue

                open_neigh_a = _open_neighborhood(comp_a, self.adj_full)
                reached_b = _restricted_bfs(b, open_neigh_a, self.adj_full)
                separator = open_neigh_a.intersection(reached_b)

                if not separator:
                    self._log(
                        f"[callback]   empty separator for ({a},{b}); "
                        f"adding y[{a}] + y[{b}] <= 1"
                    )
                    model.cbLazy(self.y[a] + self.y[b] <= 1)
                    self.lazy_cuts_added += 1
                    cuts_this_round += 1
                    continue

                sep_in_Y = separator.intersection(selected)
                lhs = 2 - len(sep_in_Y)
                assert lhs > 1, (
                    f"Cut not violated: a={a} b={b} sep={separator} "
                    f"sep∩Y={sep_in_Y}"
                )

                self._log(
                    f"[callback]   cut for ({a},{b}): "
                    f"|separator|={len(separator)}  "
                    f"separator={sorted(separator)}"
                )
                expr = (
                    self.y[a]
                    + self.y[b]
                    - gp.quicksum(self.y[c] for c in separator)
                )
                model.cbLazy(expr <= 1)
                self.lazy_cuts_added += 1
                cuts_this_round += 1

        dt = _time.perf_counter() - t0
        self._callback_time += dt
        self._log(
            f"[callback]   round done: "
            f"{cuts_this_round} cuts added  "
            f"time={dt:.4f}s  "
            f"cumulative={self._callback_time:.3f}s"
        )


# ============================================================================
#  Model construction
# ============================================================================

@dataclass
class LongestInducedPathResult:
    objective_value: Optional[float]
    selected_vertices: List[Node]
    selected_edges: List[Edge]
    start: Optional[Node]
    terminal: Optional[Node]
    status: int
    lazy_cuts_added: int
    callback_calls: int
    warm_start_path: List[Node]
    reconstructed_path: List[Node]
    solution_is_valid_induced_path: bool
    heuristic_valid: bool = False
    heuristic_time: float = 0.0
    solve_time: float = 0.0
    best_bound: Optional[float] = None
    mip_gap: Optional[float] = None
    instance_name: str = ""
    four_cycle_cuts: int = 0
    common_neighbor_cuts: int = 0
    is_bipartite: bool = False


@dataclass
class ModelArtifacts:
    model: gp.Model
    y: Dict[Node, gp.Var]
    s: Dict[Node, gp.Var]
    t: Dict[Node, gp.Var]
    x: Dict[Edge, gp.Var]
    callback: ABSeparatorLazyCallback
    adj_full: Dict[Node, FrozenSet[Node]]


def build_longest_induced_path_model(
    G: nx.Graph,
    *,
    symmetry_breaking: bool = True,
    output_flag: int = 0,
    verbose: bool = False,
) -> ModelArtifacts:
    """Build MIP formulation (1)-(12).

    Constraints
    -----------
    (1)  max  sum y_v
    (2)  sum s_v = 1                              (one start)
    (3)  sum t_v = 1                              (one terminal)
    (4)  s_u + t_u <= 1                           (distinct endpoints)
    (5)  s_u <= y_u                               (start is selected)
    (6)  t_u <= y_u                               (terminal is selected)
    (7)  x(delta(u)) = 2 y_u - s_u - t_u         (path-degree)
    (8)  s_v + t_u <= 1  for u < v                (symmetry breaking)
    (9)  y_u + y_v <= 1 + x_uv  for {u,v} in E   (induced-edge)
    (10) a,b-separator inequalities               (lazy)
    (11)-(12)  binary
    """
    if G.is_directed():
        raise ValueError("G must be an undirected simple graph.")

    G = nx.Graph(G)
    G.remove_edges_from(nx.selfloop_edges(G))
    nodes = sorted(G.nodes())
    edges = [_canon_edge(u, v) for u, v in G.edges()]

    adj_full: Dict[Node, FrozenSet[Node]] = {
        u: frozenset(G.neighbors(u)) for u in nodes
    }
    is_connected = nx.is_connected(G) if G.number_of_nodes() > 0 else True

    if verbose:
        print(
            f"[model] building MIP: "
            f"|V|={len(nodes)}  |E|={len(edges)}  "
            f"connected={is_connected}"
        )

    m = gp.Model("longest_induced_path_cut")
    m.Params.OutputFlag = output_flag
    m.Params.LazyConstraints = 1

    # --- Variables ---
    y = m.addVars(nodes, vtype=GRB.BINARY, name="y")
    s = m.addVars(nodes, vtype=GRB.BINARY, name="s")
    t = m.addVars(nodes, vtype=GRB.BINARY, name="t")
    x = m.addVars(edges, vtype=GRB.BINARY, name="x")

    # --- Objective (1) ---
    m.setObjective(gp.quicksum(y[v] for v in nodes), GRB.MAXIMIZE)

    # --- Constraints (2)-(3) ---
    m.addConstr(gp.quicksum(s[v] for v in nodes) == 1, name="one_start")
    m.addConstr(gp.quicksum(t[v] for v in nodes) == 1, name="one_terminal")

    # --- Constraints (4)-(6) combined: s_v + t_v <= y_v ---
    for v in nodes:
        m.addConstr(s[v] + t[v] <= y[v], name=f"distinct_{v}")

    # --- Constraint (7): path-degree equation ---
    for u in nodes:
        incident = [_canon_edge(u, v) for v in G.neighbors(u)]
        m.addConstr(
            gp.quicksum(x[e] for e in incident) == 2 * y[u] - s[u] - t[u],
            name=f"deg_{u}",
        )

    # --- Constraint (8): stronger symmetry breaking ---
    if symmetry_breaking:
        for i, v in enumerate(nodes):
            if i == 0:
                continue
            m.addConstr(
                s[v] + gp.quicksum(t[nodes[k]] for k in range(i)) <= 1,
                name=f"sym_{v}",
            )

    # --- Constraint (9): induced-edge ---
    for u, v in edges:
        m.addConstr(y[u] + y[v] <= 1 + x[(u, v)], name=f"induced_{u}_{v}")

    # --- Edge-vertex linking: x_uv <= y_u, x_uv <= y_v ---
    for u, v in edges:
        m.addConstr(x[(u, v)] <= y[u], name=f"xlink_u_{u}_{v}")
        m.addConstr(x[(u, v)] <= y[v], name=f"xlink_v_{u}_{v}")

    # --- Bipartite balance equality (Proposition 8) ---
    # For bipartite G = (L ∪ R, E), every induced path satisfies:
    #   2 Σ_{v∈L} y_v - 2 Σ_{v∈R} y_v = Σ_{v∈L}(s_v+t_v) - Σ_{v∈R}(s_v+t_v)
    if nx.is_bipartite(G):
        try:
            L_part, R_part = nx.bipartite.sets(G)
            m.addConstr(
                2 * gp.quicksum(y[v] for v in L_part)
                - 2 * gp.quicksum(y[v] for v in R_part)
                == gp.quicksum(s[v] + t[v] for v in L_part)
                - gp.quicksum(s[v] + t[v] for v in R_part),
                name="bip_balance",
            )
            if verbose:
                print(
                    f"[model] bipartite detected: "
                    f"|L|={len(L_part)} |R|={len(R_part)}; "
                    f"added Proposition 8 balance equality"
                )
        except nx.AmbiguousSolution:
            pass

    m.update()

    n_constrs = m.NumConstrs
    n_vars = m.NumVars
    if verbose:
        print(
            f"[model] MIP built: "
            f"{n_vars} variables  {n_constrs} constraints  "
            f"(separator cuts will be added lazily)"
        )

    callback = ABSeparatorLazyCallback(
        G, y, s, t, adj_full, is_connected, verbose=False
    )
    return ModelArtifacts(
        model=m, y=y, s=s, t=t, x=x, callback=callback,
        adj_full=adj_full,
    )


# ============================================================================
#  Warm start injection
# ============================================================================

def apply_warm_start(
    G: nx.Graph,
    y: Dict[Node, gp.Var],
    s: Dict[Node, gp.Var],
    t: Dict[Node, gp.Var],
    x: Dict[Edge, gp.Var],
    warm_path: Sequence[Node],
    *,
    verbose: bool = False,
) -> None:
    """Inject a heuristic induced-path solution as a MIP start."""
    if not warm_path:
        return
    if not verify_induced_path(G, warm_path):
        raise ValueError("Warm-start path is not a valid induced path in G.")

    a, b = warm_path[0], warm_path[-1]
    try:
        needs_reverse = a > b
    except TypeError:
        needs_reverse = str(a) > str(b)

    if needs_reverse:
        warm_path = list(reversed(warm_path))
        a, b = warm_path[0], warm_path[-1]

    path_set = set(warm_path)
    path_edges = path_to_edge_set(warm_path)

    for v, var in y.items():
        var.Start = 1.0 if v in path_set else 0.0
    for v, var in s.items():
        var.Start = 1.0 if v == a else 0.0
    for v, var in t.items():
        var.Start = 1.0 if v == b else 0.0
    for e, var in x.items():
        var.Start = 1.0 if e in path_edges else 0.0


# ============================================================================
#  Solution reconstruction and validation
# ============================================================================

def reconstruct_path_from_solution(
    G: nx.Graph,
    selected_vertices: Sequence[Node],
    selected_edges: Sequence[Edge],
    start: Optional[Node],
    terminal: Optional[Node],
) -> List[Node]:
    """Reconstruct the selected path from the x-edge variables."""
    if start is None or terminal is None:
        return []
    H = nx.Graph()
    H.add_nodes_from(selected_vertices)
    H.add_edges_from(selected_edges)
    if start not in H or terminal not in H:
        return []
    try:
        return list(nx.shortest_path(H, source=start, target=terminal))
    except nx.NetworkXNoPath:
        return []


def validate_solution(
    G: nx.Graph,
    selected_vertices: Sequence[Node],
    selected_edges: Sequence[Edge],
    start: Optional[Node],
    terminal: Optional[Node],
) -> Tuple[bool, List[Node], str]:
    """Validate that the incumbent is a single induced path in G."""
    H = nx.Graph()
    H.add_nodes_from(selected_vertices)
    H.add_edges_from(selected_edges)

    if start is None or terminal is None:
        return False, [], "missing start or terminal"
    if start not in selected_vertices or terminal not in selected_vertices:
        return False, [], "start or terminal not selected"
    if len(set(selected_vertices)) != len(selected_vertices):
        return False, [], "duplicate selected vertices"

    comps = list(nx.connected_components(H))
    if len(comps) != 1:
        return False, [], f"x-edges form {len(comps)} components"

    deg = dict(H.degree())
    for v in selected_vertices:
        dv = deg.get(v, 0)
        if v in (start, terminal):
            if dv != 1:
                return False, [], (
                    f"endpoint {v} has degree {dv} in x-subgraph (expected 1)"
                )
        else:
            if dv != 2:
                return False, [], (
                    f"interior vertex {v} has degree {dv} in x-subgraph "
                    f"(expected 2)"
                )

    try:
        path = list(nx.shortest_path(H, source=start, target=terminal))
    except nx.NetworkXNoPath:
        return False, [], "no x-path between start and terminal"

    if set(path) != set(selected_vertices):
        return False, path, (
            "x-subgraph has selected vertices outside the s-t path"
        )
    if not verify_induced_path(G, path):
        return False, path, "reconstructed path is not induced in G"

    return True, path, "ok"


# ============================================================================
#  Valid inequalities
# ============================================================================

def add_induced_four_cycle_cuts(
    model: gp.Model,
    G: nx.Graph,
    y: Dict[Node, gp.Var],
    adj: Dict[Node, FrozenSet[Node]],
    nodes: List[Node],
    verbose: bool = False,
) -> int:
    """Add induced 4-cycle valid inequalities: for each (a, w1, b, w2),
    y_a + y_w1 + y_b + y_w2 <= 3."""
    cycles = enumerate_induced_four_cycles(adj, nodes)
    count = 0
    for a, v, w1, w2 in cycles:
        model.addConstr(
            y[a] + y[w1] + y[v] + y[w2] <= 3,
            name=f"4cycle_{a}_{w1}_{v}_{w2}",
        )
        count += 1
    if verbose:
        print(f"[model] added {count} induced 4-cycle cuts")
    return count


def add_common_neighbor_cuts(
    model: gp.Model,
    y: Dict[Node, gp.Var],
    adj: Dict[Node, FrozenSet[Node]],
    nodes: List[Node],
    verbose: bool = False,
) -> int:
    """Add common-neighbor valid inequalities: for non-adjacent (u,v) with
    common neighbors C, |C|>=2: Σ_{w∈C} y_w + (k-1)y_u + (k-1)y_v <= 2k-1."""
    cn_pairs = enumerate_common_neighbor_pairs(adj, nodes)
    count = 0
    for (u, v), common in cn_pairs:
        k = len(common)
        if k >= 2:
            expr = gp.quicksum(y[w] for w in common) + (k - 1) * (y[u] + y[v])
            model.addConstr(expr <= 2 * k - 1, name=f"cn_{u}_{v}")
            count += 1
    if verbose:
        print(f"[model] added {count} common-neighbor cuts")
    return count


# ============================================================================
#  Excel results logger
# ============================================================================

_EXCEL_COLUMNS = [
    "Instance",
    "Heuristic length",
    "Heuristic time (s)",
    "Heuristic valid",
    "MIP objective",
    "MIP solve time (s)",
    "Total time (s)",
    "Gurobi status",
    "Lazy cuts added",
    "Callback calls",
    "4-cycle cuts",
    "Common-neighbor cuts",
    "Bipartite",
    "Valid induced path",
    "Best bound",
    "MIP gap (%)",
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
    result: LongestInducedPathResult,
    excel_path: str,
) -> None:
    """Append one result row to *excel_path* (creates file if absent)."""
    if os.path.exists(excel_path):
        wb = load_workbook(excel_path)
        ws = wb.active
        if not _excel_header_matches(ws, _EXCEL_COLUMNS):
            # The file was written by the other solver, whose columns differ.
            # Appending here would corrupt the data, so divert to a new file.
            excel_path = _divert_path(excel_path, "cut")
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
        ws.title = "Results"
        ws.append(_EXCEL_COLUMNS)
        from openpyxl.styles import Font
        for cell in ws[1]:
            cell.font = Font(bold=True)

    best_bound = (
        f"{result.best_bound:.4f}" if result.best_bound is not None else "N/A"
    )
    mip_gap = (
        f"{result.mip_gap * 100:.2f}" if result.mip_gap is not None else "N/A"
    )
    obj = (
        f"{result.objective_value:.0f}"
        if result.objective_value is not None
        else "N/A"
    )
    total_time = result.heuristic_time + result.solve_time

    ws.append([
        result.instance_name,
        len(result.warm_start_path),
        round(result.heuristic_time, 2),
        result.heuristic_valid,
        obj,
        round(result.solve_time, 2),
        round(total_time, 2),
        result.status,
        result.lazy_cuts_added,
        result.callback_calls,
        result.four_cycle_cuts,
        result.common_neighbor_cuts,
        result.is_bipartite,
        result.solution_is_valid_induced_path,
        best_bound,
        mip_gap,
    ])
    wb.save(excel_path)


# ============================================================================
#  Main solve routine
# ============================================================================

def solve_longest_induced_path(
    G: nx.Graph,
    *,
    total_time_limit: float = 3600.0,
    heuristic_time_limit: float = 360.0,
    mip_gap: Optional[float] = None,
    use_heuristic_warm_start: bool = True,
    use_valid_inequalities: bool = False,
    instance_name: str = "",
    excel_path: Optional[str] = None,
) -> LongestInducedPathResult:
    """Two-stage solver for the Longest Induced Path Problem.

    Stage 1: Heuristic warm start   (up to *heuristic_time_limit* seconds)
    Stage 2: Separator MIP          (remaining wall-clock budget)

    The heuristic solution is injected as a MIP start.

    Parameters
    ----------
    G : nx.Graph
        Input graph (simple, undirected).
    total_time_limit : float
        Total wall-clock budget in seconds (default 3600).
    heuristic_time_limit : float
        Maximum seconds for the heuristic warm start (default 360).
    mip_gap : float or None
        Relative MIP gap tolerance (None = Gurobi default).
    use_heuristic_warm_start : bool
        Whether to run the multi-strategy heuristic before solving.
    use_valid_inequalities : bool
        Whether to add induced 4-cycle and common-neighbor cuts.
    instance_name : str
        Human-readable label written to the Excel results file.
    excel_path : str or None
        If given, results are appended to this Excel workbook.
    """
    # ==================================================================
    #  Stage 1: Heuristic warm start
    # ==================================================================
    heuristic_time = 0.0
    warm_start_path: List[Node] = []
    heuristic_valid = False
    if use_heuristic_warm_start:
        warm = compute_heuristic_warm_start(
            G, verbose=False, time_limit=heuristic_time_limit
        )
        warm_start_path = warm.path
        heuristic_time = warm.elapsed_seconds
        heuristic_valid = verify_induced_path(G, warm_start_path)

    # ==================================================================
    #  Stage 2: Separator MIP
    # ==================================================================
    artifacts = build_longest_induced_path_model(
        G, output_flag=0, verbose=False
    )
    model = artifacts.model
    y, s, t, x = artifacts.y, artifacts.s, artifacts.t, artifacts.x
    callback = artifacts.callback

    # --- Add valid inequalities if requested ---
    four_cycle_count = 0
    common_neighbor_count = 0
    if use_valid_inequalities:
        nodes = sorted(G.nodes())
        adj: Dict[Node, FrozenSet[Node]] = {
            u: frozenset(G.neighbors(u)) for u in nodes
        }
        four_cycle_count = add_induced_four_cycle_cuts(
            model, G, y, adj, nodes, verbose=False
        )
        common_neighbor_count = add_common_neighbor_cuts(
            model, y, adj, nodes, verbose=False
        )
        model.update()

    # --- Inject heuristic warm start ---
    if warm_start_path:
        apply_warm_start(G, y, s, t, x, warm_start_path, verbose=False)

    # --- Time budget: total minus heuristic elapsed ---
    mip_time = max(0.0, total_time_limit - heuristic_time)

    # --- Gurobi parameters ---
    model.Params.TimeLimit = mip_time
    model.Params.MIPFocus = 1
    model.Params.Cuts = 2
    model.Params.Presolve = 2
    if mip_gap is not None:
        model.Params.MIPGap = mip_gap

    # --- Solve ---
    t_solve_start = _time.perf_counter()
    model.optimize(callback)
    solve_time = _time.perf_counter() - t_solve_start

    # --- Extract solution ---
    selected_vertices: List[Node] = []
    selected_edges: List[Edge] = []
    start_node: Optional[Node] = None
    terminal_node: Optional[Node] = None
    obj: Optional[float] = None
    reconstructed_path: List[Node] = []
    is_valid = False
    best_bound: Optional[float] = None
    gap: Optional[float] = None

    if model.SolCount > 0:
        obj = model.ObjVal
        best_bound = model.ObjBound
        gap = model.MIPGap
        selected_vertices = sorted(
            [v for v in G.nodes if y[v].X > 0.5]
        )
        selected_edges = [e for e in x if x[e].X > 0.5]
        start_candidates = [v for v in G.nodes if s[v].X > 0.5]
        terminal_candidates = [v for v in G.nodes if t[v].X > 0.5]
        start_node = start_candidates[0] if start_candidates else None
        terminal_node = terminal_candidates[0] if terminal_candidates else None

        is_valid, reconstructed_path, _ = validate_solution(
            G, selected_vertices, selected_edges, start_node, terminal_node
        )

    result = LongestInducedPathResult(
        objective_value=obj,
        selected_vertices=selected_vertices,
        selected_edges=selected_edges,
        start=start_node,
        terminal=terminal_node,
        status=model.Status,
        lazy_cuts_added=callback.lazy_cuts_added,
        callback_calls=callback.mipsol_calls,
        warm_start_path=warm_start_path,
        reconstructed_path=reconstructed_path,
        solution_is_valid_induced_path=is_valid,
        heuristic_valid=heuristic_valid,
        heuristic_time=heuristic_time,
        solve_time=solve_time,
        best_bound=best_bound,
        mip_gap=gap,
        instance_name=instance_name,
        four_cycle_cuts=four_cycle_count,
        common_neighbor_cuts=common_neighbor_count,
        is_bipartite=nx.is_bipartite(G),
    )

    if excel_path:
        save_results_to_excel(result, excel_path)

    return result


# ============================================================================
#  CLI
# ============================================================================

def main() -> None:
    parser = argparse.ArgumentParser(
        description=(
            "Longest Induced Path CUT (separator-based branch-and-cut) "
            "with lazy a,b-separator inequalities, optional valid inequalities, "
            "and heuristic warm start"
        ),
    )
    parser.add_argument(
        "graph",
        nargs="?",
        help="Path to graph file (edge-list: first line 'n m', then m lines 'u v')",
    )
    parser.add_argument(
        "--total_time_limit",
        type=float,
        default=3600.0,
        help=(
            "Total wall-clock budget in seconds (default: 3600). "
            "Divided among heuristic and separator MIP."
        ),
    )
    parser.add_argument(
        "--heuristic_time_limit",
        type=float,
        default=360.0,
        help="Maximum seconds for the heuristic warm start (default: 360).",
    )
    parser.add_argument(
        "--mip_gap",
        type=float,
        default=None,
        help="Relative MIP gap tolerance",
    )
    parser.add_argument(
        "--use_heuristic",
        action="store_true",
        help="Enable heuristic warm start (default: disabled)",
    )
    parser.add_argument(
        "--valid_ineq",
        action="store_true",
        help="Enable valid inequalities: induced 4-cycles and common-neighbor cuts "
        "(default: disabled)",
    )
    parser.add_argument(
        "--excel",
        type=str,
        default=None,
        help=(
            "Path to Excel results file. Defaults to 'results_cut.xlsx' "
            "in the same directory as this script."
        ),
    )
    parser.add_argument(
        "--log_dir",
        type=str,
        default=None,
        help="Directory for per-instance log files (default: no logging)",
    )
    args = parser.parse_args()

    if args.graph:
        G = read_graph(args.graph)
        instance_name = Path(args.graph).name
    else:
        G = nx.Graph()
        G.add_edges_from([
            (1, 2), (2, 3), (3, 4), (4, 5), (2, 6), (6, 7), (7, 4),
        ])
        instance_name = "demo"

    script_dir = Path(__file__).resolve().parent
    excel_path = args.excel if args.excel else str(script_dir / "results_cut.xlsx")

    # Setup logging if log_dir is provided
    log_path = None
    if args.log_dir:
        os.makedirs(args.log_dir, exist_ok=True)
        log_path = os.path.join(args.log_dir, f"{instance_name}.log")

    with _LogRedirect(log_path):
        print(f"Solving instance {instance_name} ...")
        print(f"  total_time_limit={args.total_time_limit:.1f}s")
        print(f"  heuristic_time_limit={args.heuristic_time_limit:.1f}s")
        print(f"  use_heuristic={args.use_heuristic}")
        print(f"  valid_ineq={args.valid_ineq}")

        result = solve_longest_induced_path(
            G,
            total_time_limit=args.total_time_limit,
            heuristic_time_limit=args.heuristic_time_limit,
            mip_gap=args.mip_gap,
            use_heuristic_warm_start=args.use_heuristic,
            use_valid_inequalities=args.valid_ineq,
            instance_name=instance_name,
            excel_path=excel_path,
        )

        obj_str = f"{result.objective_value:.0f}" if result.objective_value is not None else "N/A"
        gap_str = (
            f"{result.mip_gap * 100:.2f}%" if result.mip_gap is not None else "N/A"
        )
        total = result.heuristic_time + result.solve_time
        print(
            f"Done. Objective={obj_str}  Gap={gap_str}  "
            f"Status={result.status}  "
            f"Lazycuts={result.lazy_cuts_added}  "
            f"4cycles={result.four_cycle_cuts}  "
            f"CNcuts={result.common_neighbor_cuts}  "
            f"Time={total:.1f}s  "
            f"Results -> {excel_path}"
        )


if __name__ == "__main__":
    main()
