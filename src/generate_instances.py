"""
generate_instances.py
=====================

Generator for the *extended* LIP test bed.

The 23 benchmark instances of Marzo et al. (2022) form a hard-to-solve
extended test set, but they span only four synthetic families plus one real
network.  This script produces a broader, fully reproducible test bed that
adds structurally different graph classes, including several chosen because
they match the application settings discussed in Section 1 of the paper.

Every family is generated from an explicit integer seed, so the whole test bed
is reproducible bit-for-bit on any machine:

    python src/generate_instances.py --out data/extended

Families
--------
er        Erdos-Renyi G(n, p): the classical unstructured baseline, generated
          at several densities to probe the sparse-to-dense transition that
          Section 4.5 identifies as the hard regime.
ws        Watts-Strogatz small-world: high clustering with short average path
          length; a standard model of social and infrastructure networks.
rgg       Random geometric graphs: n points uniform in the unit square joined
          within radius r.  These model wireless/sensor networks and are the
          natural setting for the network-vulnerability motivation, where the
          longest induced path measures worst-case end-to-end reach.
reg       Random d-regular graphs: constant degree isolates the effect of
          degree regularity, matching the regular-degree regime of the
          runtime analysis of Theorem 3 (see Section 4.4).
grid      Planar king/rook grids (non-toroidal): the planar counterpart of the
          toroidal instances already in the benchmark.
cube      Hypercubes Q_k: the snake-in-the-box setting; we extend beyond the
          9-cube already in the benchmark.
tree      Random trees: LIP coincides with the longest path problem here, so
          these are exactness checks rather than hard instances.
caveman   Connected caveman graphs: dense local clusters joined sparsely,
          a hard case for extension-based heuristics because each selected
          vertex blocks an entire clique.

Output format matches the existing instances: first line ``n m``, then one
edge ``u v`` per line with 0-based integer vertex ids.
"""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
from typing import Dict, List, Tuple

import networkx as nx

# ---------------------------------------------------------------------------
#  Instance specification: (family, name, builder-kwargs)
#  Sizes are chosen so the instances are challenging but not hopeless within
#  a 3,600-second budget, matching the scale of the existing benchmark.
# ---------------------------------------------------------------------------

DEFAULT_SPEC: List[Dict] = []

# --- Erdos-Renyi: three densities x two sizes x two seeds --------------------
for _n in (150, 250):
    for _p in (0.02, 0.05, 0.15):
        for _s in (0, 1):
            DEFAULT_SPEC.append(dict(family="er", n=_n, p=_p, seed=1000 + _s))

# --- Watts-Strogatz small-world ---------------------------------------------
for _n in (200, 400):
    for _k, _pr in ((4, 0.05), (6, 0.10)):
        for _s in (0, 1):
            DEFAULT_SPEC.append(dict(family="ws", n=_n, k=_k, p=_pr, seed=2000 + _s))

# --- Random geometric (wireless / sensor networks) --------------------------
for _n, _r in ((200, 0.12), (300, 0.10), (500, 0.075)):
    for _s in (0, 1):
        DEFAULT_SPEC.append(dict(family="rgg", n=_n, radius=_r, seed=3000 + _s))

# --- Random regular ----------------------------------------------------------
for _n, _d in ((200, 3), (200, 4), (300, 3)):
    for _s in (0, 1):
        DEFAULT_SPEC.append(dict(family="reg", n=_n, d=_d, seed=4000 + _s))

# --- Planar grids ------------------------------------------------------------
for _a, _b in ((15, 15), (20, 20), (25, 25)):
    DEFAULT_SPEC.append(dict(family="grid", rows=_a, cols=_b))

# --- Hypercubes ---------------------------------------------------------------
for _k in (7, 8, 10):
    DEFAULT_SPEC.append(dict(family="cube", k=_k))

# --- Random trees -------------------------------------------------------------
for _n in (200, 500):
    for _s in (0, 1):
        DEFAULT_SPEC.append(dict(family="tree", n=_n, seed=5000 + _s))

# --- Connected caveman ---------------------------------------------------------
for _cl, _sz in ((20, 8), (30, 6)):
    DEFAULT_SPEC.append(dict(family="caveman", cliques=_cl, size=_sz))


# ---------------------------------------------------------------------------
#  A small, fast preset used for cross-model validation (tests/), not for the
#  paper's experiments.  Sizes are chosen so that every formulation -- including
#  the position-indexed walk model -- fits comfortably and can be solved to
#  proven optimality in seconds.
# ---------------------------------------------------------------------------

SMALL_SPEC: List[Dict] = []
for _n in (30, 45):
    for _p in (0.06, 0.12):
        for _s in (0, 1):
            SMALL_SPEC.append(dict(family="er", n=_n, p=_p, seed=7000 + _s))
for _n in (30, 45):
    SMALL_SPEC.append(dict(family="ws", n=_n, k=4, p=0.1, seed=7100))
for _n, _r in ((40, 0.25), (60, 0.20)):
    SMALL_SPEC.append(dict(family="rgg", n=_n, radius=_r, seed=7200))
for _n, _d in ((30, 3), (40, 4)):
    SMALL_SPEC.append(dict(family="reg", n=_n, d=_d, seed=7300))
SMALL_SPEC.append(dict(family="grid", rows=6, cols=6))
SMALL_SPEC.append(dict(family="cube", k=5))
SMALL_SPEC.append(dict(family="tree", n=40, seed=7400))
SMALL_SPEC.append(dict(family="caveman", cliques=6, size=5))


