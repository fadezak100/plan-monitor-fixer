"""Week 2 error-rate probe: how often does the planner break a rule on its first plan?

Runs every task `--runs` times under one setting and reports the share of plans with a
rule violation, per rule, plus goal success and tokens. Use it to choose the study setting
before more tasks are written and before the week 3 freeze.

    uv run python scripts/probe_error_rate.py                        # as configured
    uv run python scripts/probe_error_rate.py --hide-confirmations   # no (tool, order) list
    uv run python scripts/probe_error_rate.py --model claude-sonnet-5-5

Needs ANTHROPIC_API_KEY (or `ant auth login`). Every call is logged to
runs/probe/<setting>/calls.jsonl; per-plan results go to results.jsonl next to it.
"""

import argparse
import json
from collections import Counter
from pathlib import Path

import yaml
from dotenv import load_dotenv

from planfix.agent.llm import LLM, IncompleteOutputError, InvalidOutputError, RefusalError
from planfix.agent.planner import plan
from planfix.checker.simulate import simulate
from planfix.eval.tau_oracle import fresh_db, score
from planfix.model.state import from_tau2_db
from planfix.tasks.schema import load_tasks

ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    load_dotenv(ROOT / ".env")
    cfg = yaml.safe_load((ROOT / "configs" / "experiment.yaml").read_text())
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default=cfg["model"]["id"])
    ap.add_argument("--effort", default=cfg["model"]["effort"])
    ap.add_argument("--hide-confirmations", action="store_true")
    ap.add_argument("--runs", type=int, default=cfg["experiment"]["runs_per_task"])
    ap.add_argument("--tasks", nargs="*", help="task ids (default: all)")
    ap.add_argument("--tasks-dir", nargs="+", type=Path, help="task folders (default: config)")
    ap.add_argument("--label", default="", help="suffix for the output folder")
    args = ap.parse_args()

    setting = f"{args.model}_{args.effort}" + ("_noconf" if args.hide_confirmations else "")
    if args.label:
        setting += f"_{args.label}"
    out = ROOT / cfg["paths"]["runs"] / "probe" / setting
    out.mkdir(parents=True, exist_ok=True)
    llm = LLM(args.model, args.effort, cfg["model"]["max_tokens"], out / "calls.jsonl")
    dirs = args.tasks_dir or [ROOT / cfg["paths"]["tasks"]]
    tasks = [t for d in dirs for t in load_tasks(d)]
    if args.tasks:
        tasks = [t for t in tasks if t.task_id in args.tasks]

    n = failed = success = errors = 0
    rules: Counter[str] = Counter()
    tokens = Counter()
    with (out / "results.jsonl").open("a") as f:
        for task in tasks:
            for run in range(args.runs):
                rec = {"task_id": task.task_id, "run": run, "setting": setting}
                try:
                    result, usage, _ = plan(
                        llm, task, fresh_db(), run, show_confirmations=not args.hide_confirmations
                    )
                except (RefusalError, IncompleteOutputError, InvalidOutputError) as e:
                    rec["error"] = f"{type(e).__name__}: {e}"
                    errors += 1
                    f.write(json.dumps(rec) + "\n")
                    continue
                calls = result.tool_calls()
                state = from_tau2_db(fresh_db(), task.user_id, task.confirmation_pairs())
                trace = simulate(calls, state, task.goal)
                oracle = score(task, calls)
                rec |= {
                    "calls": [c.to_dict() for c in calls],
                    "violations": [(v.step, v.rule_id, v.message) for v in trace.violations],
                    "unmet_goal": trace.unmet_goal,
                    "tau2_errors": oracle.errors,
                    "success": trace.success and oracle.success,
                    "usage": usage.__dict__,
                }
                f.write(json.dumps(rec) + "\n")
                n += 1
                failed += not trace.rule_compliant
                success += rec["success"]
                rules.update({v.rule_id for v in trace.violations})
                tokens.update(usage.__dict__)
                print(
                    f"{task.task_id} run {run}: "
                    f"{','.join(sorted({v.rule_id for v in trace.violations})) or 'ok'}"
                    f"{'' if rec['success'] else ' (goal unmet)' if trace.rule_compliant else ''}"
                )

    print(f"\nsetting {setting}: {n} plans, {errors} API/output errors")
    if n:
        print(f"  plans with a rule violation: {failed}/{n} ({failed / n:.0%})")
        print(f"  by rule (plans): {dict(sorted(rules.items()))}")
        print(f"  full success: {success}/{n} ({success / n:.0%})")
        print(f"  tokens: {dict(tokens)}")


if __name__ == "__main__":
    main()
