"""
aggregate_results.py
====================

Turn the raw Excel result files into the summary tables used in the paper.

Two reports are produced.

``--mode literature``
    One row per instance, one column block per model, reporting the best
    incumbent (Obj), the tightest upper bound (UB) and the resulting gap for
    each of the literature models and for our CUT/FLOW models.  Also emits a
    LaTeX tabular ready to paste into the manuscript.

``--mode extended``
    Aggregates the extended test bed by graph family, reporting for each
    family the number of instances, how many were solved to proven
    optimality, and the mean best gap for CUT and FLOW.

Usage:
    python src/aggregate_results.py --mode literature --results results
    python src/aggregate_results.py --mode extended   --results results
"""

from __future__ import annotations

import argparse
import glob
import re
from pathlib import Path
from typing import Dict, List, Optional

import pandas as pd


def GAP(obj, ub):
    """Optimality gap in the paper's convention, (UB - Obj)/UB, as a percent.

    Returns None when either value is missing.  NaN must be screened
    explicitly: `max(0.0, float("nan"))` evaluates to 0.0 in Python, so a run
    that found no solution would otherwise be scored as a 0% gap and counted
    as solved to proven optimality.
    """
    if obj is None or ub is None:
        return None
    try:
        o = float(obj); u = float(ub)
    except (TypeError, ValueError):
        return None
    if o != o or u != u or u <= 0:      # NaN or non-positive bound
        return None
    return max(0.0, (u - o) / u) * 100.0


def _family_of(name: str) -> str:
    """Family tag from an instance file name."""
    base = Path(str(name)).stem
    m = re.match(r"([A-Za-z]+)", base)
    tag = m.group(1).upper() if m else "OTHER"
    known = {"ER": "Erdos-Renyi", "WS": "Watts-Strogatz", "RGG": "Random geometric",
             "REG": "Random regular", "GRID": "Planar grid", "CUBE": "Hypercube",
             "TREE": "Tree", "CAVE": "Caveman", "TORO": "Toroidal",
             "RAND": "Random (benchmark)", "BA": "Barabasi-Albert",
             "YEAST": "Yeast", "MG": "Movie network",
             # classic real networks of the Matsypura et al. (2019) set
             "KARATE": "Real network", "DOLPHINS": "Real network",
             "ANNA": "Real network", "DAVID": "Real network",
             "HUCK": "Real network", "JEAN": "Real network",
             "SAWMILL": "Real network"}
    return known.get(tag, tag)


def _load(results_dir: str, pattern: str) -> pd.DataFrame:
    frames = []
    for f in sorted(glob.glob(str(Path(results_dir) / pattern))):
        try:
            df = pd.read_excel(f)
            df["__file"] = Path(f).name
            frames.append(df)
        except Exception as e:  # pragma: no cover
            print(f"  ! could not read {f}: {e}")
    if not frames:
        return pd.DataFrame()
    return pd.concat(frames, ignore_index=True)



# ---------------------------------------------------------------------------
#  Column normalization
#
#  The three solvers write different, human-readable column headings:
#    lip_flow.py       'Instance', 'Objective (LB)', 'Best bound (UB)', 'MIP gap (%)'
#    lip_cut.py        'Instance', 'MIP objective',  'Best bound',      'MIP gap (%)'
#    lip_literature.py 'instance_name', 'objective', 'best_bound',      'mip_gap'
#  Map them all onto one schema before aggregating.
# ---------------------------------------------------------------------------

_ALIASES = {
    "instance":   ["instance_name", "Instance", "instance"],
    "objective":  ["objective", "Objective (LB)", "MIP objective", "objective_value"],
    "best_bound": ["best_bound", "Best bound (UB)", "Best bound"],
    "mip_gap":    ["mip_gap", "MIP gap (%)"],
    "num_vertices": ["num_vertices", "|V|"],
}


