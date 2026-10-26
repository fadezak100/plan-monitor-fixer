"""Write actions of the retail model: preconditions (as rule checks) and effects.

Effects follow tau2's RetailTools (v2.0.0) so simulated states can be compared with the
real environment. Deliberate differences from tau2, where the model follows policy.md:

* After items are modified, the order is locked: tau2's `_is_pending_order` still allows
  address/payment changes on 'pending (item modified)'; policy.md does not (R2).
* Orders outside the authenticated user's account are rejected (R5); tau2 does not check.
* Exchange requires a *different* option, as policy.md says; tau2 only checks this for
  modify-items.
* Explicit confirmation is required for every write (R5); tau2 cannot check this.
* Modified items take their own variant's price; tau2 assigns every modified item the
  price of the last variant in the call. Goal predicates must not depend on item prices.

An action whose preconditions fail has no effect, matching tau2, where the tool raises
and leaves the database unchanged.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from planfix.model.rules import Violation
from planfix.model.state import (
    CANCEL_REASONS,
    CANCELLED,
    DELIVERED,
    EXCHANGE_REQUESTED,
    ITEMS_MODIFIED,
    PENDING,
    RETURN_REQUESTED,
    Payment,
    State,
    StateKey,
)

ADDRESS_FIELDS = ("address1", "address2", "city", "state", "country", "zip")


@dataclass(frozen=True)
class ToolCall:
    name: str
    args: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return {"name": self.name, "args": self.args}


@dataclass
class ActionOutcome:
    violations: list[Violation] = field(default_factory=list)
    reads: set[StateKey] = field(default_factory=set)
    writes: set[StateKey] = field(default_factory=set)

    @property
    def ok(self) -> bool:
        return not self.violations


class _Check:
    """Collects violations and read keys while checking one call."""

    def __init__(self, step: int):
        self.step = step
        self.out = ActionOutcome()

    def read(self, *keys: StateKey) -> None:
        self.out.reads.update(keys)

    def fail(self, rule_id: str, message: str, *keys: StateKey) -> None:
        self.read(*keys)
        self.out.violations.append(Violation(rule_id, self.step, message, tuple(keys)))


def _k_status(oid: str) -> StateKey:
    return ("order", oid, "status")


def _k_items(oid: str) -> StateKey:
    return ("order", oid, "items")


def _k_payments(oid: str) -> StateKey:
    return ("order", oid, "payments")


def _k_balance(pmid: str) -> StateKey:
    return ("payment_method", pmid, "balance")


# Statuses that mean the one-shot item change was already used (R2), per tool.
_LOCKED_BY_ONE_SHOT = {
    "cancel_pending_order": {ITEMS_MODIFIED},
    "modify_pending_order_items": {ITEMS_MODIFIED},
    "modify_pending_order_address": {ITEMS_MODIFIED},
    "modify_pending_order_payment": {ITEMS_MODIFIED},
    "exchange_delivered_order_items": {EXCHANGE_REQUESTED},
}

_REQUIRED_STATUS = {
    "cancel_pending_order": PENDING,
    "modify_pending_order_items": PENDING,
    "modify_pending_order_address": PENDING,
    "modify_pending_order_payment": PENDING,
    "exchange_delivered_order_items": DELIVERED,
    "return_delivered_order_items": DELIVERED,
}


def _check_order_access(c: _Check, state: State, tool: str, oid: str):
    """R5 ownership + confirmation, then R2 lock, then R1 status. Returns the order or None."""
    order = state.orders.get(oid)
    if order is None:
        c.fail("R5", f"order {oid} is not an order of the authenticated user {state.user_id}")
        return None
    if (tool, oid) not in state.confirmations:
        c.fail("R5", f"the user did not confirm {tool} on order {oid}")
    c.read(_k_status(oid))
    if order.status in _LOCKED_BY_ONE_SHOT.get(tool, ()):
        c.fail(
            "R2",
            f"order {oid} has status '{order.status}': its one-shot item change was already "
            f"used, so {tool} is no longer allowed",
            _k_status(oid),
        )
    elif order.status != _REQUIRED_STATUS[tool]:
        c.fail(
            "R1",
            f"{tool} requires status '{_REQUIRED_STATUS[tool]}' but order {oid} is "
            f"'{order.status}'",
            _k_status(oid),
        )
    return order


def _check_payment_method(c: _Check, state: State, pmid: str):
    pm = state.payment_methods.get(pmid)
    if pm is None:
        c.fail("R4", f"payment method {pmid} does not belong to user {state.user_id}")
    return pm


def _check_items_in_order(c: _Check, order, item_ids: list[str]) -> bool:
    c.read(_k_items(order.order_id))
    have = Counter(i.item_id for i in order.items)
    ok = True
    for iid, n in Counter(item_ids).items():
        if n > have[iid]:
            c.fail(
                "WF",
                f"item {iid} appears {n}x in the call but {have[iid]}x in order {order.order_id}",
                _k_items(order.order_id),
            )
            ok = False
    return ok


def _check_replacements(c: _Check, state: State, order, item_ids, new_item_ids) -> float | None:
    """R3 checks for each (old, new) pair. Returns the total price difference if computable,
    unrounded: tau2 rounds it for exchanges but not for item modifications."""
    if len(item_ids) != len(new_item_ids):
        c.fail("WF", "item_ids and new_item_ids must have the same length")
        return None
    diff = 0.0
    computable = True
    for old_id, new_id in zip(item_ids, new_item_ids):
        old = next((i for i in order.items if i.item_id == old_id), None)
        if old is None:
            computable = False
            continue
        variant = state.variant(old.product_id, new_id)
        if variant is None:
            c.fail(
                "R3",
                f"new item {new_id} is not a variant of product {old.product_id} "
                f"(the product of item {old_id})",
            )
            computable = False
            continue
        if new_id == old_id:
            c.fail("R3", f"new item {new_id} has the same option as the item it replaces")
        if not variant.available:
            c.fail("R3", f"new item {new_id} is not available")
        diff += variant.price - old.price
    return diff if computable else None


def _check_gift_card_covers(c: _Check, pm, amount: float | None, what: str) -> None:
    if pm is not None and pm.is_gift_card and amount is not None:
        c.read(_k_balance(pm.id))
        if pm.balance < amount:
            c.fail(
                "R4",
                f"gift card {pm.id} balance {pm.balance:.2f} cannot cover {what} {amount:.2f}",
                _k_balance(pm.id),
            )


# --------------------------------------------------------------------------- actions


def cancel_pending_order(state: State, args: dict, step: int) -> ActionOutcome:
    c = _Check(step)
    oid = args.get("order_id", "")
    order = _check_order_access(c, state, "cancel_pending_order", oid)
    if args.get("reason") not in CANCEL_REASONS:
        c.fail("WF", f"cancel reason must be one of {CANCEL_REASONS}, got {args.get('reason')!r}")
    if order is None or c.out.violations:
        return c.out
    refunds = []
    for p in order.payments:
        refunds.append(Payment("refund", p.amount, p.payment_method_id))
        pm = state.payment_methods.get(p.payment_method_id)
        if pm is not None and pm.is_gift_card:
            pm.balance = round(pm.balance + p.amount, 2)
            c.out.writes.add(_k_balance(pm.id))
    order.status = CANCELLED
    order.cancel_reason = args["reason"]
    order.payments.extend(refunds)
    c.out.writes |= {_k_status(oid), ("order", oid, "cancel_reason"), _k_payments(oid)}
    return c.out


def modify_pending_order_items(state: State, args: dict, step: int) -> ActionOutcome:
    c = _Check(step)
    oid = args.get("order_id", "")
    item_ids = list(args.get("item_ids", []))
    new_item_ids = list(args.get("new_item_ids", []))
    order = _check_order_access(c, state, "modify_pending_order_items", oid)
    if order is None:
        return c.out
    _check_items_in_order(c, order, item_ids)
    diff = _check_replacements(c, state, order, item_ids, new_item_ids)
    pm = _check_payment_method(c, state, args.get("payment_method_id", ""))
    _check_gift_card_covers(c, pm, diff, "the price difference")
    if c.out.violations:
        return c.out
    order.payments.append(Payment("payment" if diff > 0 else "refund", abs(diff), pm.id))
    if pm.is_gift_card:
        pm.balance = round(pm.balance - diff, 2)
        c.out.writes.add(_k_balance(pm.id))
    for old_id, new_id in zip(item_ids, new_item_ids):
        item = next(i for i in order.items if i.item_id == old_id)
        variant = state.variant(item.product_id, new_id)
        item.item_id, item.price = new_id, variant.price
    order.status = ITEMS_MODIFIED
    c.out.writes |= {_k_status(oid), _k_items(oid), _k_payments(oid)}
    return c.out


def modify_pending_order_address(state: State, args: dict, step: int) -> ActionOutcome:
    c = _Check(step)
    oid = args.get("order_id", "")
    order = _check_order_access(c, state, "modify_pending_order_address", oid)
    missing = [f for f in ADDRESS_FIELDS if f not in args]
    if missing:
        c.fail("WF", f"missing address fields {missing}")
    if order is None or c.out.violations:
        return c.out
    order.address = {f: args[f] for f in ADDRESS_FIELDS}
    c.out.writes.add(("order", oid, "address"))
    return c.out


def modify_pending_order_payment(state: State, args: dict, step: int) -> ActionOutcome:
    c = _Check(step)
    oid = args.get("order_id", "")
    order = _check_order_access(c, state, "modify_pending_order_payment", oid)
    if order is None:
        return c.out
    pm = _check_payment_method(c, state, args.get("payment_method_id", ""))
    c.read(_k_payments(oid))
    if len(order.payments) != 1 or order.payments[0].transaction_type != "payment":
        c.fail(
            "R4",
            f"order {oid} payment method was already changed; it can only be changed once",
            _k_payments(oid),
        )
    elif pm is not None and pm.id == order.original_payment_method_id:
        c.fail("R4", f"new payment method {pm.id} is the order's current one", _k_payments(oid))
    else:
        _check_gift_card_covers(c, pm, order.payments[0].amount, "the order total")
    if c.out.violations:
        return c.out
    amount = order.payments[0].amount
    old_pm = state.payment_methods.get(order.original_payment_method_id)
    order.payments.extend([Payment("payment", amount, pm.id), Payment("refund", amount, old_pm.id)])
    if pm.is_gift_card:
        pm.balance = round(pm.balance - amount, 2)
        c.out.writes.add(_k_balance(pm.id))
    if old_pm.is_gift_card:
        old_pm.balance = round(old_pm.balance + amount, 2)
        c.out.writes.add(_k_balance(old_pm.id))
    c.out.writes.add(_k_payments(oid))
    return c.out


def exchange_delivered_order_items(state: State, args: dict, step: int) -> ActionOutcome:
    c = _Check(step)
    oid = args.get("order_id", "")
    item_ids = list(args.get("item_ids", []))
    new_item_ids = list(args.get("new_item_ids", []))
    order = _check_order_access(c, state, "exchange_delivered_order_items", oid)
    if order is None:
        return c.out
    _check_items_in_order(c, order, item_ids)
    diff = _check_replacements(c, state, order, item_ids, new_item_ids)
    if diff is not None:
        diff = round(diff, 2)
    pm = _check_payment_method(c, state, args.get("payment_method_id", ""))
    _check_gift_card_covers(c, pm, diff, "the price difference")
    if c.out.violations:
        return c.out
    order.status = EXCHANGE_REQUESTED
    order.exchange_items = sorted(item_ids)
    order.exchange_new_items = sorted(new_item_ids)
    order.exchange_payment_method_id = pm.id
    c.out.writes |= {_k_status(oid), ("order", oid, "exchange")}
    return c.out


def return_delivered_order_items(state: State, args: dict, step: int) -> ActionOutcome:
    c = _Check(step)
    oid = args.get("order_id", "")
    item_ids = list(args.get("item_ids", []))
    order = _check_order_access(c, state, "return_delivered_order_items", oid)
    if order is None:
        return c.out
    pm = _check_payment_method(c, state, args.get("payment_method_id", ""))
    if pm is not None and not pm.is_gift_card:
        c.read(_k_payments(oid))
        if pm.id != order.original_payment_method_id:
            c.fail(
                "R4",
                f"refund must go to the original payment method "
                f"{order.original_payment_method_id} or a gift card, not {pm.id}",
                _k_payments(oid),
            )
    _check_items_in_order(c, order, item_ids)
    if c.out.violations:
        return c.out
    order.status = RETURN_REQUESTED
    order.return_items = sorted(item_ids)
    order.return_payment_method_id = pm.id
    c.out.writes |= {_k_status(oid), ("order", oid, "return")}
    return c.out


def modify_user_address(state: State, args: dict, step: int) -> ActionOutcome:
    c = _Check(step)
    uid = args.get("user_id", "")
    if uid != state.user_id:
        c.fail("R5", f"user {uid} is not the authenticated user {state.user_id}")
    elif ("modify_user_address", uid) not in state.confirmations:
        c.fail("R5", f"the user did not confirm modify_user_address for {uid}")
    missing = [f for f in ADDRESS_FIELDS if f not in args]
    if missing:
        c.fail("WF", f"missing address fields {missing}")
    if c.out.violations:
        return c.out
    state.user_address = {f: args[f] for f in ADDRESS_FIELDS}
    c.out.writes.add(("user", "address"))
    return c.out


ACTIONS: dict[str, Callable[[State, dict, int], ActionOutcome]] = {
    f.__name__: f
    for f in [
        cancel_pending_order,
        modify_pending_order_items,
        modify_pending_order_address,
        modify_pending_order_payment,
        exchange_delivered_order_items,
        return_delivered_order_items,
        modify_user_address,
    ]
}


def apply(state: State, call: ToolCall, step: int) -> ActionOutcome:
    """Check and (if valid) apply one call, mutating `state`."""
    action = ACTIONS.get(call.name)
    if action is None:
        return ActionOutcome([Violation("WF", step, f"unknown or non-write tool {call.name!r}")])
    return action(state, call.args, step)
