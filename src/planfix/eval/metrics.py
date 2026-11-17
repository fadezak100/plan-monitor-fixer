"""Per-repair outcome metrics from the records saved by scripts/run_repairs.py.

One row per (failed initial plan, condition):

* `repaired`   the final plan breaks no rule
* `success`    the final plan breaks no rule, meets the goal, and tau2 agrees
* `goal_lost`  the final plan breaks no rule but misses the goal (e.g. the model dropped
               the step it could not place)
* `new_error`  some repair round broke a rule in a way the initial plan did not: a
               (rule, tool) pair that is not among the initial plan's violations
* `rounds`     repair rounds used
* `input_tokens` / `output_tokens`  summed over the repair rounds (input includes cache
               reads and writes)
"""

from __future__ import annotations


def kinds(violations: list[list]) -> set[tuple[str, str]]:
    """(rule, tool) per violation; violations are [step, rule, tool, message]."""
    return {(v[1], v[2]) for v in violations}


def outcome(rec: dict) -> dict:
    initial = kinds(rec["initial_violations"])
    usage = [r["usage"] for r in rec["rounds"] if r["usage"]]
    return {
        **{k: rec[k] for k in ("task_id", "family_id", "form", "pattern", "run", "condition")},
        "repaired": rec["rule_compliant"],
        "success": rec["success"],
        "goal_lost": rec["rule_compliant"] and not rec["success"],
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
    "new_error",
    "rounds",
    "input_tokens",
    "output_tokens",
)
