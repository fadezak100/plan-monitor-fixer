"""State of the finite-state retail model.

The state mirrors the parts of the tau2 RetailDB that the write tools read or change,
restricted to one authenticated user. A state key is a tuple naming one component
(e.g. ("order", "#W1", "status")); actions declare which keys they read and write so
later stages can slice traces by dependency.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass, field

StateKey = tuple[str, ...]

PENDING = "pending"
ITEMS_MODIFIED = "pending (item modified)"
DELIVERED = "delivered"
CANCELLED = "cancelled"
EXCHANGE_REQUESTED = "exchange requested"
RETURN_REQUESTED = "return requested"

CANCEL_REASONS = ("no longer needed", "ordered by mistake")


@dataclass
class Variant:
    item_id: str
    product_id: str
    price: float
    available: bool
    options: dict[str, str] = field(default_factory=dict)


@dataclass
class PaymentMethod:
    id: str
    source: str  # "credit_card" | "paypal" | "gift_card"
    balance: float | None = None  # gift cards only

    @property
    def is_gift_card(self) -> bool:
        return self.source == "gift_card"


@dataclass
class OrderItem:
    item_id: str
    product_id: str
    price: float


@dataclass
class Payment:
    transaction_type: str  # "payment" | "refund"
    amount: float
    payment_method_id: str


@dataclass
class Order:
    order_id: str
    user_id: str
    status: str
    items: list[OrderItem]
    payments: list[Payment]
    address: dict[str, str]
    cancel_reason: str | None = None
    exchange_items: list[str] | None = None
    exchange_new_items: list[str] | None = None
    exchange_payment_method_id: str | None = None
    return_items: list[str] | None = None
    return_payment_method_id: str | None = None

    @property
    def original_payment_method_id(self) -> str:
        return self.payments[0].payment_method_id


@dataclass
class State:
    """Mutable model state. Use `copy()` before simulating a plan."""

    user_id: str
    user_address: dict[str, str]
    payment_methods: dict[str, PaymentMethod]
    orders: dict[str, Order]
    catalog: dict[str, dict[str, Variant]]  # product_id -> item_id -> variant (static)
    # (tool_name, target_id) pairs the user explicitly confirmed (R5)
    confirmations: frozenset[tuple[str, str]] = frozenset()

    def copy(self) -> State:
        return copy.deepcopy(self)

    def variant(self, product_id: str, item_id: str) -> Variant | None:
        return self.catalog.get(product_id, {}).get(item_id)

    def snapshot(self) -> dict[StateKey, object]:
        """Flatten the mutable part of the state into key -> value, for diffs and goals."""
        snap: dict[StateKey, object] = {("user", "address"): dict(self.user_address)}
        for pm in self.payment_methods.values():
            if pm.is_gift_card:
                snap[("payment_method", pm.id, "balance")] = pm.balance
        for o in self.orders.values():
            snap[("order", o.order_id, "status")] = o.status
            snap[("order", o.order_id, "items")] = sorted(i.item_id for i in o.items)
            snap[("order", o.order_id, "payments")] = [
                (p.transaction_type, round(p.amount, 2), p.payment_method_id) for p in o.payments
            ]
            snap[("order", o.order_id, "address")] = dict(o.address)
            snap[("order", o.order_id, "cancel_reason")] = o.cancel_reason
            snap[("order", o.order_id, "exchange")] = (
                o.exchange_items,
                o.exchange_new_items,
                o.exchange_payment_method_id,
            )
            snap[("order", o.order_id, "return")] = (o.return_items, o.return_payment_method_id)
        return snap


def diff(before: dict[StateKey, object], after: dict[StateKey, object]) -> dict[StateKey, tuple]:
    """Keys whose value changed, mapped to (old, new)."""
    return {k: (before.get(k), v) for k, v in after.items() if before.get(k) != v}


def from_tau2_db(db, user_id: str, confirmations=()) -> State:
    """Build the model state for one user from a tau2 RetailDB.

    Includes all of the user's orders and the full variant list of every product that
    appears in them (the options a modify/exchange could switch to).
    """
    user = db.users[user_id]
    orders: dict[str, Order] = {}
    product_ids: set[str] = set()
    for oid in user.orders:
        o = db.orders[oid]
        product_ids.update(i.product_id for i in o.items)
        orders[oid] = Order(
            order_id=o.order_id,
            user_id=o.user_id,
            status=o.status,
            items=[OrderItem(i.item_id, i.product_id, i.price) for i in o.items],
            payments=[
                Payment(p.transaction_type, p.amount, p.payment_method_id)
                for p in o.payment_history
            ],
            address=o.address.model_dump(),
            cancel_reason=o.cancel_reason,
            exchange_items=o.exchange_items,
            exchange_new_items=o.exchange_new_items,
            exchange_payment_method_id=o.exchange_payment_method_id,
            return_items=o.return_items,
            return_payment_method_id=o.return_payment_method_id,
        )
    catalog = {
        pid: {
            vid: Variant(v.item_id, pid, v.price, v.available, dict(v.options))
            for vid, v in db.products[pid].variants.items()
        }
        for pid in sorted(product_ids)
    }
    payment_methods = {
        pid: PaymentMethod(pid, pm.source, getattr(pm, "balance", None))
        for pid, pm in user.payment_methods.items()
    }
    return State(
        user_id=user_id,
        user_address=user.address.model_dump(),
        payment_methods=payment_methods,
        orders=orders,
        catalog=catalog,
        confirmations=frozenset(tuple(c) for c in confirmations),
    )
