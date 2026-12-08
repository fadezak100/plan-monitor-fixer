"""Week 3: generate, check and score the initial plans (every task x runs_per_task).

Each plan is checked on the formal model and scored in tau2, then saved with its
conversation to <paths.initial>/plans.jsonl. Week 4 starts every repair condition from
these saved plans. Every API call is logged to calls.jsonl next to it.

    uv run python scripts/gen_plans.py                  # all tasks, as configured
    uv run python scripts/gen_plans.py --tasks g000-plain g000-long --out runs/initial_smoke
    uv run python scripts/gen_plans.py --summary        # report on what is saved, no API calls

Safe to rerun: (task, run) pairs already saved are skipped. Refusals and truncated or
invalid outputs are saved as errors and counted; any other API error stops the run.
Needs ANTHROPIC_API_KEY (or `ant auth login`).
"""

import argparse
import json
import re
import subprocess
import threading
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import yaml
from dotenv import load_dotenv

from planfix.agent.llm import LLM, IncompleteOutputError, InvalidOutputError, RefusalError
from planfix.agent.planner import plan
from planfix.checker.simulate import simulate
from planfix.eval.tau_oracle import fresh_db, score, task_db
from planfix.model.state import from_tau2_db
from planfix.tasks.schema import AdaptedTask, load_tasks

ROOT = Path(__file__).resolve().parents[1]


def one_plan(llm: LLM, task: AdaptedTask, run: int) -> dict:
    rec = {
        "task_id": task.task_id,
        "family_id": task.family_id,
        "form": task.task_id.rpartition("-")[2],  # plain | long
        "pattern": m.group(1) if (m := re.search(r"pattern=(\w+)", task.review.notes)) else None,
        "run": run,
    }
    try:
        result, usage, messages = plan(llm, task, task_db(task), run)
    except (RefusalError, IncompleteOutputError, InvalidOutputError) as e:
        return rec | {"error": f"{type(e).__name__}: {e}"}
    calls = result.tool_calls()
    state = from_tau2_db(task_db(task), task.user_id, task.confirmation_pairs())
    trace = simulate(calls, state, task.goal)
    oracle = score(task, calls)
    return rec | {
        "calls": [c.to_dict() for c in calls],
        "violations": [[v.step, v.rule_id, v.message] for v in trace.violations],
        "rule_compliant": trace.rule_compliant,
        "unmet_goal": trace.unmet_goal,
        "tau2_errors": oracle.errors,
        "tau2_unmet_goal": oracle.unmet_goal,
        "success": trace.success and oracle.success,
        "usage": usage.__dict__,
        "messages": messages,  # the conversation repair rounds extend
    }


def load(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


def rate(rows: list[dict]) -> str:
    bad = sum(not r["rule_compliant"] for r in rows)
    return f"{bad}/{len(rows)} ({bad / len(rows):.0%})" if rows else "-"


def summary(rows: list[dict]) -> None:
    errors = [r for r in rows if "error" in r]
    ok = [r for r in rows if "error" not in r]
    print(f"\n{len(ok)} plans, {len(errors)} refused/truncated/invalid outputs")
    if not ok:
        return
    failed = [r for r in ok if not r["rule_compliant"]]
    print(f"plans with a rule violation: {rate(ok)}")
    for key in ("form", "pattern"):
        groups = defaultdict(list)
        for r in ok:
            groups[r[key]].append(r)
        print(f"  by {key}: " + ", ".join(f"{k} {rate(v)}" for k, v in sorted(groups.items())))
    rules = Counter(rule for r in failed for rule in {v[1] for v in r["violations"]})
    print(f"  by rule (plans): {dict(sorted(rules.items()))}")
    print(
        f"  tasks with a failed plan: {len({r['task_id'] for r in failed})}"
        f", families: {len({r['family_id'] for r in failed})}"
    )
    goal_only = sum(r["rule_compliant"] and not r["success"] for r in ok)
    print(f"rule-compliant but goal unmet or tau2 error: {goal_only}/{len(ok)}")
    print(f"full success: {sum(r['success'] for r in ok)}/{len(ok)}")
    # A plan the checker passes must also run in tau2; the reverse need not hold.
    odd = [r for r in ok if r["rule_compliant"] and r["tau2_errors"]]
    print(
        f"checker passes but tau2 rejects a call: {len(odd)}"
        + (f" -> {sorted({r['task_id'] for r in odd})}" if odd else "")
    )
    tokens = Counter()
    for r in ok:
        tokens.update(r["usage"])
    print(f"tokens: {dict(tokens)}")


def main() -> None:
    load_dotenv(ROOT / ".env")
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", type=Path, default=ROOT / "configs" / "experiment.yaml")
    known, _ = ap.parse_known_args()
    cfg = yaml.safe_load(known.config.read_text())
    ap.add_argument("--tasks", nargs="*", help="task ids (default: all)")
    ap.add_argument("--runs", type=int, default=cfg["experiment"]["runs_per_task"])
    ap.add_argument("--out", type=Path, default=ROOT / cfg["paths"]["initial"])
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--summary", action="store_true", help="only report on saved plans")
    args = ap.parse_args()
    plans_path = args.out / "plans.jsonl"
    if args.summary:
        return summary(load(plans_path))

    args.out.mkdir(parents=True, exist_ok=True)
    tasks = load_tasks(ROOT / cfg["paths"]["tasks"])
    if args.tasks:
        tasks = [t for t in tasks if t.task_id in args.tasks]
    done = {(r["task_id"], r["run"]) for r in load(plans_path)}
    todo = [(t, run) for t in tasks for run in range(args.runs) if (t.task_id, run) not in done]
    print(f"{len(tasks)} tasks x {args.runs} runs: {len(done)} saved, {len(todo)} to do")
    if not todo:
        return summary(load(plans_path))

    version = subprocess.run(
        ["git", "describe", "--tags", "--always", "--dirty"],
        cwd=ROOT,
        check=False,
        capture_output=True,
        text=True,
    ).stdout.strip()
    with (args.out / "meta.jsonl").open("a") as f:
        f.write(json.dumps({"git": version, "config": cfg, "todo": len(todo)}) + "\n")
    print(f"code version: {version}")

    llm = LLM(
        cfg["model"]["id"],
        cfg["model"]["effort"],
        cfg["model"]["max_tokens"],
        args.out / "calls.jsonl",
    )
    fresh_db()  # load the DB once before the threads start
    lock = threading.Lock()

    def work(item: tuple[AdaptedTask, int]) -> None:
        task, run = item
        rec = one_plan(llm, task, run)
        with lock, plans_path.open("a") as f:
            f.write(json.dumps(rec) + "\n")
        verdict = (
            rec.get("error")
            or ",".join(sorted({v[1] for v in rec["violations"]}))
            or ("ok" if rec["success"] else "ok (goal unmet)")
        )
        print(f"{task.task_id} run {run}: {verdict}", flush=True)

    work(todo[0])  # first call alone, so the cached system prompt is written once
    with ThreadPoolExecutor(args.workers) as pool:
        for _ in pool.map(work, todo[1:]):  # re-raises the first API error
            pass
    summary(load(plans_path))


if __name__ == "__main__":
    main()
