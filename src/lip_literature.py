"""
lip_literature.py
=================

Re-implementations of the MIP formulations for the Longest Induced Path
Problem (LIP) that appear in the literature, provided so that our separator-
based (CUT) and flow-based (FLOW) models can be compared computationally on a
common code base, common hardware, and a common time limit.

The original authors' source code is not publicly available (and our request
for the code of Marzo et al. was declined), so every model here is our own
implementation, written from the formulations exactly as published.  Each
model below cites the equation numbers of the source it follows.

Implemented models
------------------

``walk``  (Matsypura, Veremyev, Prokopyev & Pasiliao 2019, "IP3c")
    Position/time-indexed ("walk") formulation.  We implement the *aggregated*
    variant IP3c, which has the same LP bound as IP3 but far fewer rows.  We
    follow the restatement in Marzo & Ribeiro, RAIRO-OR 55 (2021) 333-353,
    eqs. (2.1)-(2.3), (2.6)-(2.9), and the equivalent statement in Bokler et
    al. (2020), eqs. (4a)-(4g).  Requires a time horizon T; solved with the
    authors' iterative scheme (see ``solve_walk``).

    NOTE.  Matsypura et al. also propose two further models (a diameter-based
    and an average-distance-based one) and "supplemental symmetry-breaking
    inequalities".  Those are not restated in any open-access source and the
    paper is paywalled, so we deliberately do NOT implement them rather than
    guess.  Only IP3/IP3c is reproduced here.

``bokler`` (Bokler, Chimani, Wagner & Wiedera 2020)
    Edge-variable model on the augmented graph G* = (V u {s}, E u {sv}),
    eqs. (1a)-(1d) plus lazily separated cut constraints (2a), optionally
    strengthened by clique constraints (3).  The ``node_vars`` option adds
    y_v = 1/2 * sum_{e in delta*(v)} x_e with y integral and x relaxed, which
    is the variant the authors report as their best ("C^n_int").

``cec``    (Marzo, Melo, Ribeiro & Santos 2022)
    Cycle-elimination model, eqs. (1)-(8), with cycle constraints (4)
    separated lazily.

``cut``    (Marzo, Melo, Ribeiro & Santos 2022)
    Cutset model, eqs. (1)-(3), (5)-(9), with cutset constraints (9)
    separated lazily.  Optionally strengthened by the vertex clique
    inequalities (12), which is the variant the authors use.

Objective convention
--------------------
Bokler et al. maximize the number of *edges*; Matsypura et al. and Marzo et
al. maximize the number of *vertices*.  Every function in this module reports
``objective`` and ``best_bound`` in **vertices** (the convention used
throughout our paper), converting Bokler's values by +1 where a nonempty path
exists.  This normalization is essential for a like-for-like comparison.

Only integral (lazy-constraint) separation is used for the cut/cycle families.
Bokler et al. report that integral-only separation outperformed fractional
separation for this problem, and it keeps all models on an equal footing.
"""

from __future__ import annotations

import argparse
import itertools
import math
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Set, Tuple

import warnings

import networkx as nx

# pandas emits a FutureWarning when concatenating frames that contain an
# all-NA column (our `note` column is empty on every successful run).
# The append logic below already aligns columns, so the warning is noise.
warnings.filterwarnings("ignore", category=FutureWarning)

try:
    import gurobipy as gp
    from gurobipy import GRB
except ImportError as _e:  # pragma: no cover
    raise SystemExit("gurobipy is required: pip install gurobipy") from _e

from lip_common import read_graph, verify_induced_path

Node = int
Edge = Tuple[int, int]

DUMMY = "__s__"  # dummy root vertex label for the augmented graph G*


# ============================================================================
#  Result container
# ============================================================================

@dataclass
class LitResult:
    """Common result record, with the objective normalized to VERTICES."""
    instance_name: str = ""
    model: str = ""
    num_vertices: int = 0
    num_edges: int = 0
    model_vars: int = 0
    model_constrs: int = 0
    lazy_cuts: int = 0
    objective: Optional[float] = None     # incumbent, in vertices
    best_bound: Optional[float] = None    # upper bound, in vertices
    mip_gap: Optional[float] = None       # (UB - obj) / UB * 100
    solve_time: float = 0.0
    status: int = 0
    path_length: int = 0                  # vertices on the recovered path
    path_valid: bool = False
    path: Optional[List[Node]] = None
    horizon_T: Optional[int] = None       # walk model only
    iterations: int = 1                   # walk model only
    note: str = ""


