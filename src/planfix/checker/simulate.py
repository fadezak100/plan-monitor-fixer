"""Deterministic plan simulation on the formal model.

Week 1 scope: run a plan step by step, record per-step pre/post snapshots, violations and
read/write sets, and evaluate the goal. Feedback rendering and slicing build on `Trace`
in week 2.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from planfix.model.actions import ToolCall, apply
from planfix.model.rules import Violation
from planfix.model.state import StateKey, diff


@dataclass
class Step:
    index: int
    call: ToolCall
    violations: list[Violation]
    reads: set[StateKey]
    writes: set[StateKey]
    changes: dict[StateKey, tuple]  # key -> (old, new); empty if the step failed


@dataclass
class Trace:
    steps: list[Step]
    final_state: object  # the domain's state
    unmet_goal: list[str] = field(default_factory=list)

    @property
    def violations(self) -> list[Violation]:
        return [v for s in self.steps for v in s.violations]

    @property
    def first_violation(self) -> Violation | None:
        vs = self.violations
        return vs[0] if vs else None

    @property
    def rule_compliant(self) -> bool:
        return not self.violations

    @property
    def success(self) -> bool:
        """Whole request completed without breaking any rule."""
        return self.rule_compliant and not self.unmet_goal


def simulate(plan: list[ToolCall], initial, goal=None) -> Trace:
    state = initial.copy()
    steps: list[Step] = []
    for i, call in enumerate(plan):
        before = state.snapshot()
        # A domain other than Retail brings its own actions with its state.
        step = getattr(state, "apply_call", None)
        out = step(call, i) if step is not None else apply(state, call, i)
        steps.append(
            Step(i, call, out.violations, out.reads, out.writes, diff(before, state.snapshot()))
        )
    unmet = goal.evaluate(initial, state) if goal is not None else []
    return Trace(steps, state, unmet)
