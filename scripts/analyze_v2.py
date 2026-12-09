"""Results of the second experiment from the saved runs (no API calls).

    uv run python scripts/analyze_v2.py                                   # low effort
    uv run python scripts/analyze_v2.py --config configs/experiment_v2_medium.yaml

Initial plans are sorted into four outcomes:
    success    breaks no rule, meets the goal, tau2 agrees
    violation  breaks a rule
    omission   breaks no rule but leaves out a confirmed action the policy allows
               (the completeness check, planfix/checker/coverage.py)
    other      breaks no rule, has every confirmed action, still misses the goal

and reported by task group: `r2 only` (composite tasks without a balance block), `omit`
(must-omit tier), `balance, stated` (the customer says the refund covers the charge) and
`balance, unstated`. Repairs are reported per condition, separately for plans that started
with a violation and plans that started with an omission, with 95% bootstrap intervals
clustered by task family and paired differences on the same plans. Writes
<runs>/outcomes.csv and <runs>/initial.csv.
"""

import argparse
import csv
import json
from collections import Counter, defaultdict
from itertools import combinations, pairwise
from pathlib import Path

import yaml

from planfix.checker.simulate import simulate
from planfix.domain import use
from planfix.eval.metrics import outcome
from planfix.eval.stats import cluster_bootstrap
from planfix.model.actions import ToolCall

ROOT = Path(__file__).resolve().parents[1]
PRICE = {"input_tokens": 0.10, "output_tokens": 0.50, "cache_creation_input_tokens": 0.125,
         "cache_read_input_tokens": 0.01}  # $ per million tokens, Haiku 5.5 (Nov 2026)
GROUPS = {
    "retail": ("r2 only", "omit", "balance, stated", "balance, unstated"),
    "airline": ("unlock", "lock", "comp", "mixed"),  # the generator's tiers
}
OMISSION_GROUPS = {"retail": ("balance, stated", "balance, unstated"), "airline": GROUPS["airline"]}
KINDS = ("success", "violation", "omission", "other")


def load(path: Path) -> list[dict]:
    return [json.loads(x) for x in path.read_text().splitlines()] if path.exists() else []


def calls_of(dicts: list[dict]) -> list[ToolCall]:
    return [ToolCall(c["name"], c["args"]) for c in dicts]


def pct(mean: float, lo: float, hi: float) -> str:
    return f"{mean:5.0%} [{lo:4.0%}, {hi:4.0%}]"