def _gap_percent(obj: Optional[float], ub: Optional[float]) -> Optional[float]:
    """Gap in the convention used throughout the paper: (UB - Obj)/UB * 100."""
    if obj is None or ub is None:
        return None
    if ub <= 1e-9:
        return 0.0
    return max(0.0, (ub - obj) / ub) * 100.0


def _base_params(model: "gp.Model", time_limit: float, log_path: Optional[str]) -> None:
    # Only turn logging on when a log file is requested; keeps stdout clean.
    model.Params.OutputFlag = 1 if log_path else 0
    model.Params.LogToConsole = 0
    if log_path:
        model.Params.LogFile = log_path
    model.Params.TimeLimit = max(1.0, time_limit)
    model.Params.MIPFocus = 1
    model.Params.Cuts = 2


# ============================================================================
#  Path recovery helpers
# ============================================================================

def _path_from_selected_vertices(G: nx.Graph, sel: Set[Node]) -> List[Node]:
    """Order a selected vertex set into a path sequence, if it induces one."""
    if not sel:
        return []
    H = G.subgraph(sel)
    if H.number_of_nodes() == 1:
        return list(sel)
    if not nx.is_connected(H):
        return []
    degs = dict(H.degree())
    if any(d > 2 for d in degs.values()):
        return []
    ends = [v for v, d in degs.items() if d == 1]
    if len(ends) != 2:
        return []
    return list(nx.shortest_path(H, ends[0], ends[1]))


def _selected_from_edge_vars(G: nx.Graph, x, tol: float = 0.5) -> Set[Node]:
    """Vertices incident to a selected ORIGINAL edge (ignores dummy edges)."""
    sel: Set[Node] = set()
    for (u, v), var in x.items():
        if u == DUMMY or v == DUMMY:
            continue
        if var.X > tol:
            sel.add(u)
            sel.add(v)
    return sel


# ============================================================================
#  Matsypura et al. (2019) -- walk / position-indexed model IP3c
# ============================================================================

def _build_walk_model(G: nx.Graph, T: int, time_limit: float,
                      log_path: Optional[str]) -> Tuple["gp.Model", Dict]:
    """IP3c with horizon T: timesteps t = 0..T (so at most T+1 vertices).

    Follows Marzo & Ribeiro (2021) eqs. (2.1)-(2.3), (2.6), (2.8), (2.9).
    """
    nodes = list(G.nodes())
    steps = range(T + 1)
    adj = {v: set(G.neighbors(v)) for v in nodes}

    m = gp.Model("lip_walk_ip3c")
    _base_params(m, time_limit, log_path)

    x = m.addVars(nodes, steps, vtype=GRB.BINARY, name="x")

    # (2.1) maximize number of visited vertices
    m.setObjective(gp.quicksum(x[i, t] for i in nodes for t in steps), GRB.MAXIMIZE)

    # (2.2) at most one vertex per timestep
    m.addConstrs((gp.quicksum(x[i, t] for i in nodes) <= 1 for t in steps), name="one_per_t")

    # (2.3) each vertex visited at most once
    m.addConstrs((gp.quicksum(x[i, t] for t in steps) <= 1 for i in nodes), name="once")

    # (2.6) the walk cannot be interrupted and restart later
    m.addConstrs(
        (gp.quicksum(x[i, t] for i in nodes) <= gp.quicksum(x[i, t - 1] for i in nodes)
         for t in range(1, T + 1)),
        name="contig",
    )

    # (2.8) aggregated adjacency: if i is at time t, then a NON-neighbor of i
    #       cannot be at time t+1.  (j = i is included; harmless, implied by (2.3).)
    for i in nodes:
        non_nbrs = [j for j in nodes if j not in adj[i]]
        for t in range(T):
            m.addConstr(
                gp.quicksum(x[j, t + 1] for j in non_nbrs) <= 1 - x[i, t],
                name=f"adj_{i}_{t}",
            )

    # (2.9) aggregated no-shortcut: if i is at time t, no NEIGHBOR of i may
    #       appear at any time >= t+2.  Quantified over ORDERED pairs (i,j) in E.
    for (u, v) in G.edges():
        for (i, j) in ((u, v), (v, u)):
            for t in range(T - 1):
                m.addConstr(
                    gp.quicksum(x[j, tau] for tau in range(t + 2, T + 1)) <= 1 - x[i, t],
                    name=f"noshort_{i}_{j}_{t}",
                )

    m.update()
    return m, {"x": x, "nodes": nodes, "T": T}


