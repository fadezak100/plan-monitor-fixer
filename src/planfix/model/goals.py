"""Terminal goal predicates.

A goal is a conjunction of atoms over the final state, plus a frame condition: orders
not named by any atom, and the user's default address unless named, must be unchanged.
Goals are written from the disclosed user request (see tasks/README.md); they are used
for scoring and must never be shown to the model verbatim.
"""

from __future__ import annotations

from collections import Counter
from typing import Annotated, Literal

from pydantic import BaseModel, Field

from planfix.model.state import State


class _Atom(BaseModel):
    model_config = {"extra": "forbid"}


class OrderStatus(_Atom):
    kind: Literal["order_status"] = "order_status"
    order_id: str
    status: str


class CancelOrder(_Atom):
    kind: Literal["cancel"] = "cancel"
    order_id: str
    reason: str | None = None  # None: any valid reason


class OrderItems(_Atom):
    """Final multiset of item ids in a (modified) pending order."""

    kind: Literal["order_items"] = "order_items"
    order_id: str
    item_ids: list[str]
    payment_method_id: str | None = None  # method of the last price-difference transaction


class OrderAddress(_Atom):
    kind: Literal["order_address"] = "order_address"
    order_id: str
    address: dict[str, str]


class OrderPaymentMethod(_Atom):
    kind: Literal["order_payment_method"] = "order_payment_method"
    order_id: str
    payment_method_id: str


class UserAddress(_Atom):
    kind: Literal["user_address"] = "user_address"
    address: dict[str, str]


class Exchange(_Atom):
    kind: Literal["exchange"] = "exchange"
    order_id: str
    item_ids: list[str]
    new_item_ids: list[str]
    payment_method_id: str | None = None


class Return(_Atom):
    kind: Literal["return"] = "return"
    order_id: str
    item_ids: list[str]
    payment_method_id: str | None = None


Atom = Annotated[
    OrderStatus
    | CancelOrder
    | OrderItems
    | OrderAddress
    | OrderPaymentMethod
    | UserAddress
    | Exchange
    | Return,
    Field(discriminator="kind"),
]


class Goal(BaseModel):
    atoms: list[Atom]

    def touched_orders(self) -> set[str]:
        return {a.order_id for a in self.atoms if hasattr(a, "order_id")}

    def evaluate(self, initial: State, final: State) -> list[str]:
        """Return descriptions of unmet atoms and frame violations; empty means satisfied."""
        unmet = [
            f"{a.kind} {a.model_dump(exclude={'kind'})}" for a in self.atoms if not _holds(a, final)
        ]
        before, after = initial.snapshot(), final.snapshot()
        touched = self.touched_orders()
        for key, value in after.items():
            if before.get(key) == value:
                continue
            if key[0] == "order" and key[1] not in touched:
                unmet.append(f"frame: order {key[1]} changed ({key[2]}) but was not requested")
            if key == ("user", "address") and not any(a.kind == "user_address" for a in self.atoms):
                unmet.append("frame: user default address changed but was not requested")
        return unmet


def _last_payment_method(order) -> str | None:
    payments = [p for p in order.payments if p.transaction_type == "payment"]
    return payments[-1].payment_method_id if payments else None


def _holds(a, s: State) -> bool:
    if a.kind == "user_address":
        return s.user_address == a.address
    o = s.orders.get(a.order_id)
    if o is None:
        return False
    match a.kind:
        case "order_status":
            return o.status == a.status
        case "cancel":
            return o.status == "cancelled" and (a.reason is None or o.cancel_reason == a.reason)
        case "order_items":
            if Counter(i.item_id for i in o.items) != Counter(a.item_ids):
                return False
            return (
                a.payment_method_id is None
                or o.payments[-1].payment_method_id == a.payment_method_id
            )
        case "order_address":
            return o.address == a.address
        case "order_payment_method":
            return _last_payment_method(o) == a.payment_method_id
        case "exchange":
            return (
                o.status == "exchange requested"
                and o.exchange_items == sorted(a.item_ids)
                and o.exchange_new_items == sorted(a.new_item_ids)
                and (
                    a.payment_method_id is None
                    or o.exchange_payment_method_id == a.payment_method_id
                )
            )
        case "return":
            return (
                o.status == "return requested"
                and o.return_items == sorted(a.item_ids)
                and (
                    a.payment_method_id is None or o.return_payment_method_id == a.payment_method_id
                )
            )
    raise ValueError(f"unknown atom kind {a.kind}")