def _normalize(df: pd.DataFrame) -> pd.DataFrame:
    """Coalesce alias columns onto canonical names.

    Concatenating result files written by different solvers produces the union
    of their columns, so a CUT row has an empty 'Objective (LB)' and a FLOW row
    has an empty 'MIP objective'.  Picking the first alias that merely *exists*
    would therefore silently discard one solver's rows; we take the first
    non-null value across all aliases instead.
    """
    out = df.copy()
    for canon, alts in _ALIASES.items():
        present = [a for a in ([canon] + alts) if a in out.columns]
        if not present:
            continue
        col = out[present[0]]
        for a in present[1:]:
            col = col.combine_first(out[a])
        out[canon] = col
    return out

# ---------------------------------------------------------------------------
#  Literature comparison
# ---------------------------------------------------------------------------

def report_literature(results_dir: str, out_tex: Optional[str]) -> None:
    lit = _load(results_dir, "results_literature*.xlsx")
    if lit.empty:
        print("No literature results found (run scripts/run_literature_comparison.*)")
        return

    lit = _normalize(lit)
    lit["instance"] = lit["instance"].astype(str)
    # Defensive clamp: an upper bound above |V| is meaningless for LIP.  Older
    # result files may contain such bounds; recompute the gap after clamping.
    if {"best_bound", "num_vertices"}.issubset(lit.columns):
        over = lit["best_bound"] > lit["num_vertices"]
        if over.any():
            print(f"  [clamped {int(over.sum())} upper bound(s) exceeding |V|]")
            lit.loc[over, "best_bound"] = lit.loc[over, "num_vertices"]
            pass
    # Recompute in the paper's convention, (UB - Obj)/UB, regardless of what
    # the source file stored.
    if {"objective", "best_bound"}.issubset(lit.columns):
        lit["mip_gap"] = [GAP(o, u) for o, u in
                          zip(lit["objective"], lit["best_bound"])]
    keep = ["instance", "model", "objective", "best_bound", "mip_gap",
            "solve_time", "model_vars", "model_constrs", "note", "num_vertices"]
    lit = lit[[c for c in keep if c in lit.columns]]

    # keep the best (largest objective, then smallest bound) per instance+model
    lit = (lit.sort_values(["objective", "best_bound"], ascending=[False, True])
              .groupby(["instance", "model"], as_index=False).first())

    piv_obj = lit.pivot(index="instance", columns="model", values="objective")
    piv_gap = lit.pivot(index="instance", columns="model", values="mip_gap")

    print("\n=== Best incumbent (vertices) by model ===")
    print(piv_obj.round(0).to_string())
    print("\n=== Optimality gap (%) by model ===")
    print(piv_gap.round(1).to_string())

    print("\n=== Summary ===")
    for mdl in sorted(lit["model"].unique()):
        sub = lit[lit["model"] == mdl]
        soln = sub["objective"].notna().sum()
        soloptimal = (sub["mip_gap"].fillna(100) <= 1e-6).sum()
        meang = sub["mip_gap"].dropna().mean()
        failed = (sub["note"].fillna("").astype(str).str.strip().str.len().gt(0).sum()
                  if "note" in sub.columns else 0)
        print(f"  {mdl:<10} solutions={soln:>3}  proven-opt={soloptimal:>3}  "
              f"mean gap={'n/a' if pd.isna(meang) else f'{meang:6.1f}%'}  "
              f"model-build failures={failed}")

    if out_tex:
        models = [m for m in ["walk", "bokler_n", "cut", "cec"] if m in piv_gap.columns]
        cols = "l" + "r" * len(models)
        lines = [r"\begin{tabular}{" + cols + "}", r"\toprule",
                 "Instance & " + " & ".join(models) + r" \\", r"\midrule"]
        for inst in piv_gap.index:
            vals = []
            for m in models:
                v = piv_gap.loc[inst, m]
                vals.append("--" if pd.isna(v) else f"{v:.1f}")
            lines.append(f"\\texttt{{{str(inst).replace('_', chr(92)+'_')}}} & "
                         + " & ".join(vals) + r" \\")
        lines += [r"\bottomrule", r"\end{tabular}"]
        Path(out_tex).write_text("\n".join(lines), encoding="utf-8")
        print(f"\nLaTeX table -> {out_tex}")