def solve_walk(G: nx.Graph, time_limit: float = 3600.0, instance_name: str = "",
               log_path: Optional[str] = None, T_start: Optional[int] = None,
               T_step: int = 5, iterative: bool = True) -> LitResult:
    """Matsypura et al. (2019) IP3c, solved with their iterative horizon scheme.

    The horizon T is valid at |V| - 1.  Following the authors (as restated by
    Marzo & Ribeiro 2021), we start from T = diam(G) + 1 and increase T until
    the optimum for that horizon is strictly smaller than the number of
    available timesteps (T + 1), at which point the horizon is not binding and
    the incumbent is optimal for the original problem.
    """
    t0 = time.time()
    n = G.number_of_nodes()
    res = LitResult(instance_name=instance_name, model="walk",
                    num_vertices=n, num_edges=G.number_of_edges())

    T_max = max(1, n - 1)
    if T_start is None:
        # diameter lower bound on the horizon (finite over components)
        try:
            comps = [G.subgraph(c) for c in nx.connected_components(G)]
            diam = max((nx.diameter(H) for H in comps if H.number_of_nodes() > 1), default=1)
        except Exception:
            diam = 1
        T = min(T_max, max(1, diam + 1))
    else:
        T = min(T_max, max(1, T_start))

    if not iterative:
        T = T_max

    best: Optional[LitResult] = None
    iters = 0
    while True:
        iters += 1
        remaining = time_limit - (time.time() - t0)
        if remaining <= 1.0:
            break
        try:
            m, data = _build_walk_model(G, T, remaining, log_path)
            m.optimize()
        except gp.GurobiError as err:
            # A later, larger horizon failed to build (e.g. a size-limited
            # license).  Keep the best result from completed iterations
            # rather than discarding it.
            if best is not None:
                best.note = f"horizon growth stopped: {err}"
                break
            raise

        obj = m.ObjVal if m.SolCount > 0 else None
        ub = m.ObjBound if m.Status != GRB.INFEASIBLE else None

        cur = LitResult(
            instance_name=instance_name, model="walk", num_vertices=n,
            num_edges=G.number_of_edges(), model_vars=m.NumVars,
            model_constrs=m.NumConstrs, objective=obj, best_bound=ub,
            solve_time=time.time() - t0, status=m.Status, horizon_T=T,
            iterations=iters,
        )
        if m.SolCount > 0:
            x = data["x"]
            seq: List[Tuple[int, Node]] = []
            for i in data["nodes"]:
                for t in range(T + 1):
                    if x[i, t].X > 0.5:
                        seq.append((t, i))
            seq.sort()
            path = [i for _, i in seq]
            cur.path = path
            cur.path_length = len(path)
            cur.path_valid = verify_induced_path(G, path) if path else False
        best = cur
        m.dispose()

        # Horizon not binding => optimal for the original problem.
        if obj is None or obj <= T or T >= T_max or cur.status != GRB.OPTIMAL:
            break
        T = min(T_max, T + T_step)

    if best is None:
        res.note = "no iteration completed within the time limit"
        res.solve_time = time.time() - t0
        return res

    # If the search stopped at a non-maximal horizon without proving the
    # horizon is slack, the true upper bound is |V|, not the horizon bound.
    if best.status == GRB.OPTIMAL and best.objective is not None \
            and best.horizon_T is not None and best.objective <= best.horizon_T:
        best.best_bound = best.objective          # proven optimal
    elif best.best_bound is not None and best.horizon_T is not None \
            and best.horizon_T < T_max:
        best.best_bound = float(n)                # horizon may be binding
    best.mip_gap = _gap_percent(best.objective, best.best_bound)
    best.solve_time = time.time() - t0
    return best


