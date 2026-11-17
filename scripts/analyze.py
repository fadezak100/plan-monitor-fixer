"""Results tables from the saved initial plans and repair runs (no API calls).

    uv run python scripts/analyze.py            # prints tables, writes runs/repair/outcomes.csv

If runs/repair_exploratory/ exists (post-freeze feedback variants, see
planfix/feedback/exploratory.py), a last table compares them with binary and minimal
history on the same failed plans.

Per condition: success, repaired, goal lost, new errors, rounds and tokens, with 95%
bootstrap intervals clustered by task family; then paired differences between conditions
on the same failed plans, overall and by task form.
"""

import argparse
import csv
import json
from collections import defaultdict
from itertools import combinations
from pathlib import Path

import yaml

from planfix.eval.metrics import METRICS, outcome
from planfix.eval.stats import cluster_bootstrap

ROOT = Path(__file__).resolve().parents[1]
RATES = ("success", "repaired", "goal_lost", "new_error")


def fmt(metric: str, mean: float, lo: float, hi: float) -> str:
    if metric in RATES:
        return f"{mean:5.0%} [{lo:4.0%}, {hi:4.0%}]"
    if metric == "rounds":
        return f"{mean:5.2f} [{lo:.2f}, {hi:.2f}]"
    return f"{mean:7.0f} [{lo:.0f}, {hi:.0f}]"


def fmt_diff(metric: str, mean: float, lo: float, hi: float) -> str:
    star = "*" if lo > 0 or hi < 0 else " "
    if metric in RATES:
        return f"{mean * 100:+6.1f} pp [{lo * 100:+.1f}, {hi * 100:+.1f}]{star}"
    return f"{mean:+8.0f} [{lo:+.0f}, {hi:+.0f}]{star}"


def tables(rows: list[dict], conditions: list[str], title: str) -> None:
    by = defaultdict(dict)  # (task, run) -> condition -> row
    for r in rows:
        by[(r["task_id"], r["run"])][r["condition"]] = r
    plans = [k for k in sorted(by) if all(c in by[k] for c in conditions)]
    if not plans:
        return
    fam = [by[k][conditions[0]]["family_id"] for k in plans]
    print(f"\n== {title}: {len(plans)} failed plans, {len(set(fam))} families ==")
    for m in METRICS:
        print(f"\n{m}")
        for c in conditions:
            vals = [float(by[k][c][m]) for k in plans]
            print(f"  {c:16s} {fmt(m, *cluster_bootstrap(vals, fam))}")
    print("\npaired differences (first minus second; * = interval excludes 0)")
    for m in ("success", "new_error", "input_tokens", "output_tokens"):
        print(f"\n{m}")
        for a, b in combinations(conditions, 2):
            d = [float(by[k][a][m]) - float(by[k][b][m]) for k in plans]
            print(f"  {a:16s} - {b:16s} {fmt_diff(m, *cluster_bootstrap(d, fam))}")


def main() -> None:
    cfg = yaml.safe_load((ROOT / "configs" / "experiment.yaml").read_text())
    ap = argparse.ArgumentParser()
    ap.add_argument("--repair", type=Path, default=ROOT / cfg["paths"]["runs"] / "repair")
    args = ap.parse_args()
    records = [json.loads(x) for x in (args.repair / "results.jsonl").read_text().splitlines()]
    rows = [outcome(r) for r in records]
    with (args.repair / "outcomes.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    conditions = [
        c for c in cfg["experiment"]["conditions"] if any(r["condition"] == c for r in rows)
    ]
    tables(rows, conditions, "all")
    for form in ("plain", "long"):
        tables([r for r in rows if r["form"] == form], conditions, form)
    extra = args.repair.with_name(args.repair.name + "_exploratory") / "results.jsonl"
    if extra.exists():
        more = [outcome(json.loads(x)) for x in extra.read_text().splitlines()]
        ablation = ["binary", "step_only", "minimal_no_policy", "minimal_history"]
        tables(rows + more, ablation, "EXPLORATORY (post-freeze) feedback ablation")
        rows += more
    cap = cfg["experiment"]["token_cap_per_run"]
    over = [r for r in rows if r["input_tokens"] + r["output_tokens"] > cap]
    print(
        f"\nrepairs over the {cap}-token cap: {len(over)}; "
        f"refused/truncated/invalid outputs: {sum(r['output_error'] for r in rows)}"
    )


if __name__ == "__main__":
    main()
