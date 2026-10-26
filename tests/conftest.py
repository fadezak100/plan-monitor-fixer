import pytest

from planfix.model.actions import ToolCall
from planfix.model.state import Order, OrderItem, Payment, PaymentMethod, State, Variant

ADDR = {
    "address1": "1 Main St",
    "address2": "",
    "city": "X",
    "state": "CA",
    "country": "USA",
    "zip": "00000",
}
NEW_ADDR = {**ADDR, "address1": "2 Side St"}


def _order(oid: str, status: str) -> Order:
    return Order(
        order_id=oid,
        user_id="u1",
        status=status,
        items=[OrderItem("i1", "P1", 100.0), OrderItem("j1", "P2", 30.0)],
        payments=[Payment("payment", 130.0, "cc1")],
        address=dict(ADDR),
    )


@pytest.fixture
def state() -> State:
    """User u1 with a pending (#P) and a delivered (#D) order, both [i1 (P1), j1 (P2)].

    P1 variants: i1 100 / i2 120 / i3 90 (unavailable). P2 variants: j1 30 / j2 35.
    Payment methods: cc1 (original), cc2, gc1 (gift card, balance 10).
    Every write on #P, #D and the user is confirmed.
    """
    tools = [
        "cancel_pending_order",
        "modify_pending_order_items",
        "modify_pending_order_address",
        "modify_pending_order_payment",
        "exchange_delivered_order_items",
        "return_delivered_order_items",
    ]
    return State(
        user_id="u1",
        user_address=dict(ADDR),
        payment_methods={
            "cc1": PaymentMethod("cc1", "credit_card"),
            "cc2": PaymentMethod("cc2", "credit_card"),
            "gc1": PaymentMethod("gc1", "gift_card", 10.0),
        },
        orders={"#P": _order("#P", "pending"), "#D": _order("#D", "delivered")},
        catalog={
            "P1": {
                "i1": Variant("i1", "P1", 100.0, True),
                "i2": Variant("i2", "P1", 120.0, True),
                "i3": Variant("i3", "P1", 90.0, False),
            },
            "P2": {"j1": Variant("j1", "P2", 30.0, True), "j2": Variant("j2", "P2", 35.0, True)},
        },
        confirmations=frozenset(
            {(t, o) for t in tools for o in ("#P", "#D")} | {("modify_user_address", "u1")}
        ),
    )


def call(name: str, **args) -> ToolCall:
    return ToolCall(name, args)