# ============================================================================
#  Augmented graph shared by the edge-variable models
# ============================================================================

def _augmented(G: nx.Graph) -> nx.Graph:
    """G* = (V u {s}, E u {sv : v in V})."""
    Gs = nx.Graph()
    Gs.add_nodes_from(G.nodes())
    Gs.add_node(DUMMY)
    Gs.add_edges_from(G.edges())
    for v in G.nodes():
        Gs.add_edge(DUMMY, v)
    return Gs


def _ekey(u, v) -> Edge:
    return (u, v) if str(u) <= str(v) else (v, u)


# ============================================================================
#  Bokler et al. (2020) -- edge model + lazy cut constraints
# ============================================================================

def solve_bokler(G: nx.Graph, time_limit: float = 3600.0, instance_name: str = "",
                 log_path: Optional[str] = None, node_vars: bool = True,
                 cliques: bool = False) -> LitResult:
    """Bokler et al. (2020) ILP_Cut, eqs. (1a)-(1d) + lazy (2a) [+ cliques (3)].

    ``node_vars=True`` reproduces their best-performing variant C^n_int:
    y_v = 1/2 sum_{e in delta*(v)} x_e is integral and x is relaxed to [0,1].
    The objective is converted from edges to VERTICES on return.
    """
    t0 = time.time()
    n = G.number_of_nodes()
    Gs = _augmented(G)
    orig_edges = [_ekey(u, v) for u, v in G.edges()]
    all_edges = [_ekey(u, v) for u, v in Gs.edges()]

    m = gp.Model("lip_bokler_cut")
    _base_params(m, time_limit, log_path)
    m.Params.LazyConstraints = 1

    vtype = GRB.CONTINUOUS if node_vars else GRB.BINARY
    x = m.addVars(all_edges, lb=0.0, ub=1.0, vtype=vtype, name="x")

    # (1a) maximize number of ORIGINAL edges on the path
    m.setObjective(gp.quicksum(x[e] for e in orig_edges), GRB.MAXIMIZE)

    # (1b) exactly two edges incident with the dummy root
    m.addConstr(gp.quicksum(x[_ekey(DUMMY, v)] for v in G.nodes()) == 2, name="root")

    # (1c) 2 x_e <= sum_{f in delta*({u,v})} x_f <= 2   for every ORIGINAL edge
    for (u, v) in orig_edges:
        cut_pair = []
        for w in Gs.neighbors(u):
            if w != v:
                cut_pair.append(x[_ekey(u, w)])
        for w in Gs.neighbors(v):
            if w != u:
                cut_pair.append(x[_ekey(v, w)])
        s_expr = gp.quicksum(cut_pair)
        m.addConstr(2 * x[_ekey(u, v)] <= s_expr, name=f"deg_lo_{u}_{v}")
        m.addConstr(s_expr <= 2, name=f"deg_hi_{u}_{v}")

    y = None
    if node_vars:
        # y_v = 1/2 sum_{e in delta*(v)} x_e , y binary, x relaxed
        y = m.addVars(list(G.nodes()), vtype=GRB.BINARY, name="y")
        for v in G.nodes():
            m.addConstr(
                2 * y[v] == gp.quicksum(x[_ekey(v, w)] for w in Gs.neighbors(v)),
                name=f"ydef_{v}",
            )

    # (3) clique constraints, added upfront (Bron-Kerbosch), optional
    n_cliques = 0
    if cliques:
        for Q in nx.find_cliques(G):
            if len(Q) >= 3:
                m.addConstr(
                    gp.quicksum(x[_ekey(a, b)] for a, b in itertools.combinations(Q, 2)
                                if G.has_edge(a, b)) <= 1,
                    name=f"clq_{n_cliques}",
                )
                n_cliques += 1

    m.update()
    m._x = x
    m._Gs = Gs
    m._nlazy = 0

    def _cb(model, where):
        if where != GRB.Callback.MIPSOL:
            return
        xv = model.cbGetSolution(model._x)
        Gsl = model._Gs
        H = nx.Graph()
        H.add_nodes_from(Gsl.nodes())
        for e, val in xv.items():
            if val > 0.5:
                H.add_edge(*e)
        active = {v for v in H.nodes() if H.degree(v) > 0}
        if DUMMY not in active:
            return
        comp_s = nx.node_connected_component(H, DUMMY)
        for comp in nx.connected_components(H.subgraph(active)):
            if DUMMY in comp:
                continue
            W = set(comp) - {DUMMY}
            if not W:
                continue
            cutW = [ _ekey(a, b) for a, b in Gsl.edges()
                     if (a in W) != (b in W) ]
            for v in W:
                dv = [ _ekey(v, w) for w in Gsl.neighbors(v) ]
                # (2a) sum_{delta*(v)} x <= sum_{delta*(W)} x
                model.cbLazy(gp.quicksum(model._x[e] for e in dv)
                             <= gp.quicksum(model._x[e] for e in cutW))
                model._nlazy += 1

    m.optimize(_cb)

    edge_obj = m.ObjVal if m.SolCount > 0 else None
    edge_ub = m.ObjBound

    res = LitResult(instance_name=instance_name,
                    model="bokler" + ("_n" if node_vars else "") + ("_c" if cliques else ""),
                    num_vertices=n, num_edges=G.number_of_edges(),
                    model_vars=m.NumVars, model_constrs=m.NumConstrs,
                    lazy_cuts=m._nlazy, status=m.Status,
                    solve_time=time.time() - t0)

    if m.SolCount > 0:
        sel = _selected_from_edge_vars(G, x)
        path = _path_from_selected_vertices(G, sel)
        res.path = path
        res.path_length = len(path)
        res.path_valid = verify_induced_path(G, path) if path else False
        # edges -> vertices.  With node variables the edge vars are continuous,
        # so round to the nearest integer; prefer the verified path length.
        if res.path_valid and res.path_length > 0:
            res.objective = float(res.path_length)
        elif edge_obj and edge_obj > 0:
            res.objective = float(int(round(edge_obj)) + 1)
        else:
            res.objective = float(len(sel))
    if edge_ub is not None and math.isfinite(edge_ub):
        # Convert the edge bound to vertices and clamp at |V|: no induced path
        # can contain more than n vertices, so a larger bound is meaningless.
        res.best_bound = min(float(edge_ub) + 1.0, float(n))
    res.mip_gap = _gap_percent(res.objective, res.best_bound)
    m.dispose()
    return res


