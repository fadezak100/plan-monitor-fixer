"""One or more positive and negative cases per rule, on the synthetic state in conftest."""

import dataclasses

from conftest import NEW_ADDR, call

from planfix.checker.simulate import simulate
from planfix.model.goals import Exchange, Goal


def rules(trace) -> list[tuple[int, str]]:
    return [(v.step, v.rule_id) for v in trace.violations]


def exchange(*pairs, pm="cc1", order="#D"):
    return call(
        "exchange_delivered_order_items",
        order_id=order,
        item_ids=[a for a, _ in pairs],
        new_item_ids=[b for _, b in pairs],
        payment_method_id=pm,
    )


def modify_items(*pairs, pm="cc1", order="#P"):
    return call(
        "modify_pending_order_items",
        order_id=order,
        item_ids=[a for a, _ in pairs],
        new_item_ids=[b for _, b in pairs],
        payment_method_id=pm,
    )


def modify_address(order="#P"):
    return call("modify_pending_order_address", order_id=order, **NEW_ADDR)


# ---------------------------------------------------------------- valid plans


def test_valid_batched_exchange(state):
    t = simulate([exchange(("i1", "i2"), ("j1", "j2"))], state)
    assert rules(t) == []
    assert t.final_state.orders["#D"].status == "exchange requested"


def test_valid_address_then_items(state):
    t = simulate([modify_address(), modify_items(("i1", "i2"))], state)
    assert rules(t) == []
    assert t.final_state.orders["#P"].status == "pending (item modified)"


# ---------------------------------------------------------------- R1 status gating


def test_r1_cancel_delivered(state):
    t = simulate([call("cancel_pending_order", order_id="#D", reason="no longer needed")], state)
    assert rules(t) == [(0, "R1")]


def test_r1_exchange_pending(state):
    assert rules(simulate([exchange(("i1", "i2"), order="#P")], state)) == [(0, "R1")]


def test_r1_return_after_exchange(state):
    plan = [
        exchange(("i1", "i2")),
        call(
            "return_delivered_order_items", order_id="#D", item_ids=["j1"], payment_method_id="cc1"
        ),
    ]
    assert rules(simulate(plan, state)) == [(1, "R1")]


# ---------------------------------------------------------------- R2 one-shot


def test_r2_split_exchange(state):
    """The tau2-documented failure: exchanging items one at a time."""
    plan = [exchange(("i1", "i2")), exchange(("j1", "j2"))]
    assert rules(simulate(plan, state)) == [(1, "R2")]


def test_r2_items_then_address(state):
    plan = [modify_items(("i1", "i2")), modify_address()]
    assert rules(simulate(plan, state)) == [(1, "R2")]


def test_r2_items_then_cancel(state):
    plan = [
        modify_items(("i1", "i2")),
        call("cancel_pending_order", order_id="#P", reason="no longer needed"),
    ]
    assert rules(simulate(plan, state)) == [(1, "R2")]


def test_r2_violation_keys_point_at_status(state):
    t = simulate([exchange(("i1", "i2")), exchange(("j1", "j2"))], state)
    assert t.first_violation.keys == (("order", "#D", "status"),)
    assert ("order", "#D", "status") in t.steps[0].writes


# ---------------------------------------------------------------- R3 replacement


def test_r3_cross_product(state):
    assert rules(simulate([exchange(("i1", "j2"))], state)) == [(0, "R3")]


def test_r3_unavailable(state):
    assert rules(simulate([exchange(("i1", "i3"))], state)) == [(0, "R3")]


def test_r3_same_option(state):
    assert rules(simulate([modify_items(("i1", "i1"))], state)) == [(0, "R3")]


# ---------------------------------------------------------------- R4 payment


def test_r4_return_to_non_original_card(state):
    plan = [
        call(
            "return_delivered_order_items", order_id="#D", item_ids=["i1"], payment_method_id="cc2"
        )
    ]
    assert rules(simulate(plan, state)) == [(0, "R4")]


def test_r4_return_to_gift_card_ok(state):
    plan = [
        call(
            "return_delivered_order_items", order_id="#D", item_ids=["i1"], payment_method_id="gc1"
        )
    ]
    assert rules(simulate(plan, state)) == []


def test_r6_gift_card_cannot_cover_difference(state):
    # i1 -> i2 costs +20; gc1 has 10
    assert rules(simulate([exchange(("i1", "i2"), pm="gc1")], state)) == [(0, "R6")]


def test_r6_gift_card_covers_small_difference(state):
    # j1 -> j2 costs +5; gc1 has 10
    t = simulate([modify_items(("j1", "j2"), pm="gc1")], state)
    assert rules(t) == []
    assert t.final_state.payment_methods["gc1"].balance == 5.0


def test_r4_unknown_payment_method(state):
    assert rules(simulate([exchange(("i1", "i2"), pm="paypal_x")], state)) == [(0, "R4")]


def test_r4_modify_payment_same_method(state):
    plan = [call("modify_pending_order_payment", order_id="#P", payment_method_id="cc1")]
    assert rules(simulate(plan, state)) == [(0, "R4")]


def test_r4_modify_payment_twice(state):
    plan = [
        call("modify_pending_order_payment", order_id="#P", payment_method_id="cc2"),
        call("modify_pending_order_payment", order_id="#P", payment_method_id="cc1"),
    ]
    assert rules(simulate(plan, state)) == [(1, "R4")]


# ---------------------------------------------------------------- R5 authorization


def test_r5_unconfirmed(state):
    state = dataclasses.replace(state, confirmations=frozenset())
    assert rules(simulate([exchange(("i1", "i2"))], state)) == [(0, "R5")]


def test_r5_other_users_order(state):
    assert rules(simulate([exchange(("i1", "i2"), order="#OTHER")], state)) == [(0, "R5")]


def test_r5_other_user_address(state):
    plan = [call("modify_user_address", user_id="u2", **NEW_ADDR)]
    assert rules(simulate(plan, state)) == [(0, "R5")]


# ---------------------------------------------------------------- semantics


def test_failed_step_has_no_effect(state):
    t = simulate([exchange(("i1", "i2"), order="#P")], state)
    assert t.steps[0].changes == {}
    assert t.final_state.snapshot() == state.snapshot()


def test_simulate_does_not_mutate_input(state):
    before = state.snapshot()
    simulate([exchange(("i1", "i2"))], state)
    assert state.snapshot() == before


def test_goal_and_frame(state):
    goal = Goal(atoms=[Exchange(order_id="#D", item_ids=["i1", "j1"], new_item_ids=["i2", "j2"])])
    assert simulate([exchange(("i1", "i2"), ("j1", "j2"))], state, goal).success
    partial = simulate([exchange(("i1", "i2"))], state, goal)
    assert partial.rule_compliant and not partial.success
    extra = simulate([exchange(("i1", "i2"), ("j1", "j2")), modify_address()], state, goal)
    assert any(m.startswith("frame: order #P") for m in extra.unmet_goal)
