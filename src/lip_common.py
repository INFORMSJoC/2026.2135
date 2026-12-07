from __future__ import annotations

"""
Shared utilities for Longest Induced Path solvers.

This module contains common functionality used by both CUT and FLOW formulations:
  - Graph I/O (read_graph)
  - Basic helpers (canonical edges, path verification, eccentricity)
  - Heuristic warm start (multi-strategy greedy/backtracking)
  - Valid inequality enumeration (induced 4-cycles, common-neighbor pairs)

Dependencies: networkx
"""

import random as _random
import time as _time
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, FrozenSet, Hashable, List, Optional, Sequence, Set, Tuple

import networkx as nx

Node = Hashable
Edge = Tuple[Node, Node]


# ============================================================================
#  Graph I/O
# ============================================================================

def read_graph(filepath: str) -> nx.Graph:
    """Read a graph from file.  Three formats are supported, auto-detected
    by file extension:

    *.graphml / *.xml
        Standard GraphML.  Loaded via ``networkx.read_graphml``.

    *.dat / *.edgelist / anything else with a numeric first token on line 1
        Edge-list with header::

            line 1: n m
            next m lines: u v   (integer node IDs, 0-based or 1-based)

    Plain edge-list (no header, or header cannot be parsed as "int int")
        One edge ``u v`` per line.  Nodes are integer-relabeled 0 … |V|-1.
    """
    ext = Path(filepath).suffix.lower()

    if ext not in (".dat", ".edgelist", ".txt", ".csv", ""):
        try:
            with open(filepath, "r", encoding="utf-8", errors="ignore") as _fh:
                _head = _fh.read(60).lstrip()
            if _head.startswith("<?xml") or _head.startswith("<graphml"):
                ext = ".graphml"
        except Exception:
            pass
    if ext in (".graphml", ".xml"):
        G_raw = nx.read_graphml(filepath)
        G = nx.Graph(G_raw)
        G.remove_edges_from(nx.selfloop_edges(G))
        mapping = {n: i for i, n in enumerate(sorted(G.nodes(), key=str))}
        return nx.relabel_nodes(G, mapping)

    with open(filepath, "r", encoding="utf-8") as fh:
        lines = [ln for ln in fh if ln.strip()]

    if not lines:
        return nx.Graph()

    tokens0 = lines[0].split()
    has_header = (
        len(tokens0) == 2
        and all(t.lstrip("-").isdigit() for t in tokens0)
    )

    if has_header:
        n, m = int(tokens0[0]), int(tokens0[1])
        edge_lines = lines[1:]
        G = nx.Graph()
        G.add_nodes_from(range(n))
        for ln in edge_lines:
            parts = ln.split()
            u, v = int(parts[0]), int(parts[1])
            G.add_edge(u, v)
        if G.number_of_nodes() != n:
            raise ValueError(
                f"Expected {n} nodes but graph has {G.number_of_nodes()}."
            )
        if G.number_of_edges() != m:
            raise ValueError(
                f"Expected {m} edges but graph has {G.number_of_edges()}."
            )
        return G
    else:
        G = nx.Graph()
        for ln in lines:
            parts = ln.split()
            if len(parts) >= 2:
                G.add_edge(int(parts[0]), int(parts[1]))
        mapping = {n: i for i, n in enumerate(sorted(G.nodes()))}
        return nx.relabel_nodes(G, mapping)


# ============================================================================
#  Basic helpers
# ============================================================================

def _canon_edge(u: Node, v: Node) -> Edge:
    """Return the canonical (sorted) form of an undirected edge."""
    try:
        return (u, v) if u <= v else (v, u)
    except TypeError:
        return (u, v) if str(u) <= str(v) else (v, u)


def verify_induced_path(G: nx.Graph, path: Sequence[Node]) -> bool:
    """Check whether *path* is a valid simple induced path in G."""
    if not path:
        return True
    if len(set(path)) != len(path):
        return False
    for i in range(len(path) - 1):
        if not G.has_edge(path[i], path[i + 1]):
            return False
    for i in range(len(path)):
        for j in range(i + 2, len(path)):
            if G.has_edge(path[i], path[j]):
                return False
    return True


def path_to_edge_set(path: Sequence[Node]) -> Set[Edge]:
    """Return the set of canonical edges along *path*."""
    return {_canon_edge(path[i], path[i + 1]) for i in range(len(path) - 1)}


