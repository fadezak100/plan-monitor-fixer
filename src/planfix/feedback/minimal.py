"""Minimal-history feedback (ours): the violation, the failing step, and only the earlier
steps that causally matter.

The history is a backward slice. Start from the state keys whose values made the failing
precondition fail (`Violation.keys`); walk earlier steps from last to first, keep a step if
it wrote one of the keys, and add that step's reads to the set. A violation that depends
on no earlier write (e.g. an unavailable variant) gets an empty history.
"""

from __future__ import annotations

from planfix.checker.simulate import Step, Trace
from planfix.feedback.render import (
    REVISE,
    first_failing_step,
    render_call,
    render_changes,
    render_failure,
)
from planfix.model.state import StateKey


def backward_slice(trace: Trace, failing: Step) -> list[Step]:
    needed: set[StateKey] = {k for v in failing.violations for k in v.keys}
    kept: list[Step] = []
    for step in reversed(trace.steps[: failing.index]):
        if step.writes & needed:
            kept.append(step)
            needed |= step.reads
    return kept[::-1]


def render(trace: Trace) -> str:
    failing = first_failing_step(trace)
    if failing is None:
        raise ValueError("minimal-history feedback needs a trace with a violation")
    lines = render_failure(failing)
    history = backward_slice(trace, failing)
    if history:
        lines += ["", "Earlier steps that led to this failure:"]
        for step in history:
            lines += [render_call(step), *render_changes(step)]
    else:
        lines += ["", "No earlier step caused this failure."]
    return "\n".join([*lines, "", REVISE])
