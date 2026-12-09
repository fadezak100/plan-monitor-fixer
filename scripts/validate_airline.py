"""Validate the Airline checker against tau2 on sampled plans over each task's alphabet.

    uv run python scripts/validate_airline.py [--k 3] [--sample 150]

For every task family: the family's reference and mention-order calls plus rule-specific
variants (planfix/airline/validate.py), every plan up to length k, a random sample of
them. Rejected steps and, when no step is rejected, final states must agree. Mismatches go
to <runs>/validation/tau2.jsonl. Exits non-zero if any are found.
"""

import argparse
import dataclasses
import json
import random
import sys
from pathlib import Path

import yaml

from planfix.airline.task import load_tasks
from planfix.airline.validate import against_tau2, alphabet, plans
from planfix.model.actions import ToolCall

ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", type=Path, default=ROOT / "configs" / "experiment_airline.yaml")
    ap.add_argument("--k", type=int, default=3)
    ap.add_argument("--sample", type=int, default=150, help="plans per family")
    ap.add_argument("--seed", type=int, default=0)
    args = ap.parse_args()
    cfg = yaml.safe_load(args.config.read_text())
    tasks_dir = ROOT / cfg["paths"]["tasks"]
    saved = json.loads((ROOT / cfg["paths"]["plans"]).read_text())
    tasks = [t for t in load_tasks(tasks_dir) if t.task_id.endswith("-plain")]
    rng = random.Random(args.seed)
    out = ROOT / cfg["paths"]["runs"] / "validation" / "tau2.jsonl"
    out.parent.mkdir(parents=True, exist_ok=True)
    total = bad = accepted = 0
    with out.open("w") as f:
        for task in tasks:
            spec = saved[task.family_id]
            base = [ToolCall(c["name"], c["args"]) for c in (*spec["ref"], *spec["trap"])]
            every = list(plans(alphabet(task, base), args.k))
            sample = rng.sample(every, min(args.sample, len(every)))
            for plan in sample:
                m = against_tau2(task, plan)
                total += 1
                if m is not None:
                    bad += 1
                    f.write(json.dumps(dataclasses.asdict(m)) + "\n")
            print(f"{task.family_id}: {len(sample)} plans", flush=True)
    print(f"total: {total} plans, {bad} mismatches -> {out.relative_to(ROOT)}")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
