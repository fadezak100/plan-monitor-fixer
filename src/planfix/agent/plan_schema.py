"""Structured-output schema for plans: an ordered list of write tool calls.

One model per write tool, discriminated by `tool`, so the API guarantees every step has
the right argument names. Values (ids, reasons) are left as strings: choosing them
correctly is part of what the study measures.
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, Field

from planfix.model.actions import ToolCall


def _tool_first_as_enum(schema: dict) -> None:
    """Emit `tool` as a one-value enum, listed first.

    The SDK's schema transform drops `const` (pydantic's form for a one-value Literal), so
    every step variant looked identical to the API grammar and the model could label a
    step with one tool and fill in another tool's arguments. `enum` survives the transform.
    """
    props = schema["properties"]
    tool = {"type": "string", "enum": [props.pop("tool")["const"]]}
    schema["properties"] = {"tool": tool, **props}
    schema["required"] = ["tool", *(r for r in schema["required"] if r != "tool")]


class _Call(BaseModel):
    model_config = {"extra": "forbid", "json_schema_extra": _tool_first_as_enum}

    def to_tool_call(self) -> ToolCall:
        return ToolCall(self.tool, self.model_dump(exclude={"tool"}))


class _Address(BaseModel):
    address1: str
    address2: str
    city: str
    state: str
    country: str
    zip: str


class CancelPendingOrder(_Call):
    tool: Literal["cancel_pending_order"]
    order_id: str
    reason: str


class ModifyPendingOrderItems(_Call):
    tool: Literal["modify_pending_order_items"]
    order_id: str
    item_ids: list[str]
    new_item_ids: list[str]
    payment_method_id: str


class ModifyPendingOrderAddress(_Call, _Address):
    tool: Literal["modify_pending_order_address"]
    order_id: str


class ModifyPendingOrderPayment(_Call):
    tool: Literal["modify_pending_order_payment"]
    order_id: str
    payment_method_id: str


class ExchangeDeliveredOrderItems(_Call):
    tool: Literal["exchange_delivered_order_items"]
    order_id: str
    item_ids: list[str]
    new_item_ids: list[str]
    payment_method_id: str


class ReturnDeliveredOrderItems(_Call):
    tool: Literal["return_delivered_order_items"]
    order_id: str
    item_ids: list[str]
    payment_method_id: str


class ModifyUserAddress(_Call, _Address):
    tool: Literal["modify_user_address"]
    user_id: str


PlanStep = Annotated[
    CancelPendingOrder
    | ModifyPendingOrderItems
    | ModifyPendingOrderAddress
    | ModifyPendingOrderPayment
    | ExchangeDeliveredOrderItems
    | ReturnDeliveredOrderItems
    | ModifyUserAddress,
    Field(discriminator="tool"),
]


class Plan(BaseModel):
    model_config = {"extra": "forbid"}

    steps: list[PlanStep]

    def tool_calls(self) -> list[ToolCall]:
        return [s.to_tool_call() for s in self.steps]
