"""Structured-output schema for Airline plans: an ordered list of write tool calls."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, Field

from planfix.agent.plan_schema import _Call
from planfix.model.actions import ToolCall


class FlightRef(BaseModel):
    model_config = {"extra": "forbid"}
    flight_number: str
    date: str


class PassengerInfo(BaseModel):
    model_config = {"extra": "forbid"}
    first_name: str
    last_name: str
    dob: str


class UpdateReservationFlights(_Call):
    tool: Literal["update_reservation_flights"]
    reservation_id: str
    # An enum, as in tau2's tool schema. With a free string the pilot model wrote
    # "basic economy" in 6 of 96 plans, a malformed call and not a policy error.
    cabin: Literal["basic_economy", "economy", "business"]
    flights: list[FlightRef]
    payment_id: str


class CancelReservation(_Call):
    tool: Literal["cancel_reservation"]
    reservation_id: str


class UpdateReservationPassengers(_Call):
    tool: Literal["update_reservation_passengers"]
    reservation_id: str
    passengers: list[PassengerInfo]


class UpdateReservationBaggages(_Call):
    tool: Literal["update_reservation_baggages"]
    reservation_id: str
    total_baggages: int
    nonfree_baggages: int
    payment_id: str


class SendCertificate(_Call):
    tool: Literal["send_certificate"]
    user_id: str
    amount: int


PlanStep = Annotated[
    UpdateReservationFlights
    | CancelReservation
    | UpdateReservationPassengers
    | UpdateReservationBaggages
    | SendCertificate,
    Field(discriminator="tool"),
]


class AirlinePlan(BaseModel):
    model_config = {"extra": "forbid"}

    steps: list[PlanStep]

    def tool_calls(self) -> list[ToolCall]:
        return [s.to_tool_call() for s in self.steps]
