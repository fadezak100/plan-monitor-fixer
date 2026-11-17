"""Full-trace feedback: the violation, the failing step, and every step with its state changes."""

from __future__ import annotations

from planfix.checker.simulate import Trace
from planfix.feedback.render import (
    REVISE,
    first_failing_step,
    render_call,
    render_changes,
    render_failure,
)


def render(trace: Trace) -> str:
    failing = first_failing_step(trace)
    if failing is None:
        raise ValueError("full-trace feedback needs a trace with a violation")
    lines = render_failure(failing) + ["", "Simulation of the whole plan:"]
    for step in trace.steps:
        lines += [render_call(step), *render_changes(step)]
    return "\n".join([*lines, "", REVISE])
