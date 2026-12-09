"""Binary feedback: only that the plan is invalid."""

from __future__ import annotations

from planfix.checker.simulate import Trace
from planfix.domain import policy_name
from planfix.feedback.render import REVISE


def render(trace: Trace) -> str:
    return f"The plan breaks the {policy_name()}.\n\n{REVISE}"
