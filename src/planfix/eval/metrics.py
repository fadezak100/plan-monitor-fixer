"""Per-repair outcome metrics from the records saved by scripts/run_repairs.py.

One row per (failed initial plan, condition):

* `repaired`   the final plan breaks no rule
* `success`    the final plan breaks no rule, meets the goal, and tau2 agrees
* `goal_lost`  the final plan breaks no rule but misses the goal (e.g. the model dropped
               the step it could not place)
* `dropped_action`  the final plan breaks no rule but leaves out an action the customer
               confirmed (planfix/checker/coverage.py); None if the task is not given
* `new_error`  some repair round broke a rule in a way the initial plan did not: a
               (rule, tool) pair that is not among the initial plan's violations
* `rounds`     repair rounds used
* `input_tokens` / `output_tokens`  summed over the repair rounds (input includes cache
               reads and writes)
"""

from __future__ import annotations

from planfix.checker.coverage import Pair, missing_confirmed
from planfix.model.actions import ToolCall


def kinds(violations: list[list]) -> set[tuple[str, str]]:
    """(rule, tool) per violation; violations are [step, rule, tool, message]."""
    return {(v[1], v[2]) for v in violations}


def outcome(rec: dict, confirmed: list[Pair] | None = None) -> dict:
    """`confirmed`: the task's confirmed (tool, target) pairs, needed for `dropped_action`."""
    initial = kinds(rec["initial_violations"])
    dropped = None
    if confirmed is not None:
        final = [ToolCall(c["name"], c["args"]) for c in rec.get("final_calls", [])]
        dropped = rec["rule_compliant"] and bool(missing_confirmed(confirmed, final))
    usage = [r["usage"] for r in rec["rounds"] if r["usage"]]
    return {
        **{k: rec[k] for k in ("task_id", "family_id", "form", "pattern", "run", "condition")},
        "repaired": rec["rule_compliant"],
        "success": rec["success"],
        "goal_lost": rec["rule_compliant"] and not rec["success"],
        "dropped_action": dropped,
        "new_error": any(kinds(r["violations"] or []) - initial for r in rec["rounds"]),
        "output_error": any(r["error"] for r in rec["rounds"]),
        "rounds": len(rec["rounds"]),
        "input_tokens": sum(
            u["input_tokens"] + u["cache_read_input_tokens"] + u["cache_creation_input_tokens"]
            for u in usage
        ),
        "output_tokens": sum(u["output_tokens"] for u in usage),
    }


METRICS = (
    "success",
    "repaired",
    "goal_lost",
    "dropped_action",
    "new_error",
    "rounds",
    "input_tokens",
    "output_tokens",
)