# ============================================================================
#  Marzo et al. (2022) -- cec and cut
# ============================================================================

def _build_marzo_core(G: nx.Graph, time_limit: float, log_path: Optional[str],
                      cliques: bool = False):
    """Shared core of `cec` and `cut`: eqs. (1)-(3), (5)-(8) [+ (12)]."""
    Gs = _augmented(G)
    all_edges = [_ekey(u, v) for u, v in Gs.edges()]

    m = gp.Model("lip_marzo")
    _base_params(m, time_limit, log_path)
    m.Params.LazyConstraints = 1

    y = m.addVars(list(G.nodes()) + [DUMMY], vtype=GRB.BINARY, name="y")
    x = m.addVars(all_edges, vtype=GRB.BINARY, name="x")

    # (1) maximize selected vertices (dummy excluded)
    m.setObjective(gp.quicksum(y[v] for v in G.nodes()), GRB.MAXIMIZE)

    # (2) degree two for every selected vertex
    for v in G.nodes():
        m.addConstr(gp.quicksum(x[_ekey(v, w)] for w in Gs.neighbors(v)) == 2 * y[v],
                    name=f"deg_{v}")

    # (3) exactly two edges at the dummy vertex
    m.addConstr(gp.quicksum(x[_ekey(DUMMY, v)] for v in G.nodes()) == 2, name="root")

    # (5) x_e <= y_v for every v and every incident edge
    for v in G.nodes():
        for w in Gs.neighbors(v):
            m.addConstr(x[_ekey(v, w)] <= y[v], name=f"xy_{v}_{w}")

    # (6) x_e >= y_u + y_v - 1 for ORIGINAL edges  (this is what forces "induced")
    for (u, v) in G.edges():
        m.addConstr(x[_ekey(u, v)] >= y[u] + y[v] - 1, name=f"ind_{u}_{v}")

    # (12) vertex clique inequalities, optional
    if cliques:
        k = 0
        for Q in nx.find_cliques(G):
            if len(Q) >= 3:
                m.addConstr(gp.quicksum(y[v] for v in Q) <= 2, name=f"clq_{k}")
                k += 1

    m.update()
    m._x, m._y, m._Gs, m._G = x, y, Gs, G
    m._nlazy = 0
    return m