# ---------------------------------------------------------------------------
#  Extended test bed
# ---------------------------------------------------------------------------

def report_extended(results_dir: str, out_tex: Optional[str],
                    pattern: str = "results_ext_*.xlsx") -> None:
    ext = _load(results_dir, pattern)
    if ext.empty:
        print("No extended results found (run scripts/run_extended_testbed.*)")
        return

    ext = _normalize(ext)
    missing = [c for c in ("instance", "objective") if c not in ext.columns]
    if missing:
        print(f"  ! result files lack required column(s): {missing}")
        print(f"    columns seen: {sorted(ext.columns)[:12]} ...")
        return
    name_col = "instance"
    ext["family"] = ext[name_col].map(_family_of)
    if "best_bound" not in ext.columns:
        ext["best_bound"] = None
    # ALWAYS recompute the gap from Obj and UB.  The solvers store Gurobi's
    # own MIPGap, which is (UB - Obj)/Obj, whereas the paper uses
    # (UB - Obj)/UB throughout; mixing the two inflates every reported gap.
    ext["mip_gap"] = [GAP(o, u) for o, u in zip(ext["objective"], ext["best_bound"])]
    # clamp meaningless bounds above |V|
    if "num_vertices" in ext.columns:
        over = ext["best_bound"] > ext["num_vertices"]
        if over.any():
            ext.loc[over, "best_bound"] = ext.loc[over, "num_vertices"]

    ext["config"] = ext["__file"].str.replace("results_ext_", "", regex=False) \
                                 .str.replace(".xlsx", "", regex=False)

    # best over configurations, per instance
    best = (ext.sort_values(["objective", "best_bound"], ascending=[False, True])
               .groupby([name_col, "family"], as_index=False)
               .agg(objective=("objective", "max"),
                    best_bound=("best_bound", "min")))
    best["gap"] = [GAP(o, u) for o, u in zip(best["objective"], best["best_bound"])]

    rows = []
    for fam, sub in best.groupby("family"):
        rows.append(dict(Family=fam, Instances=len(sub),
                         Solved=int((sub["gap"].fillna(100) <= 1e-6).sum()),
                         MeanGap=round(sub["gap"].dropna().mean(), 1)
                         if sub["gap"].notna().any() else None))
    summ = pd.DataFrame(rows).sort_values("Family")
    print("\n=== Extended test bed, best across all configurations ===")
    print(summ.to_string(index=False))

    if out_tex:
        lines = [r"\begin{tabular}{lrrr}", r"\toprule",
                 r"Family & Instances & Solved & Mean best gap (\%) \\", r"\midrule"]
        for _, r in summ.iterrows():
            mg = "--" if r["MeanGap"] is None or pd.isna(r["MeanGap"]) else f"{r['MeanGap']:.1f}"
            lines.append(f"{r['Family']} & {r['Instances']} & {r['Solved']} & {mg} \\\\")
        lines += [r"\bottomrule", r"\end{tabular}"]
        Path(out_tex).write_text("\n".join(lines), encoding="utf-8")
        print(f"\nLaTeX table -> {out_tex}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=("literature", "extended"), required=True)
    ap.add_argument("--results", default="results")
    ap.add_argument("--tex", default=None, help="also write a LaTeX tabular here")
    ap.add_argument("--pattern", default="results_ext_*.xlsx",
                    help="glob for --mode extended result files")
    args = ap.parse_args()

    if args.mode == "literature":
        report_literature(args.results, args.tex)
    else:
        report_extended(args.results, args.tex, args.pattern)


if __name__ == "__main__":
    main()
