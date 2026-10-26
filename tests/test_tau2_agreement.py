"""The formal model must agree with the pinned tau2 environment.

For each adapted task: the gold plan is accepted by both, ends in the same state, and
meets the drafted goal. Mutated plans must be rejected by both at the same step, except
for the deliberate differences documented in planfix/model/actions.py.
"""

from pathlib import Path

import pytest

from planfix.checker.simulate import simulate
from planfix.eval.tau_oracle import execute, fresh_db, gold_write_calls, source_tasks
from planfix.model.actions import ToolCall
from planfix.model.state import from_tau2_db
from planfix.tasks.schema import load_tasks

TASKS = load_tasks(Path(__file__).resolve().parents[1] / "data" / "tasks")
ONE_SHOT = ("exchange_delivered_order_items", "modify_pending_order_items")


def _setup(task):
    gold = gold_write_calls(source_tasks()[task.source_task_id])
    state = from_tau2_db(fresh_db(), task.user_id, task.confirmation_pairs())
    return gold, state


@pytest.mark.parametrize("task", TASKS, ids=lambda t: t.task_id)
def test_gold_plan_agrees(task):
    gold, state = _setup(task)
    trace = simulate(gold, state, task.goal)
    tau_db, tau_errors = execute(gold)
    assert tau_errors == []
    assert trace.violations == []
    assert trace.unmet_goal == []
    expected = from_tau2_db(tau_db, task.user_id).snapshot()
    assert trace.final_state.snapshot() == expected


def _split(call: ToolCall) -> list[ToolCall]:
    return [
        ToolCall(call.name, {**call.args, "item_ids": [a], "new_item_ids": [b]})
        for a, b in zip(call.args["item_ids"], call.args["new_item_ids"])
    ]


SPLITTABLE = [
    t
    for t in TASKS
    if any(
        c.name in ONE_SHOT and len(c.args["item_ids"]) > 1
        for c in gold_write_calls(source_tasks()[t.source_task_id])
    )
]


@pytest.mark.parametrize("task", SPLITTABLE, ids=lambda t: t.task_id)
def test_split_one_shot_rejected_by_both(task):
    gold, state = _setup(task)
    plan = [s for c in gold for s in (_split(c) if c.name in ONE_SHOT else [c])]
    trace = simulate(plan, state)
    _, tau_errors = execute(plan)
    model_steps = [(v.step) for v in trace.violations if v.rule_id == "R2"]
    assert model_steps, "model must flag R2"
    assert model_steps == [step for step, _ in tau_errors]


ADDR_AND_ITEMS = [
    t
    for t in TASKS
    if {"modify_pending_order_address", "modify_pending_order_items"}
    <= {c.name for c in gold_write_calls(source_tasks()[t.source_task_id])}
]


@pytest.mark.parametrize("task", ADDR_AND_ITEMS, ids=lambda t: t.task_id)
def test_address_after_items_is_documented_difference(task):
    """policy.md locks the order after items change; tau2 still allows the address edit."""
    gold, state = _setup(task)
    items = [c for c in gold if c.name == "modify_pending_order_items"]
    others = [c for c in gold if c.name != "modify_pending_order_items"]
    plan = items + others
    trace = simulate(plan, state)
    _, tau_errors = execute(plan)
    assert any(v.rule_id == "R2" for v in trace.violations)
    assert tau_errors == []


RETURNS = [
    t
    for t in TASKS
    if any(
        c.name == "return_delivered_order_items"
        for c in gold_write_calls(source_tasks()[t.source_task_id])
    )
]


@pytest.mark.parametrize("task", RETURNS, ids=lambda t: t.task_id)
def test_return_to_other_non_gift_method_rejected_by_both(task):
    gold, state = _setup(task)
    db = fresh_db()
    plan = []
    for c in gold:
        if c.name == "return_delivered_order_items":
            original = db.orders[c.args["order_id"]].payment_history[0].payment_method_id
            other = next(
                (
                    pm
                    for pm in state.payment_methods.values()
                    if not pm.is_gift_card and pm.id != original
                ),
                None,
            )
            if other is None:
                pytest.skip("user has no second non-gift-card payment method")
            c = ToolCall(c.name, {**c.args, "payment_method_id": other.id})
        plan.append(c)
    trace = simulate(plan, state)
    _, tau_errors = execute(plan)
    assert [v.step for v in trace.violations] == [s for s, _ in tau_errors]
    assert all(v.rule_id == "R4" for v in trace.violations)