def eccentricity_safe(G: nx.Graph) -> Dict[Node, int]:
    """Return eccentricities, component-wise for disconnected graphs."""
    if G.number_of_nodes() == 0:
        return {}
    if nx.is_connected(G):
        return nx.eccentricity(G)
    ecc: Dict[Node, int] = {}
    for comp in nx.connected_components(G):
        H = G.subgraph(comp)
        ecc.update(nx.eccentricity(H))
    return ecc


# ============================================================================
#  Heuristic warm start
# ============================================================================

def _get_eligible(
    G: nx.Graph,
    path_set: Set[Node],
    path_interior: Set[Node],
    endpoint: Node,
    adj: Dict[Node, Set[Node]],
) -> List[Node]:
    """Neighbors of *endpoint* eligible to extend the current induced path."""
    nbrs = adj[endpoint]
    return [
        w
        for w in nbrs
        if w not in path_set and adj[w].isdisjoint(path_interior)
    ]


def _extend_greedy(
    G: nx.Graph,
    start: Node,
    score_fn,
    adj: Dict[Node, Set[Node]],
    n_nodes: int,
) -> List[Node]:
    """Greedy forward extension from *start* using *score_fn*."""
    path = [start]
    path_set = {start}
    path_interior: Set[Node] = set()
    while True:
        if len(path) == n_nodes:
            break
        endpoint = path[-1]
        eligible = _get_eligible(G, path_set, path_interior, endpoint, adj)
        if not eligible:
            break
        best_w = max(
            eligible,
            key=lambda w: score_fn(G, path_set, path_interior, endpoint, w),
        )
        path_interior.add(endpoint)
        path.append(best_w)
        path_set.add(best_w)
    return path


def _extend_backtrack(
    G: nx.Graph,
    start: Node,
    score_fn,
    budget: int = 200,
    adj: Optional[Dict[Node, Set[Node]]] = None,
    n_nodes: int = 0,
) -> List[Node]:
    """Score-guided DFS with limited back-tracking."""
    path = [start]
    path_set = {start}
    path_interior: Set[Node] = set()
    stack: List[List[Node]] = []
    best = list(path)
    bt = 0

    while True:
        if len(path) == n_nodes:
            best = list(path)
            break
        endpoint = path[-1]
        eligible = _get_eligible(G, path_set, path_interior, endpoint, adj)
        eligible.sort(
            key=lambda w: score_fn(G, path_set, path_interior, endpoint, w),
            reverse=True,
        )
        if eligible:
            stack.append(eligible[1:])
            path_interior.add(endpoint)
            path.append(eligible[0])
            path_set.add(eligible[0])
            if len(path) > len(best):
                best = list(path)
        else:
            found = False
            while stack and bt < budget:
                bt += 1
                removed = path.pop()
                path_set.discard(removed)
                if path:
                    path_interior.discard(path[-1])
                alts = stack.pop()
                cint = set(path[:-1]) if path else set()
                valid = [
                    w
                    for w in alts
                    if w not in path_set and adj[w].isdisjoint(cint)
                ]
                if valid:
                    stack.append(valid[1:])
                    if path:
                        path_interior = set(path[:-1])
                        path_interior.add(path[-1])
                    path.append(valid[0])
                    path_set = set(path)
                    path_interior = set(path[:-1])
                    if len(path) > len(best):
                        best = list(path)
                    found = True
                    break
            if not found or bt >= budget:
                break
    return best