def solve_marzo(G: nx.Graph, variant: str = "cut", time_limit: float = 3600.0,
                instance_name: str = "", log_path: Optional[str] = None,
                cliques: bool = False) -> LitResult:
    """Marzo et al. (2022).  ``variant='cut'`` -> eq. (9); ``'cec'`` -> eq. (4)."""
    if variant not in ("cut", "cec"):
        raise ValueError("variant must be 'cut' or 'cec'")
    t0 = time.time()
    m = _build_marzo_core(G, time_limit, log_path, cliques=cliques)

    if variant == "cut":
        def _cb(model, where):
            if where != GRB.Callback.MIPSOL:
                return
            xv = model.cbGetSolution(model._x)
            yv = model.cbGetSolution(model._y)
            Gsl = model._Gs
            H = nx.Graph()
            H.add_nodes_from(Gsl.nodes())
            for e, val in xv.items():
                if val > 0.5:
                    H.add_edge(*e)
            if DUMMY not in H or H.degree(DUMMY) == 0:
                return
            reach = nx.node_connected_component(H, DUMMY)
            for v in model._G.nodes():
                if yv.get(v, 0.0) > 0.5 and v not in reach:
                    S = {u for u in nx.node_connected_component(H, v)} - {DUMMY}
                    cutS = [_ekey(a, b) for a, b in Gsl.edges() if (a in S) != (b in S)]
                    # (9) sum_{delta(S)} x >= 2 y_v
                    model.cbLazy(gp.quicksum(model._x[e] for e in cutS)
                                 >= 2 * model._y[v])
                    model._nlazy += 1
    else:
        def _cb(model, where):
            if where != GRB.Callback.MIPSOL:
                return
            yv = model.cbGetSolution(model._y)
            sel = [v for v in model._G.nodes() if yv.get(v, 0.0) > 0.5]
            H = model._G.subgraph(sel)
            # (4) sum_{v in C} y_v <= |C| - 1 for every cycle C found
            try:
                cycles = nx.cycle_basis(H)
            except Exception:
                cycles = []
            for C in cycles:
                if len(C) >= 3:
                    model.cbLazy(gp.quicksum(model._y[v] for v in C) <= len(C) - 1)
                    model._nlazy += 1

    m.optimize(_cb)

    res = LitResult(instance_name=instance_name,
                    model=variant + ("_c" if cliques else ""),
                    num_vertices=G.number_of_nodes(), num_edges=G.number_of_edges(),
                    model_vars=m.NumVars, model_constrs=m.NumConstrs,
                    lazy_cuts=m._nlazy, status=m.Status,
                    solve_time=time.time() - t0)

    if m.SolCount > 0:
        res.objective = float(m.ObjVal)
        sel = {v for v in G.nodes() if m._y[v].X > 0.5}
        path = _path_from_selected_vertices(G, sel)
        res.path = path
        res.path_length = len(path)
        res.path_valid = verify_induced_path(G, path) if path else False
    if m.ObjBound is not None and math.isfinite(m.ObjBound):
        res.best_bound = min(float(m.ObjBound), float(G.number_of_nodes()))
    res.mip_gap = _gap_percent(res.objective, res.best_bound)
    m.dispose()
    return res


