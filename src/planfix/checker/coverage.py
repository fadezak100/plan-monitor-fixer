"""Completeness check: does a plan still contain every action the customer confirmed?

A rule-compliant plan can still fail the request by leaving a step out (the frozen runs
show repairs that delete the rejected step instead of moving it). The rule checker cannot
see that, and the hidden goal must not be revealed. The confirmed (tool, target) pairs are
already in the planner's prompt, so comparing the plan with them reveals nothing new.

This checks which actions are present, not their arguments: a plan with every confirmed
action but a wrong item or payment method passes.
"""

from __future__ import annotations

from collections.abc import Iterable

from planfix.model.actions import _REQUIRED_STATUS, ToolCall
from planfix.model.state import State

Pair = tuple[str, str]  # (tool, order id or user id)


def target(call: ToolCall) -> str:
    return (
        call.args.get("order_id")
        or call.args.get("reservation_id")
        or call.args.get("user_id")
        or ""
    )


def applicable(confirmed: Iterable[Pair], state: State) -> list[Pair]:
    """Confirmed pairs that could be carried out at all from the starting state.

    A customer can confirm something the policy never allows, such as cancelling a delivered
    order (R1). The plan must leave that out, so the completeness check must not ask for it.
    Only the starting status is used: an order that starts in the wrong status for a tool
    can never reach the right one.
    """
    out = []
    for tool, tgt in confirmed:
        order = state.orders.get(tgt)
        if (
            order is not None
            and tool in _REQUIRED_STATUS
            and order.status != _REQUIRED_STATUS[tool]
        ):
            continue
        out.append((tool, tgt))
    return out


def missing_confirmed(confirmed: Iterable[Pair], calls: Iterable[ToolCall]) -> list[Pair]:
    """Confirmed (tool, target) pairs that no call in the plan carries out, in confirmed order."""
    present = {(c.name, target(c)) for c in calls}
    seen: set[Pair] = set()
    missing = []
    for pair in confirmed:
        pair = tuple(pair)
        if pair not in present and pair not in seen:
            missing.append(pair)
        seen.add(pair)
    return missing
