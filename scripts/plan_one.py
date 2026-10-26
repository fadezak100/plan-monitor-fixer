"""Smoke test: ask the model for a plan on one task, then check it.

Needs ANTHROPIC_API_KEY (or `ant auth login`). Log lines go to runs/smoke/calls.jsonl.

Usage: uv run python scripts/plan_one.py t000
"""

import sys
from pathlib import Path

import yaml
from dotenv import load_dotenv

from planfix.agent.llm import LLM
from planfix.agent.planner import plan
from planfix.checker.simulate import simulate
from planfix.eval.tau_oracle import execute, fresh_db
from planfix.model.state import from_tau2_db
from planfix.tasks.schema import AdaptedTask

ROOT = Path(__file__).resolve().parents[1]


def main(task_id: str) -> None:
    load_dotenv(ROOT / ".env")
    cfg = yaml.safe_load((ROOT / "configs" / "experiment.yaml").read_text())
    task = AdaptedTask.load(ROOT / cfg["paths"]["tasks"] / f"{task_id}.json")
    llm = LLM(
        cfg["model"]["id"],
        cfg["model"]["effort"],
        cfg["model"]["max_tokens"],
        ROOT / cfg["paths"]["runs"] / "smoke" / "calls.jsonl",
    )

    result, usage, _ = plan(llm, task, fresh_db(), run=0)
    calls = result.tool_calls()
    for i, c in enumerate(calls):
        print(f"step {i}: {c.name} {c.args}")
    print(f"tokens: {usage}")

    state = from_tau2_db(fresh_db(), task.user_id, task.confirmation_pairs())
    trace = simulate(calls, state, task.goal)
    _, tau_errors = execute(calls)
    print("violations:", [(v.step, v.rule_id, v.message) for v in trace.violations] or "none")
    print("unmet goal:", trace.unmet_goal or "none")
    print("tau2 errors:", tau_errors or "none")
    print("SUCCESS" if trace.success else "FAIL")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "t000")