def _deep_restart(
    G: nx.Graph,
    start: Node,
    score_fn,
    n_restarts: int = 60,
    bt_per: int = 200,
    adj: Optional[Dict[Node, Set[Node]]] = None,
    n_nodes: int = 0,
) -> List[Node]:
    """Deep restart: truncate the current best path and regrow."""
    best = _extend_backtrack(
        G, start, score_fn, budget=300, adj=adj, n_nodes=n_nodes
    )
    if len(best) == n_nodes:
        return best

    for r in range(n_restarts):
        if len(best) < 5:
            break
        rng = _random.Random(r * 31 + int(start) * 97)
        cut = rng.randint(2, max(2, len(best) - 2))
        prefix = best[: cut + 1]

        noise = 0.3 + rng.random() * 0.7
        r_rng = _random.Random(r * 13 + int(start) * 53)

        def _make_rs(base, rr, nn):
            def _rs(G_, ps, pi, ep, w):
                return base(G_, ps, pi, ep, w) + rr.random() * nn
            return _rs

        rscore = _make_rs(score_fn, r_rng, noise)

        path = list(prefix)
        path_set = set(path)
        path_interior = set(path[:-1])
        stack: List[List[Node]] = []
        bt = 0

        while True:
            if len(path) == n_nodes:
                best = list(path)
                break
            ep = path[-1]
            elig = _get_eligible(G, path_set, path_interior, ep, adj)
            elig.sort(
                key=lambda w: rscore(G, path_set, path_interior, ep, w),
                reverse=True,
            )
            if elig:
                stack.append(elig[1:])
                path_interior.add(ep)
                path.append(elig[0])
                path_set.add(elig[0])
                if len(path) > len(best):
                    best = list(path)
            else:
                found = False
                while stack and bt < bt_per:
                    bt += 1
                    path.pop()
                    path_set = set(path)
                    path_interior = set(path[:-1]) if path else set()
                    if len(path) <= len(prefix):
                        stack = stack[: max(0, len(prefix) - 1)]
                        break
                    alts = stack.pop()
                    valid = [
                        w
                        for w in alts
                        if w not in path_set
                        and adj[w].isdisjoint(path_interior)
                    ]
                    if valid:
                        stack.append(valid[1:])
                        path_interior.add(path[-1])
                        path.append(valid[0])
                        path_set.add(valid[0])
                        path_interior = set(path[:-1])
                        if len(path) > len(best):
                            best = list(path)
                        found = True
                        break
                if not found or bt >= bt_per:
                    break
        if len(best) == n_nodes:
            return best
    return best


# -- Scoring functions for the heuristic --

def _score_ecc(ecc: Dict[Node, int]):
    """Prefer high-eccentricity neighbors (far-away vertices)."""
    def _s(G, ps, pi, ep, w):
        return ecc.get(w, 0)
    return _s


def _score_future():
    """Prefer vertices with many eligible continuations (look-ahead 1)."""
    def _s(G, ps, pi, ep, w):
        return len(_get_eligible(G, ps | {w}, pi | {ep}, w, adj=None))
    return _s


def _score_future_fast(adj: Dict[Node, Set[Node]]):
    """Same as _score_future but uses precomputed adjacency."""
    def _s(G, ps, pi, ep, w):
        new_ps = ps | {w}
        new_pi = pi | {ep}
        count = 0
        for z in adj[w]:
            if z not in new_ps and adj[z].isdisjoint(new_pi):
                count += 1
        return count
    return _s


def _score_minblock(all_nodes: Set[Node], adj: Dict[Node, Set[Node]]):
    """Prefer vertices that block the fewest remaining vertices."""
    def _s(G, ps, pi, ep, w):
        remaining = all_nodes - ps - {w}
        blocked = 0
        for z in adj[w]:
            if z in remaining and adj[z].isdisjoint(pi):
                blocked += 1
        return -blocked
    return _s


