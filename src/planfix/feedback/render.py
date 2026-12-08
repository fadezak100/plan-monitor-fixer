"""Shared rendering for checker feedback: steps, state changes, and violations.

Feedback is built from a `Trace` only. It never reads `trace.unmet_goal` or the task goal:
goals are hidden from the model, and the leakage test enforces this.
"""

from __future__ import annotations

from planfix.checker.simulate import Step, Trace
from planfix.domain import policy_name
from planfix.model.rules import RULES, Violation
from planfix.model.state import StateKey

REVISE = "Output a corrected, complete plan (all steps, in order), not only the changed steps."


def first_failing_step(trace: Trace) -> Step | None:
    return next((s for s in trace.steps if s.violations), None)


def render_call(step: Step) -> str:
    args = ", ".join(f"{k}={v!r}" for k, v in step.call.args.items())
    return f"step {step.index}: {step.call.name}({args})"


def render_key(key: StateKey) -> str:
    match key:
        case ("order", oid, field):
            return f"order {oid} {field.replace('_', ' ')}"
        case ("payment_method", pmid, "balance"):
            return f"gift card {pmid} balance"
        case ("user", "address"):
            return "user default address"
    return " ".join(key)


def render_changes(step: Step) -> list[str]:
    if step.violations:
        return ["  rejected, no effect"]
    if not step.changes:
        return ["  no state change"]
    return [
        f"  {render_key(k)}: {old!r} -> {new!r}" for k, (old, new) in sorted(step.changes.items())
    ]


def render_violation(v: Violation) -> str:
    rule = RULES[v.rule_id]
    return f"{v.rule_id} ({rule.name}): {v.message}\n  policy: {rule.policy}"


def render_failure(step: Step) -> list[str]:
    """The failing step and every violation it raised."""
    lines = [f"The plan breaks the {policy_name()}.", "", f"Failing {render_call(step)}"]
    lines += [f"- {render_violation(v)}" for v in step.violations]
    return lines
