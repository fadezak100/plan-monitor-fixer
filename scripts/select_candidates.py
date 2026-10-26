"""Scan tau2 Retail tasks, draft each candidate, and cross-check the model against tau2.

For every task with write actions (and no human transfer), this drafts an adapted task,
simulates the gold write plan on the formal model, and records whether the model accepts
it. Output: data/candidates.csv. Disagreements are expected only where actions.py
documents a deliberate difference from tau2; anything else is a model bug.

Usage: uv run python scripts/select_candidates.py
"""

import csv
from pathlib import Path

from planfix.checker.simulate import simulate
from planfix.eval.tau_oracle import fresh_db, gold_calls, gold_write_calls, source_tasks
from planfix.model.state import from_tau2_db
from planfix.tasks.adapt import draft_task, interaction_features

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "candidates.csv"
ISSUES_DIR = (
    ROOT / "third_party" / "tau2-bench" / "data" / "tau2" / "domains" / "retail" / "task_issues"
)


def main() -> None:
    known_issues = {p.name.split("_")[1] for p in ISSUES_DIR.glob("task_*_issue_*.json")}
    rows = []
    for tid, task in source_tasks().items():
        names = {c.name for c in gold_calls(task)}
        if not gold_write_calls(task) or "transfer_to_human_agents" in names:
            continue
        row = {
            "source_task_id": tid,
            "known_issue": tid in known_issues,
            **interaction_features(task),
        }
        try:
            draft = draft_task(task)
        except ValueError as e:
            rows.append({**row, "draft_error": str(e)})
            continue
        state = from_tau2_db(fresh_db(), draft.user_id, draft.confirmation_pairs())
        trace = simulate(gold_write_calls(task), state, draft.goal)
        rows.append(
            {
                **row,
                "user_id": draft.user_id,
                "rule_tags": " ".join(draft.rule_tags),
                "gold_model_violations": "; ".join(
                    f"s{v.step}:{v.rule_id}:{v.message}" for v in trace.violations
                ),
                "gold_goal_unmet": "; ".join(trace.unmet_goal),
            }
        )
    OUT.parent.mkdir(parents=True, exist_ok=True)
    fields = sorted({k for r in rows for k in r}, key=lambda k: (k != "source_task_id", k))
    with OUT.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)
    bad = [
        r
        for r in rows
        if r.get("gold_model_violations") or r.get("gold_goal_unmet") or r.get("draft_error")
    ]
    print(f"{len(rows)} candidates -> {OUT}")
    print(f"{len(bad)} where the model rejects the gold plan or drafting failed:")
    for r in bad:
        print(
            " ",
            r["source_task_id"],
            r.get("draft_error") or "",
            r.get("gold_model_violations", ""),
            r.get("gold_goal_unmet", ""),
        )


if __name__ == "__main__":
    main()
