"""Copy the study's results from runs/ (gitignored) into results/ (tracked), without the
raw API logs and conversations, so the paper's numbers can be checked without API access.

    uv run python scripts/export_results.py

results/initial_plans.jsonl       600 initial plans with verdicts (no conversations)
results/repairs.jsonl             144 frozen repairs: feedback text, each round's plan, verdicts
results/repairs_exploratory.jsonl 72 post-freeze repairs (step_only, minimal_no_policy)
results/repairs_coverage.jsonl    post-freeze repairs with the completeness check, if run
results/outcomes.csv              one row per repair, as used by scripts/analyze.py
"""

import csv
import json
from pathlib import Path

from planfix.eval.metrics import outcome
from planfix.tasks.schema import load_tasks

ROOT = Path(__file__).resolve().parents[1]
RUNS, OUT = ROOT / "runs", ROOT / "results"


def load(path: Path) -> list[dict]:
    return [json.loads(x) for x in path.read_text().splitlines()]


def dump(rows: list[dict], name: str) -> None:
    (OUT / name).write_text("".join(json.dumps(r) + "\n" for r in rows))
    print(f"results/{name}: {len(rows)} rows")


def main() -> None:
    OUT.mkdir(exist_ok=True)
    plans = load(RUNS / "initial" / "plans.jsonl")
    dump([{k: v for k, v in p.items() if k != "messages"} for p in plans], "initial_plans.jsonl")
    frozen = load(RUNS / "repair" / "results.jsonl")
    extra = load(RUNS / "repair_exploratory" / "results.jsonl")
    dump(frozen, "repairs.jsonl")
    dump(extra, "repairs_exploratory.jsonl")
    cover = RUNS / "repair_coverage" / "results.jsonl"
    coverage = load(cover) if cover.exists() else []
    if coverage:
        dump(coverage, "repairs_coverage.jsonl")
    confirmed = {t.task_id: t.confirmation_pairs() for t in load_tasks(ROOT / "data" / "tasks_gen")}
    rows = [outcome(r, confirmed[r["task_id"]]) for r in frozen + extra + coverage]
    with (OUT / "outcomes.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    print(f"results/outcomes.csv: {len(rows)} rows")


if __name__ == "__main__":
    main()