# ---------------------------------------------------------------------------
#  Builders
# ---------------------------------------------------------------------------

def _relabel(G: nx.Graph) -> nx.Graph:
    G = nx.Graph(G)
    G.remove_edges_from(nx.selfloop_edges(G))
    return nx.convert_node_labels_to_integers(G, first_label=0, ordering="sorted")


def build(spec: Dict) -> Tuple[str, nx.Graph]:
    """Return (instance_name, graph) for one specification dict."""
    fam = spec["family"]

    if fam == "er":
        n, p, s = spec["n"], spec["p"], spec["seed"]
        G = nx.gnp_random_graph(n, p, seed=s)
        name = f"ER_{n}_p{str(p).replace('.', '')}_s{s % 10}"

    elif fam == "ws":
        n, k, p, s = spec["n"], spec["k"], spec["p"], spec["seed"]
        G = nx.connected_watts_strogatz_graph(n, k, p, tries=200, seed=s)
        name = f"WS_{n}_k{k}_p{str(p).replace('.', '')}_s{s % 10}"

    elif fam == "rgg":
        n, r, s = spec["n"], spec["radius"], spec["seed"]
        G = nx.random_geometric_graph(n, r, seed=s)
        name = f"RGG_{n}_r{str(r).replace('.', '')}_s{s % 10}"

    elif fam == "reg":
        n, d, s = spec["n"], spec["d"], spec["seed"]
        G = nx.random_regular_graph(d, n, seed=s)
        name = f"REG_{n}_d{d}_s{s % 10}"

    elif fam == "grid":
        a, b = spec["rows"], spec["cols"]
        G = nx.grid_2d_graph(a, b)
        name = f"GRID_{a}_{b}"

    elif fam == "cube":
        k = spec["k"]
        G = nx.hypercube_graph(k)
        name = f"CUBE_{k}"

    elif fam == "tree":
        n, s = spec["n"], spec["seed"]
        G = nx.random_labeled_tree(n, seed=s) if hasattr(nx, "random_labeled_tree") \
            else nx.random_tree(n, seed=s)
        name = f"TREE_{n}_s{s % 10}"

    elif fam == "caveman":
        c, sz = spec["cliques"], spec["size"]
        G = nx.connected_caveman_graph(c, sz)
        name = f"CAVE_{c}_{sz}"

    else:
        raise ValueError(f"unknown family {fam!r}")

    # Families that can come out disconnected are reduced to their largest
    # connected component, so every instance is a well-posed connected graph.
    # (The published benchmark's only disconnected instance is `yeast`, which
    # we retain unchanged in the original test bed.)
    if fam in ("er", "rgg", "ws") and G.number_of_nodes() > 0 and not nx.is_connected(G):
        giant = max(nx.connected_components(G), key=len)
        G = G.subgraph(giant).copy()

    G = _relabel(G)
    # Instance names carry n and m so the test bed is self-describing.
    return f"{name}_{G.number_of_nodes()}_{G.number_of_edges()}", G


def write_dat(G: nx.Graph, path: Path) -> None:
    """Write in the repository's edge-list format: header 'n m', then edges."""
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(f"{G.number_of_nodes()} {G.number_of_edges()}\n")
        for u, v in sorted(G.edges()):
            fh.write(f"{u} {v}\n")


# ---------------------------------------------------------------------------
#  Main
# ---------------------------------------------------------------------------

def main() -> None:
    ap = argparse.ArgumentParser(description="Generate the extended LIP test bed")
    ap.add_argument("--out", default="data/extended",
                    help="output directory (default: data/extended)")
    ap.add_argument("--families", nargs="*", default=None,
                    help="restrict to these families (er ws rgg reg grid cube tree caveman)")
    ap.add_argument("--max_nodes", type=int, default=None,
                    help="skip instances with more than this many vertices")
    ap.add_argument("--dry_run", action="store_true",
                    help="list what would be generated, write nothing")
    ap.add_argument("--preset", choices=("full", "small"), default="full",
                    help="'full' = paper test bed; 'small' = fast validation set")
    args = ap.parse_args()

    out = Path(args.out)
    if not args.dry_run:
        out.mkdir(parents=True, exist_ok=True)

    manifest = []
    skipped = 0
    print(f"{'instance':<34} {'n':>6} {'m':>8} {'density':>9} {'conn':>5}")
    print("-" * 68)

    spec_list = DEFAULT_SPEC if args.preset == 'full' else SMALL_SPEC
    for spec in spec_list:
        if args.families and spec["family"] not in args.families:
            continue
        name, G = build(spec)
        n, m = G.number_of_nodes(), G.number_of_edges()
        if args.max_nodes and n > args.max_nodes:
            skipped += 1
            continue
        dens = (2.0 * m) / (n * (n - 1)) if n > 1 else 0.0
        conn = nx.is_connected(G) if n > 0 else False
        print(f"{name:<34} {n:>6} {m:>8} {dens:>9.4f} {str(conn):>5}")

        if not args.dry_run:
            write_dat(G, out / f"{name}.dat")
        manifest.append(dict(name=name, family=spec["family"], n=n, m=m,
                             density=round(dens, 6), connected=bool(conn),
                             spec=spec))

    print("-" * 68)
    print(f"{len(manifest)} instances" + (f" ({skipped} skipped)" if skipped else ""))

    if not args.dry_run:
        with open(out / "manifest.json", "w", encoding="utf-8") as fh:
            json.dump(manifest, fh, indent=2)
        print(f"written to {out}/  (+ manifest.json)")


if __name__ == "__main__":
    main()