def heuristic_fixed_start(
    G: nx.Graph,
    start: Node,
    ecc: Dict[Node, int],
    adj: Dict[Node, Set[Node]],
    n_nodes: int,
) -> List[Node]:
    """Multi-strategy heuristic for one fixed start vertex."""
    all_nodes = set(G.nodes())
    strategies = [
        _score_ecc(ecc),
        _score_future_fast(adj),
        _score_minblock(all_nodes, adj),
    ]
    best_path = [start]

    # --- Phase 1: pure greedy ---
    for sf in strategies:
        p = _extend_greedy(G, start, sf, adj, n_nodes)
        if len(p) > len(best_path):
            best_path = p
        if len(best_path) == n_nodes:
            return best_path

    # --- Phase 2: randomised greedy ---
    base = _score_future_fast(adj)
    for seed in range(5):
        rng = _random.Random(seed + 1000 * int(start))

        def _make_rand(b, r):
            def _rs(G_, ps, pi, ep, w):
                return b(G_, ps, pi, ep, w) + r.random() * 0.5
            return _rs

        p = _extend_greedy(G, start, _make_rand(base, rng), adj, n_nodes)
        if len(p) > len(best_path):
            best_path = p
        if len(best_path) == n_nodes:
            return best_path

    # --- Phase 3: back-tracking ---
    for sf in strategies:
        p = _extend_backtrack(
            G, start, sf, budget=300, adj=adj, n_nodes=n_nodes
        )
        if len(p) > len(best_path):
            best_path = p
        if len(best_path) == n_nodes:
            return best_path

    # --- Phase 4: deep restart ---
    for sf in strategies:
        p = _deep_restart(
            G, start, sf, n_restarts=60, bt_per=200, adj=adj,
            n_nodes=n_nodes,
        )
        if len(p) > len(best_path):
            best_path = p
        if len(best_path) == n_nodes:
            return best_path

    # --- Phase 5: prefix regrow ---
    for cut_pos in range(
        max(1, len(best_path) // 2), max(1, len(best_path) - 1)
    ):
        prefix = best_path[: cut_pos + 1]
        for sf in strategies:
            rebuilt = list(prefix)
            ps = set(rebuilt)
            pi = set(rebuilt[:-1])
            while True:
                if len(rebuilt) == n_nodes:
                    break
                ep = rebuilt[-1]
                elig = _get_eligible(G, ps, pi, ep, adj)
                if not elig:
                    break
                w = max(elig, key=lambda ww: sf(G, ps, pi, ep, ww))
                pi.add(ep)
                rebuilt.append(w)
                ps.add(w)
            if len(rebuilt) > len(best_path):
                best_path = rebuilt
            if len(best_path) == n_nodes:
                return best_path

    return best_path


@dataclass
class HeuristicWarmStart:
    path: List[Node]
    start: Optional[Node]
    terminal: Optional[Node]
    length: int
    elapsed_seconds: float = 0.0


def compute_heuristic_warm_start(
    G: nx.Graph, *, verbose: bool = True, time_limit: float = float("inf")
) -> HeuristicWarmStart:
    """Run the multi-strategy heuristic from every vertex; keep the best."""
    t0 = _time.perf_counter()

    if G.number_of_nodes() == 0:
        return HeuristicWarmStart(
            path=[], start=None, terminal=None, length=0,
            elapsed_seconds=0.0,
        )

    n_nodes = G.number_of_nodes()
    adj: Dict[Node, Set[Node]] = {u: set(G.neighbors(u)) for u in G.nodes()}
    ecc = eccentricity_safe(G)

    starts_sorted = sorted(G.nodes(), key=lambda v: -ecc.get(v, 0))

    # For bipartite graphs the DFS post-processing is highly effective,
    # so we (a) cap the main loop at 50 % of the budget AND (b) apply
    # stagnation detection: if no improvement for 150 consecutive starts,
    # stop early and hand the remaining time to post-processing.
    is_bipartite = nx.is_bipartite(G)
    main_loop_limit = time_limit * 0.5 if is_bipartite else time_limit
    stagnation_limit = 150 if is_bipartite else n_nodes  # effectively off

    best_path: List[Node] = []
    since_last_improve = 0          # consecutive starts without improvement
    if verbose:
        print(
            f"[heuristic] starting warm-start heuristic for "
            f"|V|={n_nodes} |E|={G.number_of_edges()}"
        )
        if is_bipartite:
            print(
                f"[heuristic] bipartite graph detected; main loop capped "
                f"at {main_loop_limit:.0f}s, stagnation limit "
                f"{stagnation_limit} starts"
            )
        print(
            f"[heuristic] trying {n_nodes} start vertices "
            f"(sorted by decreasing eccentricity)"
        )

    for idx, start in enumerate(starts_sorted):
        if _time.perf_counter() - t0 >= main_loop_limit:
            if verbose:
                print(
                    f"[heuristic]   main loop budget "
                    f"{main_loop_limit:.1f}s reached; "
                    f"stopping after {idx} starts"
                )
            break

        if since_last_improve >= stagnation_limit:
            if verbose:
                print(
                    f"[heuristic]   no improvement for "
                    f"{stagnation_limit} starts; "
                    f"stopping at idx={idx} "
                    f"(time={_time.perf_counter() - t0:.1f}s)"
                )
            break

        p = heuristic_fixed_start(G, start, ecc, adj, n_nodes)
        if len(p) > len(best_path) and verify_induced_path(G, p):
            best_path = list(p)
            since_last_improve = 0
            if verbose:
                print(
                    f"[heuristic]   new best: length={len(best_path)}  "
                    f"start={best_path[0]}  terminal={best_path[-1]}  "
                    f"(vertex {start}, idx={idx}, "
                    f"time={_time.perf_counter() - t0:.1f}s)"
                )
        else:
            since_last_improve += 1
            if verbose and idx % 50 == 0 and idx > 0:
                print(
                    f"[heuristic]   progress: {idx}/{n_nodes} starts  "
                    f"best={len(best_path)}  "
                    f"time={_time.perf_counter() - t0:.1f}s"
                )
        if len(best_path) == n_nodes:
            if verbose:
                print("[heuristic]   Hamiltonian induced path found; stopping early")
            break

    if not best_path:
        v0 = next(iter(G.nodes()))
        best_path = [v0]
        if verbose:
            print(f"[heuristic] fallback to singleton at vertex {v0}")

    # --- Bipartite post-processing (uses remaining time budget) ---
    remaining = time_limit - (_time.perf_counter() - t0)
    if remaining > 1.0 and nx.is_bipartite(G) and len(best_path) < n_nodes:
        if verbose:
            print(
                f"[heuristic] graph is bipartite with {remaining:.1f}s remaining "
                f"; running bipartite post-processing"
            )
        bp = _bipartite_post_process(
            G, best_path, adj,
            time_limit=remaining,
            verbose=verbose,
        )
        if len(bp) > len(best_path) and verify_induced_path(G, bp):
            best_path = bp

    # --- Dense-graph CP-SAT post-processing (optional, uses remaining time) ---
    remaining = time_limit - (_time.perf_counter() - t0)
    density = 2.0 * G.number_of_edges() / (n_nodes * (n_nodes - 1)) if n_nodes > 1 else 0.0
    if remaining > 5.0 and density > 0.4 and n_nodes <= 250 and len(best_path) < n_nodes:
        cp_result = _cpsat_post_process(
            G, best_path, time_limit=remaining, verbose=verbose,
        )
        if cp_result is not None and len(cp_result) > len(best_path):
            if verify_induced_path(G, cp_result):
                best_path = cp_result

    elapsed = _time.perf_counter() - t0
    if verbose:
        print(
            f"[heuristic] warm-start complete: "
            f"length={len(best_path)}  "
            f"start={best_path[0]}  terminal={best_path[-1]}  "
            f"total_time={elapsed:.2f}s"
        )
        print(f"[heuristic] warm-start path: {best_path}")

    return HeuristicWarmStart(
        path=best_path,
        start=best_path[0],
        terminal=best_path[-1],
        length=len(best_path),
        elapsed_seconds=elapsed,
    )


# ============================================================================
#  Bipartite post-processing
# ============================================================================

def _bipartite_dfs_trial(
    start: Node,
    adj: Dict[Node, Set[Node]],
    L: Set[Node],
    R: Set[Node],
    rng: _random.Random,
    bt_budget: int = 5000,
    anti_future: bool = True,
) -> List[Node]:
    """Single randomised DFS trial with bipartite-aware scoring.

    When *anti_future* is True the scoring function **penalizes** vertices
    with many eligible continuations.  This counter-intuitive strategy
    forces the search into structurally different regions of the graph
    that the standard look-ahead scoring never explores, and empirically
    breaks through local-optima traps on regular bipartite graphs such
    as hypercubes and toroidal grids.
    """
    path: List[Node] = [start]
    path_set: Set[Node] = {start}
    path_interior: Set[Node] = set()
    stack: List[List[Node]] = []
    best: List[Node] = [start]
    bt = 0

    while True:
        ep = path[-1]
        target = R if ep in L else L

        eligible: List[Tuple[Node, float]] = []
        for w in adj[ep]:
            if w in path_set or w not in target:
                continue
            if not adj[w].isdisjoint(path_interior):
                continue
            new_ps = path_set | {w}
            new_pi = path_interior | {ep}
            next_t = L if w in R else R
            fut = sum(
                1 for z in adj[w]
                if z not in new_ps and z in next_t
                and adj[z].isdisjoint(new_pi)
            )
            sc = (-fut + rng.random() * 2.0) if anti_future \
                else (fut + rng.random() * 1.5)
            eligible.append((w, sc))

        eligible.sort(key=lambda x: -x[1])
        eligible_v = [w for w, _ in eligible]

        if eligible_v:
            stack.append(eligible_v[1:])
            path_interior.add(ep)
            path.append(eligible_v[0])
            path_set.add(eligible_v[0])
            if len(path) > len(best):
                best = list(path)
        else:
            found = False
            while stack and bt < bt_budget:
                bt += 1
                removed = path.pop()
                path_set.discard(removed)
                if path:
                    path_interior.discard(path[-1])
                alts = stack.pop()
                cint = set(path[:-1]) if path else set()
                valid = [
                    w for w in alts
                    if w not in path_set and adj[w].isdisjoint(cint)
                ]
                if valid:
                    stack.append(valid[1:])
                    if path:
                        path_interior = set(path[:-1])
                        path_interior.add(path[-1])
                    path.append(valid[0])
                    path_set = set(path)
                    path_interior = set(path[:-1])
                    if len(path) > len(best):
                        best = list(path)
                    found = True
                    break
            if not found or bt >= bt_budget:
                break
    return best


def _bipartite_post_process(
    G: nx.Graph,
    current_best: List[Node],
    adj: Dict[Node, Set[Node]],
    *,
    time_limit: float,
    verbose: bool = True,
) -> List[Node]:
    """Run bipartite-aware randomised trials to try to improve *current_best*.

    Only called when G is bipartite and there is remaining time in the
    heuristic budget.  The original heuristic result is kept if no
    improvement is found, so this phase can never make the result worse.
    """
    try:
        L_set, R_set = nx.bipartite.sets(G)
    except (nx.AmbiguousSolution, nx.NetworkXError):
        return current_best

    L: Set[Node] = set(L_set)
    R: Set[Node] = set(R_set)
    starts = sorted(G.nodes())
    best_path = list(current_best)
    t0 = _time.perf_counter()
    n_nodes = G.number_of_nodes()
    trial = 0

    if verbose:
        print(
            f"[heuristic] bipartite post-processing: "
            f"|L|={len(L)} |R|={len(R)}  "
            f"budget={time_limit:.1f}s"
        )

    while _time.perf_counter() - t0 < time_limit:
        rng = _random.Random(trial * 37 + 999)
        start = starts[trial % len(starts)]
        anti = (trial % 4 != 1)          # mostly anti-future, some noisy-future
        bt = 3000 + (trial % 3) * 2000   # vary backtracking budget

        p = _bipartite_dfs_trial(
            start, adj, L, R, rng,
            bt_budget=bt, anti_future=anti,
        )
        if len(p) > len(best_path) and verify_induced_path(G, p):
            best_path = list(p)
            if verbose:
                print(
                    f"[heuristic]   bipartite improved: "
                    f"length={len(best_path)}  trial={trial}  "
                    f"time={_time.perf_counter() - t0:.2f}s"
                )
            if len(best_path) == n_nodes:
                break
        trial += 1

    if verbose:
        dt = _time.perf_counter() - t0
        print(
            f"[heuristic]   bipartite post-processing done: "
            f"{trial} trials in {dt:.2f}s  "
            f"best={len(best_path)}"
        )
    return best_path


# ============================================================================
#  Dense-graph CP-SAT post-processing  (optional – requires ortools)
# ============================================================================

def _cpsat_post_process(
    G: nx.Graph,
    current_best: List[Node],
    *,
    time_limit: float,
    verbose: bool = True,
) -> Optional[List[Node]]:
    """Try to improve the heuristic solution on dense graphs using CP-SAT.

    On graphs with density > 0.4 the induced-path constraint is very tight
    and greedy/backtracking heuristics often get stuck at local optima.
    Google OR-Tools' CP-SAT solver can explore the combinatorial space more
    thoroughly through constraint propagation and complete search.

    The function progressively checks feasibility for k = len(current_best)+1,
    k+2, ... until either the solver fails to improve or time runs out.

    Returns the improved path, or *None* if no improvement was found or if
    ``ortools`` is not installed (graceful fallback).
    """
    try:
        from ortools.sat.python import cp_model  # type: ignore
    except ImportError:
        if verbose:
            print(
                "[heuristic] ortools not installed; skipping CP-SAT "
                "post-processing (pip install ortools)"
            )
        return None

    nodes = list(G.nodes())
    n = len(nodes)
    node_idx = {v: i for i, v in enumerate(nodes)}

    # Pre-compute edge table for table constraints
    edges_table: List[Tuple[int, int]] = []
    for u, v in G.edges():
        edges_table.append((node_idx[u], node_idx[v]))
        edges_table.append((node_idx[v], node_idx[u]))

    t0 = _time.perf_counter()
    best_path = list(current_best)

    if verbose:
        density = 2.0 * G.number_of_edges() / (n * (n - 1)) if n > 1 else 0.0
        print(
            f"[heuristic] dense graph (density={density:.3f}) with "
            f"{time_limit:.1f}s remaining; running CP-SAT post-processing"
        )

    while True:
        elapsed = _time.perf_counter() - t0
        remaining = time_limit - elapsed
        if remaining < 3.0:
            break

        target_k = len(best_path) + 1
        per_query = min(remaining * 0.8, max(remaining / 3, 30.0))

        model = cp_model.CpModel()
        path_vars = [model.NewIntVar(0, n - 1, f"p_{i}") for i in range(target_k)]
        model.AddAllDifferent(path_vars)

        # Consecutive path vertices must be adjacent
        for i in range(target_k - 1):
            model.AddAllowedAssignments(
                [path_vars[i], path_vars[i + 1]], edges_table
            )

        # Non-consecutive path vertices must NOT be adjacent (induced)
        for i in range(target_k):
            for j in range(i + 2, target_k):
                model.AddForbiddenAssignments(
                    [path_vars[i], path_vars[j]], edges_table
                )

        # Warm-start hint from current best
        for i, v in enumerate(best_path):
            if i < target_k:
                model.AddHint(path_vars[i], node_idx[v])

        solver = cp_model.CpSolver()
        solver.parameters.max_time_in_seconds = per_query
        solver.parameters.num_workers = 4

        status = solver.Solve(model)
        if status in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            new_path = [nodes[solver.Value(path_vars[i])] for i in range(target_k)]
            if verify_induced_path(G, new_path):
                if verbose:
                    print(
                        f"[heuristic]   CP-SAT found length {target_k} "
                        f"(improved from {len(best_path)}) in "
                        f"{_time.perf_counter() - t0:.1f}s"
                    )
                best_path = new_path
                # Continue trying k+1
            else:
                if verbose:
                    print(
                        f"[heuristic]   CP-SAT returned invalid path for k={target_k}; stopping"
                    )
                break
        else:
            if verbose:
                print(
                    f"[heuristic]   CP-SAT could not find length {target_k} "
                    f"in {per_query:.1f}s; stopping"
                )
            break

    if len(best_path) > len(current_best):
        return best_path
    return None


# ============================================================================
#  Valid inequality enumeration
# ============================================================================

def enumerate_induced_four_cycles(
    adj: Dict[Node, FrozenSet[Node]],
    nodes: List[Node],
) -> List[Tuple[Node, Node, Node, Node]]:
    """Enumerate all *induced* 4-cycles in any simple graph.

    A 4-cycle (u, w1, v, w2) with edges u-w1, w1-v, v-w2, w2-u is
    induced iff the diagonals u-v and w1-w2 are both absent.

    In bipartite graphs every 4-cycle is automatically induced.
    """
    seen: Set[frozenset] = set()
    cycles: List[Tuple[Node, Node, Node, Node]] = []
    for u in nodes:
        nbrs_u = sorted(adj[u])
        for i in range(len(nbrs_u)):
            w1 = nbrs_u[i]
            for j in range(i + 1, len(nbrs_u)):
                w2 = nbrs_u[j]
                # Diagonal w1-w2 must be absent
                if w2 in adj[w1]:
                    continue
                # Common neighbors of w1 and w2, excluding u
                for v in adj[w1] & adj[w2]:
                    if v == u:
                        continue
                    # Diagonal u-v must be absent
                    if v in adj[u]:
                        continue
                    key = frozenset((u, v, w1, w2))
                    if key not in seen:
                        seen.add(key)
                        cycles.append((u, v, w1, w2))
    return cycles


def enumerate_common_neighbor_pairs(
    adj: Dict[Node, FrozenSet[Node]],
    nodes: List[Node],
) -> List[Tuple[Edge, List[Node]]]:
    """Find all vertex pairs sharing >= 2 common neighbors."""
    pair_cn: Dict[Edge, Set[Node]] = defaultdict(set)
    for w in nodes:
        nbrs = sorted(adj[w])
        for i in range(len(nbrs)):
            for j in range(i + 1, len(nbrs)):
                pair = _canon_edge(nbrs[i], nbrs[j])
                pair_cn[pair].add(w)
    return [
        (pair, sorted(cn))
        for pair, cn in pair_cn.items()
        if len(cn) >= 2
    ]
