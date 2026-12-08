"""Feedback rendering, minimal-history slicing, and the leakage test."""

import re
from pathlib import Path

import pytest
from conftest import NEW_ADDR, call

from planfix.checker.simulate import simulate
from planfix.eval.tau_oracle import fresh_db, gold_write_calls, source_tasks
from planfix.feedback import RENDERERS
from planfix.feedback.minimal import backward_slice
from planfix.feedback.render import first_failing_step
from planfix.model.actions import ToolCall
from planfix.model.goals import Goal
from planfix.model.state import from_tau2_db
from planfix.tasks.schema import load_tasks

TASKS = load_tasks(Path(__file__).resolve().parents[1] / "data" / "tasks")
ONE_SHOT = ("exchange_delivered_order_items", "modify_pending_order_items")


def _modify(**kw):
    args = {"order_id": "#P", "item_ids": ["i1"], "new_item_ids": ["i2"]}
    return call("modify_pending_order_items", **{**args, "payment_method_id": "cc1", **kw})


def _sliced(trace) -> list[int]:
    return [s.index for s in backward_slice(trace, first_failing_step(trace))]


def test_slice_keeps_the_step_that_used_the_one_shot(state):
    plan = [
        call("modify_pending_order_address", order_id="#P", **NEW_ADDR),
        call("cancel_pending_order", order_id="#D", reason="no longer needed"),  # R1, no effect
        _modify(),
        _modify(item_ids=["j1"], new_item_ids=["j2"]),  # R2: second item change on #P
    ]
    trace = simulate(plan, state)
    assert [(v.step, v.rule_id) for v in trace.violations] == [(1, "R1"), (3, "R2")]
    # First failing step is the R1 cancel; nothing earlier caused it.
    assert _sliced(trace) == []
    # Drop the cancel: the R2 failure is caused by the item change, not the address change.
    trace = simulate([plan[0], plan[2], plan[3]], state)
    assert _sliced(trace) == [1]


def test_slice_follows_gift_card_balance(state):
    """A refund to the gift card earlier in the plan is history for a later balance check."""
    state.orders["#P"].payments[0].payment_method_id = "gc1"
    plan = [
        call("cancel_pending_order", order_id="#P", reason="no longer needed"),  # gc1 += 130
        call(
            "exchange_delivered_order_items",
            order_id="#D",
            item_ids=["i1"],
            new_item_ids=["i2"],
            payment_method_id="gc1",
        ),
    ]
    assert simulate(plan, state).rule_compliant
    state.payment_methods["gc1"].balance = -200.0  # make the exchange fail even after refund
    trace = simulate(plan, state)
    assert [(v.step, v.rule_id) for v in trace.violations] == [(1, "R6")]
    assert _sliced(trace) == [0]


def test_no_history_for_static_failures(state):
    trace = simulate([_modify(new_item_ids=["i3"])], state)  # i3 unavailable; catalog is static
    assert _sliced(trace) == []


def test_renderers_differ_only_in_history(state):
    plan = [
        call("modify_pending_order_address", order_id="#P", **NEW_ADDR),
        _modify(),
        _modify(item_ids=["j1"], new_item_ids=["j2"]),
    ]
    trace = simulate(plan, state)
    binary, full, minimal = (
        RENDERERS[c](trace) for c in ("binary", "full_trace", "minimal_history")
    )
    assert "R2" not in binary and "step 2" not in binary
    for text in (full, minimal):
        assert "Failing step 2: modify_pending_order_items" in text and "R2 (one-shot" in text
    assert "modify_pending_order_address" in full and "modify_pending_order_address" not in minimal
    assert "order #P status: 'pending' -> 'pending (item modified)'" in minimal


def test_renderers_need_a_violation(state):
    trace = simulate([_modify()], state)
    for name in ("full_trace", "minimal_history"):
        with pytest.raises(ValueError):
            RENDERERS[name](trace)


# --------------------------------------------------------------------------- leakage

ID = re.compile(r"#W\d+|\b\d{10}\b|(?:credit_card|gift_card|paypal)_\d+")


def _failing_plans(task):
    """Perturbations of the gold plan that the checker rejects."""
    gold = gold_write_calls(source_tasks()[task.source_task_id])
    plans = []
    for i, c in enumerate(gold):
        if c.name in ONE_SHOT and len(c.args["item_ids"]) > 1:  # split the batch (R2)
            split = [
                ToolCall(c.name, {**c.args, "item_ids": [a], "new_item_ids": [b]})
                for a, b in zip(c.args["item_ids"], c.args["new_item_ids"])
            ]
            plans.append(gold[:i] + split + gold[i + 1 :])
        plans.append(gold[:i] + [c, c] + gold[i + 1 :])  # repeat a step
    return plans


def _visible_ids(task, plan) -> set[str]:
    """Ids the model has already seen in its own plan or that belong to orders it touched."""
    state = from_tau2_db(fresh_db(), task.user_id)
    seen = set(ID.findall(" ".join(str(c.args) for c in plan)))
    for oid in [o for o in seen if o in state.orders]:
        o = state.orders[oid]
        seen |= {i.item_id for i in o.items} | {p.payment_method_id for p in o.payments}
    return seen


@pytest.mark.parametrize("task", TASKS, ids=lambda t: t.task_id)
def test_feedback_does_not_leak(task):
    gold_goal = task.goal
    for plan in _failing_plans(task):
        state = from_tau2_db(fresh_db(), task.user_id, task.confirmation_pairs())
        with_goal = simulate(plan, state, gold_goal)
        without_goal = simulate(plan, state, Goal(atoms=[]))
        if with_goal.rule_compliant:
            continue
        for name, render in RENDERERS.items():
            text = render(with_goal)
            # The goal never influences feedback...
            assert text == render(without_goal), name
            # ...and feedback names no id the model has not already used or been shown
            # as part of an order it acted on.
            assert set(ID.findall(text)) <= _visible_ids(task, plan), name
