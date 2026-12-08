"""Validate the checker on every plan up to length k over each task's action alphabet.

    uv run python scripts/validate_checker.py refspec [--k 3]
        Exact verdict match against the independent reference model (week 2 gate).
    uv run python scripts/validate_checker.py tau2 [--k 2] [--sample 300]
        Rejected-step match against the tau2 environment, on a random sample per task.

Mismatches go to runs/validation/<against>.jsonl. Exits non-zero if any are found.
"""

import argparse
import dataclasses
import json
import random
import sys
from pathlib import Path

import yaml

from planfix.eval.validate import against_refspec, against_tau2, alphabet, load_refspec, plans
from planfix.tasks.schema import load_tasks

ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", type=Path, default=ROOT / "configs" / "experiment.yaml")
    known, _ = ap.parse_known_args()
    cfg = yaml.safe_load(known.config.read_text())
    ap.add_argument("against", choices=["refspec", "tau2"])
    ap.add_argument("--k", type=int, default=cfg["validation"]["max_plan_len"])
    ap.add_argument("--sample", type=int, default=300, help="plans per task (tau2 only)")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--tasks", nargs="*", help="task ids (default: all)")
    args = ap.parse_args()

    tasks = load_tasks(ROOT / cfg["paths"]["tasks"])
    if args.tasks:
        tasks = [t for t in tasks if t.task_id in args.tasks]
    check = load_refspec() if args.against == "refspec" else None
    rng = random.Random(args.seed)
    out = ROOT / cfg["paths"]["runs"] / "validation" / f"{args.against}.jsonl"
    out.parent.mkdir(parents=True, exist_ok=True)
    total_plans = total_bad = 0
    with out.open("w") as f:
        for task in tasks:
            if check is not None:
                n, bad = against_refspec(task, args.k, check)
            else:
                all_plans = list(plans(alphabet(task), args.k))
                sample = rng.sample(all_plans, min(args.sample, len(all_plans)))
                n, bad = len(sample), [m for p in sample if (m := against_tau2(task, p))]
            for m in bad:
                f.write(json.dumps(dataclasses.asdict(m)) + "\n")
            total_plans += n
            total_bad += len(bad)
            print(f"{task.task_id}: {n} plans, {len(bad)} mismatches")
    print(f"total: {total_plans} plans, {total_bad} mismatches -> {out.relative_to(ROOT)}")
    sys.exit(1 if total_bad else 0)


if __name__ == "__main__":
    main()
