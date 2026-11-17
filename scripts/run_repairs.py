"""Week 4: run every feedback condition on the saved failed initial plans.

Reads <paths.initial>/plans.jsonl (scripts/gen_plans.py), takes every plan that breaks a
rule, and runs each condition from that same plan and conversation, up to max_repairs
rounds. Each round's plan is checked on the formal model; the final plan is also scored in
tau2. Results go to runs/repair/results.jsonl, API calls to calls.jsonl next to it.

    uv run python scripts/run_repairs.py
    uv run python scripts/run_repairs.py --conditions binary --limit 2 --out runs/repair_smoke

Safe to rerun: (task, run, condition) triples already saved are skipped. Refusals and
truncated or invalid outputs end that repair and are saved in its round; any other API
error stops the run. Needs ANTHROPIC_API_KEY (or `ant auth login`).
"""

import argparse
import json
import subprocess
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import yaml
from dotenv import load_dotenv

from planfix.agent.llm import LLM
from planfix.agent.repair import repair
from planfix.checker.simulate import Trace, simulate
from planfix.eval.tau_oracle import fresh_db, score
from planfix.model.actions import ToolCall
from planfix.model.state import from_tau2_db
from planfix.tasks.schema import AdaptedTask, load_tasks

ROOT = Path(__file__).resolve().parents[1]


def violations(trace: Trace) -> list[list]:
    """(step, rule, tool, message) per violation; the tool identifies the kind of error."""
    return [[v.step, v.rule_id, trace.steps[v.step].call.name, v.message] for v in trace.violations]


def one_repair(llm: LLM, task: AdaptedTask, saved: dict, condition: str, max_rounds: int) -> dict:
    initial = from_tau2_db(fresh_db(), task.user_id, task.confirmation_pairs())
    calls = [ToolCall(c["name"], c["args"]) for c in saved["calls"]]
    trace = simulate(calls, initial, task.goal)
    rounds = repair(
        llm, task, initial, saved["messages"], trace, condition, max_rounds, saved["run"]
    )
    rec = {k: saved[k] for k in ("task_id", "family_id", "form", "pattern", "run")} | {
        "condition": condition,
        "initial_violations": violations(trace),
        "rounds": [
            {
                "index": r.index,
                "feedback": r.feedback,
                "error": r.error,
                "calls": [c.to_dict() for c in r.calls],
                "violations": violations(r.trace) if r.trace else None,
                "unmet_goal": r.trace.unmet_goal if r.trace else None,
                "usage": r.usage.__dict__ if r.usage else None,
            }
            for r in rounds
        ],
    }
    last = rounds[-1]
    if last.error:  # no usable final plan
        return rec | {"final_error": last.error, "rule_compliant": False, "success": False}
    oracle = score(task, last.calls)
    return rec | {
        "final_calls": [c.to_dict() for c in last.calls],
        "rule_compliant": last.trace.rule_compliant,
        "unmet_goal": last.trace.unmet_goal,
        "tau2_errors": oracle.errors,
        "tau2_unmet_goal": oracle.unmet_goal,
        "success": last.trace.success and oracle.success,
    }


def load(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


def main() -> None:
    load_dotenv(ROOT / ".env")
    cfg = yaml.safe_load((ROOT / "configs" / "experiment.yaml").read_text())
    ap = argparse.ArgumentParser()
    ap.add_argument("--conditions", nargs="*", default=cfg["experiment"]["conditions"])
    ap.add_argument("--initial", type=Path, default=ROOT / cfg["paths"]["initial"])
    ap.add_argument("--out", type=Path, default=ROOT / cfg["paths"]["runs"] / "repair")
    ap.add_argument("--limit", type=int, help="only the first N failed plans (smoke test)")
    ap.add_argument("--workers", type=int, default=4)
    args = ap.parse_args()

    tasks = {t.task_id: t for t in load_tasks(ROOT / cfg["paths"]["tasks"])}
    failed = [
        p
        for p in load(args.initial / "plans.jsonl")
        if "error" not in p and not p["rule_compliant"]
    ]
    failed = failed[: args.limit]
    results_path = args.out / "results.jsonl"
    done = {(r["task_id"], r["run"], r["condition"]) for r in load(results_path)}
    todo = [
        (p, c) for p in failed for c in args.conditions if (p["task_id"], p["run"], c) not in done
    ]
    print(
        f"{len(failed)} failed plans x {len(args.conditions)} conditions: "
        f"{len(done)} saved, {len(todo)} to do"
    )
    if not todo:
        return
    args.out.mkdir(parents=True, exist_ok=True)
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
    max_rounds = cfg["experiment"]["max_repairs"]

    def work(item: tuple[dict, str]) -> None:
        saved, condition = item
        rec = one_repair(llm, tasks[saved["task_id"]], saved, condition, max_rounds)
        with lock, results_path.open("a") as f:
            f.write(json.dumps(rec) + "\n")
        verdict = (
            "success"
            if rec["success"]
            else rec.get("final_error")
            or ("rule broken" if not rec["rule_compliant"] else "goal unmet")
        )
        print(
            f"{saved['task_id']} run {saved['run']} {condition}: "
            f"{verdict} ({len(rec['rounds'])} rounds)",
            flush=True,
        )

    work(todo[0])  # first call alone, so the cached system prompt is written once
    with ThreadPoolExecutor(args.workers) as pool:
        for _ in pool.map(work, todo[1:]):  # re-raises the first API error
            pass


if __name__ == "__main__":
    main()
