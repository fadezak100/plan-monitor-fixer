"""Terminal goal predicates for Airline tasks.

A goal is a conjunction of atoms over the final state plus a frame condition: every part
of a reservation that no atom covers must be unchanged, and the certificates issued must
be exactly the ones the goal names. Goals are used for scoring and never shown to the model.
"""

from __future__ import annotations

from collections import Counter
from typing import Annotated, Literal

from pydantic import BaseModel, Field

from planfix.airline.model import K_CERTIFICATES, AirlineState


class _Atom(BaseModel):
    model_config = {"extra": "forbid"}


class Cancelled(_Atom):
    kind: Literal["cancelled"] = "cancelled"
    reservation_id: str


class Flights(_Atom):
    """Final cabin and flights of a reservation that is not cancelled."""

    kind: Literal["flights"] = "flights"
    reservation_id: str
    cabin: str
    flights: list[tuple[str, str]]  # (flight number, date)


class Passengers(_Atom):
    kind: Literal["passengers"] = "passengers"
    reservation_id: str
    passengers: list[dict[str, str]]


class Baggages(_Atom):
    kind: Literal["baggages"] = "baggages"
    reservation_id: str
    total: int
    nonfree: int


class Certificate(_Atom):
    kind: Literal["certificate"] = "certificate"
    amount: int


Atom = Annotated[
    Cancelled | Flights | Passengers | Baggages | Certificate, Field(discriminator="kind")
]

# Parts of a reservation an atom is allowed to change.
COVERS = {
    "cancelled": {"status", "payments"},
    "flights": {"cabin", "flights", "prices", "payments"},
    "passengers": {"passengers"},
    "baggages": {"baggages", "payments"},
}


def _holds(a, s: AirlineState) -> bool:
    if a.kind == "certificate":
        return True  # certificates are compared as a multiset below
    r = s.reservations.get(a.reservation_id)
    if r is None:
        return False
    match a.kind:
        case "cancelled":
            return r.status == "cancelled"
        case "flights":
            return (
                r.status != "cancelled"
                and r.cabin == a.cabin
                and [(f.flight_number, f.date) for f in r.flights] == [tuple(x) for x in a.flights]
            )
        case "passengers":
            key = ("first_name", "last_name", "dob")
            return [tuple(p[k] for k in key) for p in r.passengers] == [
                tuple(p[k] for k in key) for p in a.passengers
            ]
        case "baggages":
            return (r.total_baggages, r.nonfree_baggages) == (a.total, a.nonfree)
    raise ValueError(f"unknown atom kind {a.kind}")


class AirlineGoal(BaseModel):
    atoms: list[Atom]

    def evaluate(self, initial: AirlineState, final: AirlineState) -> list[str]:
        """Descriptions of unmet atoms and frame violations; empty means satisfied."""
        unmet = [
            f"{a.kind} {a.model_dump(exclude={'kind'})}" for a in self.atoms if not _holds(a, final)
        ]
        allowed: dict[str, set[str]] = {}
        for a in self.atoms:
            if a.kind != "certificate":
                allowed.setdefault(a.reservation_id, set()).update(COVERS[a.kind])
        before, after = initial.snapshot(), final.snapshot()
        for key, value in after.items():
            if before.get(key) == value or key[0] != "reservation":
                continue
            if key[2] not in allowed.get(key[1], ()):
                unmet.append(f"frame: reservation {key[1]} {key[2]} changed but was not requested")
        old = Counter(dict(before[K_CERTIFICATES]))
        issued = Counter(amount for cid, amount in after[K_CERTIFICATES] if cid not in old)
        wanted = Counter(a.amount for a in self.atoms if a.kind == "certificate")
        if issued != wanted:
            unmet.append(
                f"certificates issued {sorted(issued.elements())}, "
                f"expected {sorted(wanted.elements())}"
            )
        return unmet
