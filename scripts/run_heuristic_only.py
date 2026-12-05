#!/usr/bin/env python3
"""
Run the multi-strategy heuristic (with post-processing) on a single instance.

Usage:
    python run_heuristic_only.py <graph_file> [--time_limit 360] [--excel results.xlsx]

The graph file should be a plain-text edge-list:
    first line:  n m
    next m lines: u v   (0-indexed or 1-indexed vertex pairs)
"""

import argparse
import os
import sys
import time

# Ensure the src/ directory is on the import path
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
SRC_DIR = os.path.join(SCRIPT_DIR, os.pardir, "src")
sys.path.insert(0, SRC_DIR)

from lip_common import read_graph, compute_heuristic_warm_start, verify_induced_path  # noqa: E402

import networkx as nx  # noqa: E402

# ============================================================================
#  Excel results logger
# ============================================================================

_HEUR_EXCEL_COLUMNS = [
    "Instance",
    "Vertices",
    "Edges",
    "Density",
    "Bipartite",
    "Heuristic length",
    "Heuristic time (s)",
    "Verified induced path",
    "Start vertex",
    "Terminal vertex",
]


def _save_heuristic_results_to_excel(
    excel_path: str,
    instance_name: str,
    n_vertices: int,
    n_edges: int,
    density: float,
    is_bipartite: bool,
    heur_length: int,
    heur_time: float,
    verified: bool,
    start_vertex,
    terminal_vertex,
) -> None:
    """Append one result row to *excel_path* (creates file if absent)."""
    try:
        from openpyxl import Workbook, load_workbook
        from openpyxl.styles import Font, Alignment, PatternFill
    except ImportError:
        print(
            "[warning] openpyxl not installed; skipping Excel output "
            "(pip install openpyxl)"
        )
        return

    if os.path.exists(excel_path):
        wb = load_workbook(excel_path)
        ws = wb.active
    else:
        wb = Workbook()
        ws = wb.active
        ws.title = "Heuristic Results"
        ws.append(_HEUR_EXCEL_COLUMNS)
        # Bold header row
        for cell in ws[1]:
            cell.font = Font(bold=True)
            cell.alignment = Alignment(horizontal="center")

    row = [
        instance_name,
        n_vertices,
        n_edges,
        round(density, 4),
        is_bipartite,
        heur_length,
        round(heur_time, 2),
        verified,
        start_vertex,
        terminal_vertex,
    ]
    ws.append(row)

    # Color the "Verified" cell red if verification failed
    row_idx = ws.max_row
    verified_cell = ws.cell(row=row_idx, column=8)  # column H = "Verified induced path"
    if not verified:
        verified_cell.fill = PatternFill(start_color="FF0000", end_color="FF0000", fill_type="solid")
        verified_cell.font = Font(bold=True, color="FFFFFF")

    # Auto-fit column widths (approximate)
    for col_idx, col_name in enumerate(_HEUR_EXCEL_COLUMNS, 1):
        current_width = ws.column_dimensions[ws.cell(row=1, column=col_idx).column_letter].width
        needed = max(len(col_name) + 2, 12)
        if current_width < needed:
            ws.column_dimensions[ws.cell(row=1, column=col_idx).column_letter].width = needed

    wb.save(excel_path)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Run the multi-strategy LIP heuristic on a graph instance.",
    )
    parser.add_argument(
        "graph",
        help="Path to graph file (edge-list: first line 'n m', then m lines 'u v')",
    )
    parser.add_argument(
        "--time_limit",
        type=float,
        default=360.0,
        help="Wall-clock time limit in seconds (default: 360)",
    )
    parser.add_argument(
        "--excel",
        type=str,
        default=None,
        help=(
            "Path to Excel results file. Results are appended if the file "
            "already exists. Defaults to 'output/results_heuristic.xlsx' "
            "in the repository root."
        ),
    )
    args = parser.parse_args()

    # Default Excel path
    if args.excel is None:
        repo_root = os.path.abspath(os.path.join(SCRIPT_DIR, os.pardir))
        results_dir = os.path.join(repo_root, "output")
        os.makedirs(results_dir, exist_ok=True)
        excel_path = os.path.join(results_dir, "results_heuristic.xlsx")
    else:
        excel_path = args.excel

    # ------------------------------------------------------------------
    # Build the graph
    # ------------------------------------------------------------------
    G = read_graph(args.graph)
    inst_name = os.path.splitext(os.path.basename(args.graph))[0]
    n_vertices = G.number_of_nodes()
    n_edges = G.number_of_edges()
    density = (
        2.0 * n_edges / (n_vertices * (n_vertices - 1))
        if n_vertices > 1
        else 0.0
    )
    is_bipartite = nx.is_bipartite(G)

    print(f"Instance: {inst_name}")
    print(f"  Vertices:  {n_vertices}")
    print(f"  Edges:     {n_edges}")
    print(f"  Density:   {density:.4f}")
    print(f"  Bipartite: {is_bipartite}")
    print(f"  Time limit: {args.time_limit:.1f}s")
    print()

    # ------------------------------------------------------------------
    # Run the heuristic
    # ------------------------------------------------------------------
    t0 = time.perf_counter()
    result = compute_heuristic_warm_start(G, time_limit=args.time_limit, verbose=True)
    elapsed = time.perf_counter() - t0

    # ------------------------------------------------------------------
    # Verify the returned path is a valid induced path
    # ------------------------------------------------------------------
    verified = verify_induced_path(G, result.path)

    # ------------------------------------------------------------------
    # Report results
    # ------------------------------------------------------------------
    status = "PASS" if verified else "*** FAIL ***"
    print()
    print("=" * 60)
    print(f"  Instance:            {inst_name}")
    print(f"  Induced path length: {result.length}")
    print(f"  Start vertex:        {result.start}")
    print(f"  Terminal vertex:     {result.terminal}")
    print(f"  Elapsed time:        {elapsed:.2f}s")
    print(f"  Verified:            {status}")
    print(f"  Path: {result.path}")
    print("=" * 60)

    if not verified:
        print()
        print("!!! WARNING: The returned path is NOT a valid induced path !!!")
        print()

    # ------------------------------------------------------------------
    # Save to Excel
    # ------------------------------------------------------------------
    _save_heuristic_results_to_excel(
        excel_path=excel_path,
        instance_name=inst_name,
        n_vertices=n_vertices,
        n_edges=n_edges,
        density=density,
        is_bipartite=is_bipartite,
        heur_length=result.length,
        heur_time=round(elapsed, 2),
        verified=verified,
        start_vertex=result.start,
        terminal_vertex=result.terminal,
    )
    print(f"  Results -> {excel_path}")


if __name__ == "__main__":
    main()
