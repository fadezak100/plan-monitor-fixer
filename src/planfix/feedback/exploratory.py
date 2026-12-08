"""Exploratory feedback variants, added after the freeze (not part of the frozen study).

The frozen runs showed that minimal-history and full-trace repairs sometimes delete the
failing step instead of moving it, while binary repairs never do. These variants remove
parts of the minimal-history feedback to see which part goes with the deletions:

    binary                 nothing but "the plan breaks the policy"
    step_only              + which step failed
    minimal_no_policy      + the violation message and the causal history
    minimal_history        + the policy text of the violated rule   (frozen condition)

A second kind of variant adds the completeness check to a frozen condition
(`full_trace_coverage`, `minimal_history_coverage`): the violation feedback is unchanged,
but a rule-compliant repair that leaves out a confirmed action gets `missing_actions`
feedback instead of ending the loop (see planfix/checker/coverage.py and agent/repair.py).
`full_trace_coverage_state` (second experiment) also shows the simulation of the plan in
that feedback.
"""

from __future__ import annotations

from planfix.checker.simulate import Trace
from planfix.domain import policy_name
from planfix.feedback.minimal import backward_slice
from planfix.feedback.render import (
    REVISE,
    first_failing_step,
    render_call,
    render_changes,
)
from planfix.model.rules import RULES


def step_only(trace: Trace) -> str:
    failing = first_failing_step(trace)
    if failing is None:
        raise ValueError("step-only feedback needs a trace with a violation")
    return f"The plan breaks the {policy_name()}.\n\nFailing {render_call(failing)}\n\n{REVISE}"


def minimal_no_policy(trace: Trace) -> str:
    failing = first_failing_step(trace)
    if failing is None:
        raise ValueError("minimal-history feedback needs a trace with a violation")
    lines = [f"The plan breaks the {policy_name()}.", "", f"Failing {render_call(failing)}"]
    lines += [f"- {v.rule_id} ({RULES[v.rule_id].name}): {v.message}" for v in failing.violations]
    history = backward_slice(trace, failing)
    if history:
        lines += ["", "Earlier steps that led to this failure:"]
        for step in history:
            lines += [render_call(step), *render_changes(step)]
    else:
        lines += ["", "No earlier step caused this failure."]
    return "\n".join([*lines, "", REVISE])


def missing_actions(missing: list[tuple[str, str]]) -> str:
    """Feedback for a rule-compliant plan that leaves out confirmed actions.

    Uses the same "tool on target" wording as the planner prompt's confirmed-actions list.
    """
    if not missing:
        raise ValueError("missing-actions feedback needs at least one missing action")
    lines = [
        "The plan breaks no rule, but it leaves out actions the customer confirmed:",
        *(f"- {tool} on {target}" for tool, target in missing),
        "",
        "Every confirmed action must be in the plan.",
    ]
    return "\n".join([*lines, "", REVISE])


def missing_actions_with_state(missing: list[tuple[str, str]], trace: Trace) -> str:
    """`missing_actions` plus the checker's simulation of the plan as it stands.

    Added for the second experiment: a model that left an action out because it believed
    the action impossible (a gift card that cannot cover a charge) repeats the same plan
    when it is only told the action is missing. The simulation shows the state the plan
    reaches, e.g. the gift card balance after a refund. It is the model's own plan run on
    the model, so it reveals nothing about the goal.
    """
    lines = missing_actions(missing).split("\n")[:-2]
    lines += ["", "Simulation of the plan as it stands:"]
    for step in trace.steps:
        lines += [render_call(step), *render_changes(step)]
    if not trace.steps:
        lines.append("  (the plan has no steps)")
    return "\n".join([*lines, "", REVISE])


EXPLORATORY = {"step_only": step_only, "minimal_no_policy": minimal_no_policy}
COVERAGE_SUFFIX = "_coverage"
COVERAGE = ("binary_coverage", "full_trace_coverage", "minimal_history_coverage")
# Full-trace feedback for violations; for omissions, the missing actions plus the simulation.
COVERAGE_STATE = "full_trace_coverage_state"