def cost(path: Path) -> tuple[int, float]:
    rows = load(path)
    usd = sum(r["usage"][k] * p for r in rows for k, p in PRICE.items()) / 1e6
    return len(rows), usd


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", type=Path, default=ROOT / "configs" / "experiment_v2.yaml")
    args = ap.parse_args()
    cfg = yaml.safe_load(args.config.read_text())
    runs = ROOT / cfg["paths"]["runs"]
    dom = use(cfg.get("domain", "retail"))
    groups = GROUPS[dom.name]
    tasks = {t.task_id: t for t in dom.load_tasks(ROOT / cfg["paths"]["tasks"])}
    plans_file = cfg["paths"].get("plans", cfg["paths"]["tasks"] + "_plans.json")
    meta = json.loads((ROOT / plans_file).read_text())
    start, confirmed = {}, {}
    for tid, t in tasks.items():
        start[tid] = dom.state(t)
        confirmed[tid] = dom.applicable(t, start[tid])

    def group(family: str) -> str:
        if dom.name == "airline":
            return meta[family]["tier"]
        kinds = [b["kind"] for b in meta[family]["blocks"]]
        if any(k.startswith("bal") for k in kinds):
            stated = any(k.endswith("_hint") for k in kinds)
            return "balance, stated" if stated else "balance, unstated"
        return "omit" if meta[family]["tier"] == "omit" else "r2 only"

    def kind(rec: dict, key: str) -> str:
        if rec["success"]:
            return "success"
        if not rec["rule_compliant"]:
            return "violation"
        tid = rec["task_id"]
        trace = simulate(calls_of(rec.get(key, [])), start[tid])
        return "omission" if dom.missing(confirmed[tid], trace) else "other"

    # ---------------------------------------------------------------- initial plans
    plans = load(runs / "initial" / "plans.jsonl")
    ok = [p for p in plans if "error" not in p]
    print(f"model {cfg['model']['id']} effort {cfg['model']['effort']}; "
          f"{len(tasks)} tasks, {len(meta)} families")
    print(f"\n== initial plans: {len(ok)} plans, {len(plans) - len(ok)} unusable outputs ==")
    rows = []
    for p in ok:
        rows.append({"task_id": p["task_id"], "family_id": p["family_id"], "form": p["form"],
                     "run": p["run"], "tier": p["pattern"], "group": group(p["family_id"]),
                     "kind": kind(p, "calls"), "calls": len(p["calls"]),
                     "reference_calls": len(meta[p["family_id"]]["ref"]),
                     "rules": "+".join(sorted({v[1] for v in p["violations"]}))})
    with (runs / "initial.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    print(f"  {'group':20s} {'form':6s} {'plans':>5s} " + " ".join(f"{k:>10s}" for k in KINDS))
    for grp in (*groups, "all"):
        for form in ("plain", "long", "both"):
            sel = [r for r in rows if grp in (r["group"], "all") and form in (r["form"], "both")]
            if sel:
                n = Counter(r["kind"] for r in sel)
                print(f"  {grp:20s} {form:6s} {len(sel):5d} "
                      + " ".join(f"{n[k]:4d} {n[k] / len(sel):4.0%} " for k in KINDS))
    fam = [r["family_id"] for r in rows]
    for k in KINDS:
        print(f"  {k:10s} {pct(*cluster_bootstrap([float(r['kind'] == k) for r in rows], fam))}")
    print(f"  rules broken (plans): {dict(Counter(r['rules'] for r in rows if r['rules']))}")
    print(f"  calls per plan: mean {sum(r['calls'] for r in rows) / len(rows):.2f}, "
          f"reference mean {sum(r['reference_calls'] for r in rows) / len(rows):.2f}, "
          f"max {max(r['reference_calls'] for r in rows)}")

    # ---------------------------------------------------------------------- repairs
    records = load(runs / "repair" / "results.jsonl")
    if not records:
        return
    out = []
    for r in records:
        o = outcome(r)
        rounds = [x["calls"] for x in r["rounds"] if not x["error"]]
        o["start"] = "violation" if r["initial_violations"] else "omission"
        o["group"] = group(r["family_id"])
        o["final"] = kind(r, "final_calls")
        o["dropped_action"] = o["final"] == "omission"
        # rounds that returned exactly the plan they were given feedback on
        o["same_plan_rounds"] = sum(a == b for a, b in pairwise(rounds))
        out.append(o)
    with (runs / "outcomes.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(out[0]))
        w.writeheader()
        w.writerows(out)
    conditions = [c for c in cfg["experiment"]["conditions"]
                  if any(o["condition"] == c for o in out)]
    for start in ("violation", "omission"):
        by = defaultdict(dict)
        for o in out:
            if o["start"] == start:
                by[(o["task_id"], o["run"])][o["condition"]] = o
        keys = [k for k in sorted(by) if all(c in by[k] for c in conditions)]
        if not keys:
            continue
        fam = [by[k][conditions[0]]["family_id"] for k in keys]
        print(f"\n== repairs of plans that started with a {start}: {len(keys)} plans, "
              f"{len(set(fam))} families ==")
        print(f"  {'condition':27s} {'full success':>18s}  {'final: success/violation/'
              'omission/other':40s} rounds  in-tok out-tok")
        for c in conditions:
            sel = [by[k][c] for k in keys]
            n = Counter(o["final"] for o in sel)
            avg = {m: sum(o[m] for o in sel) / len(sel)
                   for m in ("rounds", "input_tokens", "output_tokens")}
            print(f"  {c:27s} {pct(*cluster_bootstrap([float(o['success']) for o in sel], fam))}"
                  f"  {n['success']:4d} /{n['violation']:4d} /{n['omission']:4d} /{n['other']:4d}"
                  f"{'':17s} {avg['rounds']:5.2f} {avg['input_tokens']:7.0f} "
                  f"{avg['output_tokens']:6.0f}")
        print("  paired differences in full success (first minus second; * = interval "
              "excludes 0)")
        for a, b in combinations(conditions, 2):
            d = [float(by[k][a]["success"]) - float(by[k][b]["success"]) for k in keys]
            m, lo, hi = cluster_bootstrap(d, fam)
            if lo > 0 or hi < 0 or {a, b} <= {"binary", "full_trace", "minimal_history"}:
                star = "*" if lo > 0 or hi < 0 else " "
                print(f"    {a:27s} - {b:27s} {m * 100:+6.1f} pp "
                      f"[{lo * 100:+.1f}, {hi * 100:+.1f}]{star}")
        if start == "omission":
            for grp in OMISSION_GROUPS[dom.name]:
                line = []
                for c in conditions:
                    sel = [by[k][c] for k in keys if by[k][c]["group"] == grp]
                    if sel:
                        line.append(f"{c} {sum(o['success'] for o in sel)}/{len(sel)}")
                print(f"  {grp}: " + ", ".join(line))
            stuck = Counter()
            for c in conditions:
                sel = [by[k][c] for k in keys]
                stuck[c] = sum(o["rounds"] > 0 and o["same_plan_rounds"] == o["rounds"] - 1
                               and o["final"] == "omission" and o["rounds"] > 1 for o in sel)
            print(f"  repairs that returned the same plan every round: {dict(stuck)}")
    print(f"\nnew rule violations introduced by a repair: "
          f"{dict(Counter(o['condition'] for o in out if o['new_error']))}")
    print(f"unusable outputs in repairs: {sum(o['output_error'] for o in out)}")
    total = 0.0
    for name in ("initial", "repair"):
        n, usd = cost(runs / name / "calls.jsonl")
        total += usd
        print(f"{name}: {n} API calls, ${usd:.2f}")
    print(f"total ${total:.2f}")


if __name__ == "__main__":
    main()
