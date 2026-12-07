"""
prepare_matsypura2019.py
========================

Build the test bed of Matsypura, Veremyev, Prokopyev, and Pasiliao (EJOR
278:546-562, 2019) from the publicly available raw network files (see
data/README.md), plus regenerated versions of their random Barabasi-Albert
classes.

Real networks (converted from the mixed raw formats):
    karate, dolphins  (MatrixMarket / edge list)
    anna, david, huck, jean  (DIMACS .col, edges deduplicated)
    sawmill  (Pajek .net)
    attiro   (GML)
    17 moviegalaxies networks  (JSON with network.nodes / network.edges)

Random classes (Section 5.2 of the paper):
    BA20  = Barabasi-Albert(n=20, m=3),  30 seeds
    BA30  = Barabasi-Albert(n=30, m=3),  30 seeds
    BA40a = Barabasi-Albert(n=40, m=2),  30 seeds
    BA40b = Barabasi-Albert(n=40, m=3),  30 seeds
The paper reports class-average edge counts of 51, 81, 76, and 111, which
match these (n, m) parameters exactly; the original seeds are not published,
so the instances are regenerated with seeds 0..29.

As in the paper, disconnected graphs are reduced to their largest connected
component.  Output format matches the repository: header ``n m``, then one
edge per line, 0-based vertex ids.

Usage (from the project root):
    python src/prepare_matsypura2019.py --data <folder with the raw files>
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

import networkx as nx


# ---------------------------------------------------------------------------
#  Readers for each raw format
# ---------------------------------------------------------------------------

def read_mtx(path: Path) -> nx.Graph:
    """MatrixMarket coordinate pattern, or a bare edge list (karate)."""
    G = nx.Graph()
    lines = [l.strip() for l in path.read_text().splitlines()
             if l.strip() and not l.startswith("%")]
    # If the first line looks like 'n n m' dims, drop it.
    first = lines[0].split()
    if len(first) == 3:
        lines = lines[1:]
    for l in lines:
        p = l.split()
        if len(p) >= 2 and p[0] != p[1]:
            G.add_edge(p[0], p[1])
    return G


def read_col(path: Path) -> nx.Graph:
    """DIMACS .col: 'e u v' lines; duplicates (both directions) collapse."""
    G = nx.Graph()
    for l in path.read_text().splitlines():
        p = l.split()
        if len(p) == 3 and p[0] == "e" and p[1] != p[2]:
            G.add_edge(p[1], p[2])
    return G


def read_pajek(path: Path) -> nx.Graph:
    """Pajek .net: *Vertices block, then *Arcs/*Edges blocks of pairs."""
    G = nx.Graph()
    mode = None
    for l in path.read_text().splitlines():
        ls = l.strip()
        if not ls:
            continue
        low = ls.lower()
        if low.startswith("*vertices"):
            mode = "v"; continue
        if low.startswith("*arcs") or low.startswith("*edges"):
            mode = "e"; continue
        if mode == "e":
            p = ls.split()
            if len(p) >= 2 and p[0] != p[1]:
                G.add_edge(p[0], p[1])
    return G


def read_gml(path: Path) -> nx.Graph:
    """GML (Attiro.txt): parse 'source X' / 'target Y' pairs inside edges."""
    txt = path.read_text()
    G = nx.Graph()
    for m in re.finditer(r"edge\s*\[\s*source\s+(\S+)\s+target\s+(\S+)", txt):
        u, v = m.group(1), m.group(2)
        if u != v:
            G.add_edge(u, v)
    return G


def read_moviegalaxies(path: Path) -> nx.Graph:
    """Moviegalaxies JSON: network.edges with source/target fields."""
    d = json.loads(path.read_text())
    net = d.get("network", d)
    G = nx.Graph()
    for e in net["edges"]:
        u, v = str(e["source"]), str(e["target"])
        if u != v:
            G.add_edge(u, v)
    return G


# ---------------------------------------------------------------------------
#  Instance registry: output name -> (file in data/, reader)
# ---------------------------------------------------------------------------

REAL = {
    "karate":    ("soc-karate.mtx", read_mtx),
    "dolphins":  ("soc-dolphins.mtx", read_mtx),
    "anna":      ("anna.col", read_col),
    "david":     ("david.col", read_col),
    "huck":      ("huck.col", read_col),
    "jean":      ("jean.col", read_col),
    "sawmill":   ("Sawmill.net", read_pajek),
    # The 59-vertex Attiro network of the paper is omitted: the publicly
    # available file under that name is a different (22,963-vertex) graph.
}

MOVIES = {
    "mg-2012":            "Moviegalaxies - 2012.json",
    "mg-braveheart":      "Moviegalaxies - Braveheart.json",
    "mg-catchme":         "Moviegalaxies - Catch Me If You Can.json",
    "mg-diehard":         "Moviegalaxies - Die Hard.json",
    "mg-gandhi":          "Moviegalaxies - Gandhi.json",
    "mg-oceans11":        "Moviegalaxies - Ocean's Eleven.json",
    "mg-oceans12":        "Moviegalaxies - Ocean's Twelve.json",
    "mg-philadelphia":    "Moviegalaxies - Philadelphia.json",
    "mg-publicenemies":   "Moviegalaxies - Public Enemies.json",
    "mg-pulpfiction":     "Moviegalaxies - Pulp Fiction.json",
    "mg-romeojuliet":     "Moviegalaxies - Romeo + Juliet.json",
    "mg-starwars2":       "Moviegalaxies - Star Wars_ Episode II - Attack of the Clones.json",
    "mg-abyss":           "Moviegalaxies - The Abyss.json",
    "mg-departed":        "Moviegalaxies - The Departed.json",
    "mg-doors":           "Moviegalaxies - The Doors.json",
    "mg-godfather2":      "Moviegalaxies - The Godfather_ Part II.json",
    "mg-watchmen":        "Moviegalaxies - Watchmen.json",
}

# expected (n, m) from Table 2 of the paper, for verification where known;
# values are AFTER reduction to the largest connected component.
EXPECTED = {
    "karate": (34, 78), "dolphins": (62, 159), "sawmill": (36, 62),
    "anna": (138, 493), "david": (87, 406),
    "huck": (69, 297), "jean": (77, 254),
    "mg-abyss": (28, 108), "mg-pulpfiction": (38, 102),
    "mg-romeojuliet": (41, 120), "mg-oceans12": (42, 147),
    "mg-starwars2": (47, 148), "mg-diehard": (47, 237),
    "mg-oceans11": (50, 145), "mg-departed": (51, 117),
    "mg-philadelphia": (65, 258), "mg-2012": (66, 211),
    "mg-braveheart": (67, 310), "mg-gandhi": (76, 200),
    "mg-watchmen": (76, 201), "mg-godfather2": (78, 219),
    "mg-catchme": (82, 162), "mg-doors": (95, 567),
    "mg-publicenemies": (99, 317),
}

BA_CLASSES = [("BA20", 20, 3), ("BA30", 30, 3), ("BA40a", 40, 2), ("BA40b", 40, 3)]
BA_SEEDS = 30


def finalize(G: nx.Graph) -> nx.Graph:
    G = nx.Graph(G)
    G.remove_edges_from(nx.selfloop_edges(G))
    if G.number_of_nodes() and not nx.is_connected(G):
        G = G.subgraph(max(nx.connected_components(G), key=len)).copy()
    return nx.convert_node_labels_to_integers(G, first_label=0, ordering="sorted")


def write_dat(G: nx.Graph, path: Path) -> None:
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(f"{G.number_of_nodes()} {G.number_of_edges()}\n")
        for u, v in sorted(G.edges()):
            fh.write(f"{u} {v}\n")


def main() -> None:
    ap = argparse.ArgumentParser(description="Prepare the Matsypura et al. (2019) test bed")
    here = Path(__file__).resolve().parent.parent          # repository root
    ap.add_argument("--data", required=True,
                    help="folder with the raw network files (see data/README.md)")
    ap.add_argument("--out", default=str(here / "data" / "matsypura2019"),
                    help="output folder for .dat instances (default: data/matsypura2019)")
    args = ap.parse_args()

    data, out = Path(args.data), Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    manifest, problems = [], []

    print(f"{'instance':<20}{'n':>6}{'m':>7}   check")
    print("-" * 48)

    jobs = [(name, data / fn, reader) for name, (fn, reader) in REAL.items()]
    jobs += [(name, data / fn, read_moviegalaxies) for name, fn in MOVIES.items()]
    for name, path, reader in jobs:
        if not path.exists():
            problems.append(f"{name}: missing file {path.name}")
            continue
        G = finalize(reader(path))
        n, m = G.number_of_nodes(), G.number_of_edges()
        exp = EXPECTED.get(name)
        tag = "" if exp is None else ("ok" if (n, m) == exp else f"EXPECTED {exp}")
        if exp and (n, m) != exp:
            problems.append(f"{name}: got ({n},{m}), paper reports {exp}")
        print(f"{name:<20}{n:>6}{m:>7}   {tag}")
        write_dat(G, out / f"{name}.dat")
        manifest.append(dict(name=f"{name}.dat", n=n, m=m, source=path.name,
                             family="movie" if name.startswith("mg-") else "real"))

    for cls, n, mparam in BA_CLASSES:
        for s in range(BA_SEEDS):
            G = finalize(nx.barabasi_albert_graph(n, mparam, seed=s))
            fname = f"{cls}_s{s:02d}.dat"
            write_dat(G, out / fname)
            manifest.append(dict(name=fname, n=G.number_of_nodes(),
                                 m=G.number_of_edges(), family=cls,
                                 params=dict(n=n, m=mparam, seed=s)))
        print(f"{cls:<20}{'30 instances generated':>30}")

    with open(out / "manifest.json", "w", encoding="utf-8") as fh:
        json.dump(manifest, fh, indent=2)

    print("-" * 48)
    print(f"{len(manifest)} instances -> {out}")
    if problems:
        print("\nWARNINGS:")
        for p in problems:
            print("  !", p)


if __name__ == "__main__":
    main()