# ============================================================================
#  Dispatch + CLI
# ============================================================================

MODELS = ("walk", "bokler", "cec", "cut")


def solve_literature(G: nx.Graph, model: str, time_limit: float = 3600.0,
                     instance_name: str = "", log_path: Optional[str] = None,
                     cliques: bool = False, node_vars: bool = True) -> LitResult:
    """Dispatch, converting solver-capacity errors into a recorded result.

    A size-limited (trial) Gurobi license cannot build the larger models; we
    record that as a note instead of aborting the whole experiment sweep.
    """
    try:
        return _solve_literature_inner(G, model, time_limit, instance_name,
                                       log_path, cliques, node_vars)
    except gp.GurobiError as err:
        return LitResult(instance_name=instance_name, model=model,
                         num_vertices=G.number_of_nodes(),
                         num_edges=G.number_of_edges(),
                         note=f"GurobiError: {err}")


def _solve_literature_inner(G: nx.Graph, model: str, time_limit: float,
                            instance_name: str, log_path: Optional[str],
                            cliques: bool, node_vars: bool) -> LitResult:
    if model == "walk":
        return solve_walk(G, time_limit, instance_name, log_path)
    if model == "bokler":
        return solve_bokler(G, time_limit, instance_name, log_path,
                            node_vars=node_vars, cliques=cliques)
    if model in ("cec", "cut"):
        return solve_marzo(G, model, time_limit, instance_name, log_path,
                           cliques=cliques)
    raise ValueError(f"unknown model {model!r}; choose from {MODELS}")


def main() -> None:
    ap = argparse.ArgumentParser(
        description="Literature MIP formulations for the longest induced path problem")
    ap.add_argument("graph", help="path to instance file")
    ap.add_argument("--model", required=True, choices=MODELS)
    ap.add_argument("--total_time_limit", type=float, default=3600.0)
    ap.add_argument("--cliques", action="store_true",
                    help="add clique inequalities (bokler/cec/cut)")
    ap.add_argument("--no_node_vars", action="store_true",
                    help="bokler: use binary edge variables instead of node variables")
    ap.add_argument("--excel", type=str, default=None)
    ap.add_argument("--log_dir", type=str, default=None)
    args = ap.parse_args()

    G = read_graph(args.graph)
    name = Path(args.graph).name
    log_path = None
    if args.log_dir:
        Path(args.log_dir).mkdir(parents=True, exist_ok=True)
        log_path = str(Path(args.log_dir) / f"{name}_{args.model}.log")

    print(f"  {name}: n={G.number_of_nodes()} m={G.number_of_edges()} model={args.model}")
    res = solve_literature(G, args.model, args.total_time_limit, name, log_path,
                           cliques=args.cliques, node_vars=not args.no_node_vars)

    if res.note:
        print(f"    NOTE: {res.note}")
    print(f"    obj={res.objective} ub={res.best_bound} "
          f"gap={None if res.mip_gap is None else round(res.mip_gap, 2)}% "
          f"time={res.solve_time:.1f}s valid={res.path_valid} "
          f"vars={res.model_vars} constrs={res.model_constrs} lazy={res.lazy_cuts}")

    if args.excel:
        import pandas as pd
        row = {k: v for k, v in res.__dict__.items() if k != "path"}
        p = Path(args.excel)
        p.parent.mkdir(parents=True, exist_ok=True)
        df_new = pd.DataFrame([row])
        if p.exists():
            try:
                df_old = pd.read_excel(p)
                # Align columns before concatenating.  Without this, pandas
                # emits a FutureWarning whenever one frame has an all-NA
                # column (e.g. `note`, which is empty on successful runs).
                cols = list(dict.fromkeys(list(df_old.columns) + list(df_new.columns)))
                df_old = df_old.reindex(columns=cols)
                df_new = df_new.reindex(columns=cols)
                if df_old.dropna(how="all").empty:
                    pass                      # nothing useful to keep
                else:
                    df_new = pd.concat([df_old, df_new], ignore_index=True)
            except Exception:
                pass
        df_new.to_excel(p, index=False)
        print(f"    results -> {p}")


if __name__ == "__main__":
    main()
