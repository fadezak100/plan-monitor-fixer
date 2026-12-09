"""Formal model of the tau2 Airline domain (tag v2.0.0): state, rules A1-A7, write actions.

Scope: the five write tools that act on existing reservations or the user
(`update_reservation_flights`, `cancel_reservation`, `update_reservation_passengers`,
`update_reservation_baggages`, `send_certificate`). `book_reservation` is not modelled.

Effects follow tau2's AirlineTools so simulated states can be compared with the real
environment. The policy says several times that "the API does not check" a rule; the model
checks them. Differences from tau2, where the model follows policy.md:

* A7: reservations of other users and unconfirmed actions are rejected; tau2 cannot check.
* A1: a cancelled reservation cannot be changed or cancelled again; no cabin change and no
  cancellation once a segment has flown.
* A2: flights of a basic economy reservation cannot be changed (the cabin can, in a call
  that keeps the flights; tau2's own task 32 uses two calls); origin, destination and trip
  type stay the same.
* A3: the four cancellation conditions.
* A4: bags can only be added, and the number of paid bags follows the free allowance.
* A6: who may be compensated, for what, how much, and for a delayed flight only after the
  reservation was changed or cancelled.

Facts the tools never see are part of the task and of the state: the reason the customer
gave for a cancellation, and the flights the customer complained about.

An action whose preconditions fail has no effect, as in tau2, where the tool raises.
"""

from __future__ import annotations

import copy
import itertools
from dataclasses import dataclass, field

from planfix.model.actions import ActionOutcome, ToolCall, _Check
from planfix.model.rules import RULES, Rule, Violation
from planfix.model.state import StateKey

NOW = "2024-05-15T15:00:00"  # policy.md: the current time
DAY_AGO = "2024-05-14T15:00:00"
CABINS = ("basic_economy", "economy", "business")
FLOWN = ("landed", "flying")
COVERED_REASONS = ("health", "weather")
FREE_BAGS = {  # membership -> cabin -> free checked bags per passenger
    "regular": {"basic_economy": 0, "economy": 1, "business": 2},
    "silver": {"basic_economy": 1, "economy": 2, "business": 3},
    "gold": {"basic_economy": 2, "economy": 3, "business": 4},
}
BAG_FEE = 50
COMPENSATION = {"cancelled": 100, "delayed": 50}  # dollars per passenger
NEW_CERTIFICATE_IDS = ("certificate_3221322", "certificate_3221323", "certificate_3221324")

# Confirmed actions. One tool changes cabin and flights, so the two are confirmed apart.
T_FLIGHTS = "update_reservation_flights"
CABIN = "update_reservation_flights (cabin change)"
FLIGHTS = "update_reservation_flights (flight change)"
T_CANCEL = "cancel_reservation"
T_PASSENGERS = "update_reservation_passengers"
T_BAGGAGES = "update_reservation_baggages"
T_CERTIFICATE = "send_certificate"

RULES.update(
    {
        r.id: r
        for r in [
            Rule(
                "A1",
                "reservation state",
                "A cancelled reservation cannot be changed. Cabin cannot be changed and the "
                "reservation cannot be cancelled if any flight in it has already been flown.",
            ),
            Rule(
                "A2",
                "flight changes",
                "Basic economy flights cannot be modified. Other reservations can be modified "
                "without changing the origin, destination, and trip type. All reservations, "
                "including basic economy, can change cabin without changing the flights. New "
                "flights must be available with enough seats.",
            ),
            Rule(
                "A3",
                "cancellation conditions",
                "A reservation can be cancelled only if it was booked within the last 24 hours, "
                "the airline cancelled the flight, it is a business flight, or the user has "
                "travel insurance and the reason is covered (health or weather).",
            ),
            Rule(
                "A4",
                "passengers and baggage",
                "The number of passengers cannot be modified. Checked bags can be added but not "
                "removed. Bags beyond the free allowance for the membership level and cabin are "
                "paid, 50 dollars each.",
            ),
            Rule(
                "A5",
                "payment",
                "Payment methods must already be in the user profile. A change is paid or "
                "refunded with a single gift card or credit card, not a certificate. A gift "
                "card must have enough balance.",
            ),
            Rule(
                "A6",
                "compensation",
                "Compensate only a silver or gold member, an insured reservation, or a business "
                "reservation. For a flight the airline cancelled: a certificate of 100 dollars "
                "times the number of passengers. For a delayed flight: a certificate of 50 "
                "dollars times the number of passengers, only after the reservation was changed "
                "or cancelled. No other compensation.",
            ),
            Rule(
                "A7",
                "authorization and confirmation",
                "Act only on the authenticated user's reservations, and only after the user "
                "explicitly confirmed that action.",
            ),
        ]
    }
)


@dataclass
class Segment:
    flight_number: str
    date: str
    price: float
    origin: str
    destination: str


@dataclass
class Reservation:
    reservation_id: str
    origin: str
    destination: str
    flight_type: str
    cabin: str
    flights: list[Segment]
    passengers: list[dict]
    payments: list[tuple[str, float]]  # (payment id, amount); refunds are negative
    created_at: str
    total_baggages: int
    nonfree_baggages: int
    insurance: str
    status: str | None = None
    flights_changed: bool = False  # by an earlier step of the plan (A6)


@dataclass
class PaymentMethod:
    id: str
    source: str  # credit_card | gift_card | certificate
    amount: float | None = None  # gift cards and certificates


@dataclass
class Complaint:
    reservation_id: str
    kind: str  # cancelled | delayed
    valid: bool  # the reservation had such a flight at the start
    compensated: bool = False


def k_res(rid: str, part: str) -> StateKey:
    return ("reservation", rid, part)


def k_balance(pmid: str) -> StateKey:
    return ("payment_method", pmid, "balance")


K_CERTIFICATES: StateKey = ("user", "certificates")


@dataclass
class AirlineState:
    user_id: str
    membership: str
    payment_methods: dict[str, PaymentMethod]
    reservations: dict[str, Reservation]
    flight_table: dict = field(repr=False)  # flight number -> tau2 Flight; never modified
    confirmations: frozenset[tuple[str, str]] = frozenset()
    cancel_reasons: dict[str, str] = field(default_factory=dict)
    complaints: list[Complaint] = field(default_factory=list)

    def copy(self) -> AirlineState:
        table, self.flight_table = self.flight_table, None
        try:
            new = copy.deepcopy(self)
        finally:
            self.flight_table = table
        new.flight_table = table
        return new

    # --- flight lookups (static)
    def instance(self, flight_number: str, date: str):
        flight = self.flight_table.get(flight_number)
        return None if flight is None else flight.dates.get(date)

    def status(self, flight_number: str, date: str) -> str | None:
        inst = self.instance(flight_number, date)
        return None if inst is None else inst.status

    def flown(self, res: Reservation) -> bool:
        return any(self.status(s.flight_number, s.date) in FLOWN for s in res.flights)

    def eligible(self, res: Reservation) -> bool:
        """A6: who may be compensated."""
        return (
            self.membership in ("silver", "gold")
            or res.insurance == "yes"
            or res.cabin == "business"
        )

    def cancellable(self, res: Reservation) -> bool:
        """A3: one of the four conditions holds."""
        return (
            res.created_at >= DAY_AGO
            or any(self.status(s.flight_number, s.date) == "cancelled" for s in res.flights)
            or res.cabin == "business"
            or (
                res.insurance == "yes"
                and self.cancel_reasons.get(res.reservation_id) in COVERED_REASONS
            )
        )

    def snapshot(self) -> dict[StateKey, object]:
        snap: dict[StateKey, object] = {}
        for pm in self.payment_methods.values():
            if pm.source == "gift_card":
                snap[k_balance(pm.id)] = pm.amount
        snap[K_CERTIFICATES] = sorted(
            (pm.id, pm.amount) for pm in self.payment_methods.values() if pm.source == "certificate"
        )
        for r in self.reservations.values():
            rid = r.reservation_id
            snap[k_res(rid, "status")] = r.status
            snap[k_res(rid, "cabin")] = r.cabin
            # Prices apart from flights: a cabin change re-prices the same flights, and
            # feedback must not show that as a change of flights.
            snap[k_res(rid, "flights")] = [(s.flight_number, s.date) for s in r.flights]
            snap[k_res(rid, "prices")] = [s.price for s in r.flights]
            snap[k_res(rid, "passengers")] = [
                (p["first_name"], p["last_name"], p["dob"]) for p in r.passengers
            ]
            snap[k_res(rid, "baggages")] = (r.total_baggages, r.nonfree_baggages)
            snap[k_res(rid, "payments")] = list(r.payments)
        return snap

    def apply_call(self, call: ToolCall, step: int) -> ActionOutcome:
        action = ACTIONS.get(call.name)
        if action is None:
            return ActionOutcome(
                [Violation("WF", step, f"unknown or non-write tool {call.name!r}")]
            )
        return action(self, call.args, step)


# ----------------------------------------------------------------------------- checks


def _reservation(c: _Check, state: AirlineState, rid: str) -> Reservation | None:
    res = state.reservations.get(rid)
    if res is None:
        c.fail("A7", f"{rid} is not a reservation of the authenticated user {state.user_id}")
    return res


def _confirmed(c: _Check, state: AirlineState, what: str, target: str) -> None:
    if (what, target) not in state.confirmations:
        c.fail("A7", f"the user did not confirm {what} on {target}")


def _not_cancelled(c: _Check, res: Reservation, tool: str) -> None:
    key = k_res(res.reservation_id, "status")
    c.read(key)
    if res.status == "cancelled":
        c.fail(
            "A1", f"reservation {res.reservation_id} is cancelled, so {tool} is not allowed", key
        )


def _payment(c: _Check, state: AirlineState, pmid: str, amount: float | None) -> PaymentMethod:
    """A5, as tau2's `_payment_for_update` does it."""
    pm = state.payment_methods.get(pmid)
    if pm is None:
        c.fail("A5", f"payment method {pmid} is not in the profile of user {state.user_id}")
    elif pm.source == "certificate":
        c.fail("A5", f"certificate {pmid} cannot be used to update a reservation")
    elif pm.source == "gift_card" and amount is not None:
        c.read(k_balance(pmid))
        if pm.amount < amount:
            c.fail(
                "A5",
                f"gift card {pmid} balance {pm.amount:.2f} cannot cover the charge {amount:.2f}",
                k_balance(pmid),
            )
    return pm


def _route_ok(res: Reservation, segments: list[Segment]) -> bool:
    if not segments or segments[0].origin != res.origin:
        return False
    if any(a.destination != b.origin for a, b in itertools.pairwise(segments)):
        return False
    if res.flight_type == "one_way":
        return segments[-1].destination == res.destination
    return segments[-1].destination == res.origin and any(
        s.destination == res.destination for s in segments[:-1]
    )


# ---------------------------------------------------------------------------- actions


def update_reservation_flights(state: AirlineState, args: dict, step: int) -> ActionOutcome:
    c = _Check(step)
    rid = args.get("reservation_id", "")
    cabin = args.get("cabin")
    wanted = [(f.get("flight_number"), f.get("date")) for f in args.get("flights", [])]
    res = _reservation(c, state, rid)
    if res is None:
        return c.out
    if cabin not in CABINS:
        c.fail("WF", f"cabin must be one of {CABINS}, got {cabin!r}")
        return c.out
    if not wanted:
        c.fail("WF", "flights must list every flight of the reservation")
        return c.out
    current = [(s.flight_number, s.date) for s in res.flights]
    cabin_changed, flights_changed = cabin != res.cabin, wanted != current
    c.read(k_res(rid, "cabin"), k_res(rid, "flights"))
    if cabin_changed:
        _confirmed(c, state, CABIN, rid)
    if flights_changed:
        _confirmed(c, state, FLIGHTS, rid)
    if not cabin_changed and not flights_changed:
        if not {(CABIN, rid), (FLIGHTS, rid)} & state.confirmations:
            c.fail("A7", f"the user did not confirm {T_FLIGHTS} on {rid}")
    _not_cancelled(c, res, T_FLIGHTS)
    if cabin_changed and state.flown(res):
        c.fail(
            "A1",
            f"a flight of reservation {rid} has already been flown, so its cabin cannot be changed",
            k_res(rid, "flights"),
        )
    if flights_changed and res.cabin == "basic_economy":
        c.fail(
            "A2",
            f"reservation {rid} is basic economy, so its flights cannot be changed",
            k_res(rid, "cabin"),
        )
    # Prices as tau2 computes them: a flight kept in the same cabin keeps its price; any
    # other flight is priced now and must be available.
    pax = len(res.passengers)
    segments: list[Segment] = []
    priced = True
    for number, date in wanted:
        flight = state.flight_table.get(number)
        if flight is None:
            c.fail("WF", f"flight {number} does not exist")
            priced = False
            continue
        kept = next((s for s in res.flights if (s.flight_number, s.date) == (number, date)), None)
        if kept is not None and not cabin_changed:
            segments.append(kept)
            continue
        inst = flight.dates.get(date)
        if inst is None:
            c.fail("WF", f"flight {number} does not operate on {date}")
            priced = False
        elif inst.status != "available":
            c.fail("A2", f"flight {number} on {date} is not available (status '{inst.status}')")
            priced = False
        elif inst.available_seats[cabin] < pax:
            c.fail(
                "A2", f"flight {number} on {date} has too few {cabin} seats for {pax} passengers"
            )
            priced = False
        else:
            segments.append(
                Segment(number, date, inst.prices[cabin], flight.origin, flight.destination)
            )
    if priced and flights_changed and not _route_ok(res, segments):
        c.fail(
            "A2",
            f"the new flights change the origin, destination or trip type of reservation {rid} "
            f"({res.origin} to {res.destination}, {res.flight_type})",
        )
    total = None
    if priced:
        total = sum(s.price for s in segments) * pax - sum(s.price for s in res.flights) * pax
    pm = _payment(c, state, args.get("payment_id", ""), total)
    if c.out.violations:
        return c.out
    if pm.source == "gift_card":
        pm.amount -= total
        c.out.writes.add(k_balance(pm.id))
    if total != 0:
        res.payments.append((pm.id, total))
        c.out.writes.add(k_res(rid, "payments"))
    res.flights = [copy.copy(s) for s in segments]
    res.cabin = cabin
    res.flights_changed = res.flights_changed or flights_changed
    c.out.writes |= {k_res(rid, "flights"), k_res(rid, "prices"), k_res(rid, "cabin")}
    return c.out


def cancel_reservation(state: AirlineState, args: dict, step: int) -> ActionOutcome:
    c = _Check(step)
    rid = args.get("reservation_id", "")
    res = _reservation(c, state, rid)
    if res is None:
        return c.out
    _confirmed(c, state, T_CANCEL, rid)
    _not_cancelled(c, res, T_CANCEL)
    c.read(k_res(rid, "cabin"), k_res(rid, "flights"))
    if state.flown(res):
        c.fail(
            "A1",
            f"a flight of reservation {rid} has already been flown, so it cannot be cancelled",
            k_res(rid, "flights"),
        )
    elif not state.cancellable(res):
        reason = state.cancel_reasons.get(rid, "not given")
        c.fail(
            "A3",
            f"reservation {rid} cannot be cancelled: it was not booked within the last 24 hours, "
            f"the airline did not cancel a flight, it is {res.cabin.replace('_', ' ')}, and "
            f"insurance is '{res.insurance}' with reason '{reason}'",
            k_res(rid, "cabin"),
        )
    if c.out.violations:
        return c.out
    res.payments.extend([(pid, -amount) for pid, amount in res.payments])
    res.status = "cancelled"
    c.out.writes |= {k_res(rid, "status"), k_res(rid, "payments")}
    return c.out


def update_reservation_passengers(state: AirlineState, args: dict, step: int) -> ActionOutcome:
    c = _Check(step)
    rid = args.get("reservation_id", "")
    passengers = list(args.get("passengers", []))
    res = _reservation(c, state, rid)
    if res is None:
        return c.out
    _confirmed(c, state, T_PASSENGERS, rid)
    _not_cancelled(c, res, T_PASSENGERS)
    if any(not {"first_name", "last_name", "dob"} <= set(p) for p in passengers):
        c.fail("WF", "each passenger needs first_name, last_name and dob")
    c.read(k_res(rid, "passengers"))
    if len(passengers) != len(res.passengers):
        c.fail(
            "A4",
            f"reservation {rid} has {len(res.passengers)} passengers; the number cannot be "
            f"changed to {len(passengers)}",
            k_res(rid, "passengers"),
        )
    if c.out.violations:
        return c.out
    res.passengers = [{k: p[k] for k in ("first_name", "last_name", "dob")} for p in passengers]
    c.out.writes.add(k_res(rid, "passengers"))
    return c.out


def paid_bags(state: AirlineState, res: Reservation, total: int) -> int:
    """A4: paid bags after raising the total to `total`, given the free allowance now."""
    allowance = FREE_BAGS[state.membership][res.cabin] * len(res.passengers)
    added = total - res.total_baggages
    free_left = max(0, allowance - res.total_baggages)
    return res.nonfree_baggages + max(0, added - free_left)


def update_reservation_baggages(state: AirlineState, args: dict, step: int) -> ActionOutcome:
    c = _Check(step)
    rid = args.get("reservation_id", "")
    total, nonfree = args.get("total_baggages"), args.get("nonfree_baggages")
    res = _reservation(c, state, rid)
    if res is None:
        return c.out
    if not isinstance(total, int) or not isinstance(nonfree, int):
        c.fail("WF", "total_baggages and nonfree_baggages must be integers")
        return c.out
    _confirmed(c, state, T_BAGGAGES, rid)
    _not_cancelled(c, res, T_BAGGAGES)
    c.read(k_res(rid, "baggages"), k_res(rid, "cabin"))
    if total < res.total_baggages or nonfree < res.nonfree_baggages:
        c.fail(
            "A4",
            f"reservation {rid} has {res.total_baggages} bags ({res.nonfree_baggages} paid); "
            f"bags can be added but not removed",
            k_res(rid, "baggages"),
        )
    elif nonfree != paid_bags(state, res, total):
        c.fail(
            "A4",
            f"with {total} bags on reservation {rid}, {paid_bags(state, res, total)} are paid "
            f"under the free allowance, not {nonfree}",
            k_res(rid, "baggages"),
            k_res(rid, "cabin"),
        )
    price = BAG_FEE * max(0, nonfree - res.nonfree_baggages)
    pm = _payment(c, state, args.get("payment_id", ""), price)
    if c.out.violations:
        return c.out
    if pm.source == "gift_card":
        pm.amount -= price
        c.out.writes.add(k_balance(pm.id))
    if price != 0:
        res.payments.append((pm.id, price))
        c.out.writes.add(k_res(rid, "payments"))
    res.total_baggages, res.nonfree_baggages = total, nonfree
    c.out.writes.add(k_res(rid, "baggages"))
    return c.out


def _complaint_problem(state: AirlineState, cp: Complaint, amount) -> tuple[str, tuple] | None:
    """Why `amount` cannot be paid for this complaint, with the state keys involved."""
    res = state.reservations[cp.reservation_id]
    rid = res.reservation_id
    if not cp.valid:
        return f"reservation {rid} has no {cp.kind} flight", ()
    if not state.eligible(res):
        return (
            (
                f"the user is a {state.membership} member and reservation {rid} is "
                f"{res.cabin.replace('_', ' ')} without insurance, so no compensation is due"
            ),
            (k_res(rid, "cabin"),),
        )
    if cp.kind == "delayed" and not (res.flights_changed or res.status == "cancelled"):
        return (
            (
                f"compensation for the delayed flight of reservation {rid} can be sent only after "
                f"the reservation was changed or cancelled"
            ),
            (k_res(rid, "flights"), k_res(rid, "status")),
        )
    due = COMPENSATION[cp.kind] * len(res.passengers)
    if amount != due:
        return (
            (
                f"the compensation for the {cp.kind} flight of reservation {rid} is {due} "
                f"({COMPENSATION[cp.kind]} per passenger), not {amount}"
            ),
            (),
        )
    return None


def send_certificate(state: AirlineState, args: dict, step: int) -> ActionOutcome:
    c = _Check(step)
    uid, amount = args.get("user_id", ""), args.get("amount")
    if uid != state.user_id:
        c.fail("A7", f"user {uid} is not the authenticated user {state.user_id}")
        return c.out
    _confirmed(c, state, T_CERTIFICATE, uid)
    open_complaints = [cp for cp in state.complaints if not cp.compensated]
    problems = [(cp, _complaint_problem(state, cp, amount)) for cp in open_complaints]
    for cp in open_complaints:
        rid = cp.reservation_id
        c.read(k_res(rid, "cabin"), k_res(rid, "flights"), k_res(rid, "status"))
    match = next((cp for cp, problem in problems if problem is None), None)
    if not open_complaints:
        c.fail("A6", "the user has no complaint that is not already compensated")
    elif match is None:
        message, keys = problems[0][1]
        c.fail("A6", message, *keys)
    new_id = next((i for i in NEW_CERTIFICATE_IDS if i not in state.payment_methods), None)
    if new_id is None:
        c.fail("WF", "too many certificates")
    if c.out.violations:
        return c.out
    match.compensated = True
    state.payment_methods[new_id] = PaymentMethod(new_id, "certificate", amount)
    c.out.writes.add(K_CERTIFICATES)
    return c.out


ACTIONS = {
    f.__name__: f
    for f in [
        update_reservation_flights,
        cancel_reservation,
        update_reservation_passengers,
        update_reservation_baggages,
        send_certificate,
    ]
}


def from_db(
    db,
    user_id: str,
    confirmations=(),
    cancel_reasons: dict[str, str] | None = None,
    complaints=(),
) -> AirlineState:
    """Model state for one user from a tau2 FlightDB (see planfix/airline/oracle.py)."""
    user = db.users[user_id]
    reservations = {}
    for rid in user.reservations:
        r = db.reservations[rid]
        reservations[rid] = Reservation(
            reservation_id=rid,
            origin=r.origin,
            destination=r.destination,
            flight_type=r.flight_type,
            cabin=r.cabin,
            flights=[
                Segment(f.flight_number, f.date, f.price, f.origin, f.destination)
                for f in r.flights
            ],
            passengers=[p.model_dump() for p in r.passengers],
            payments=[(p.payment_id, p.amount) for p in r.payment_history],
            created_at=r.created_at,
            total_baggages=r.total_baggages,
            nonfree_baggages=r.nonfree_baggages,
            insurance=r.insurance,
            status=r.status,
        )
    state = AirlineState(
        user_id=user_id,
        membership=user.membership,
        payment_methods={
            pid: PaymentMethod(pid, pm.source, getattr(pm, "amount", None))
            for pid, pm in user.payment_methods.items()
        },
        reservations=reservations,
        flight_table=db.flights,
        confirmations=frozenset(tuple(x) for x in confirmations),
        cancel_reasons=dict(cancel_reasons or {}),
    )
    for rid, kind in complaints:
        res = reservations.get(rid)
        valid = res is not None and any(
            state.status(s.flight_number, s.date) == kind for s in res.flights
        )
        state.complaints.append(Complaint(rid, kind, valid))
    return state


# ------------------------------------------------------------------ completeness check

Pair = tuple[str, str]


def applicable(confirmed, state: AirlineState) -> list[Pair]:
    """Confirmed (action, target) pairs that the plan can carry out at all.

    A customer can confirm something the policy never allows. A cancellation is left out
    if a flight has flown, or if no condition of A3 holds and no confirmed cabin change
    could make it a business reservation. Compensation is left out if no complaint is
    valid for an eligible reservation.
    """
    confirmed = [tuple(p) for p in confirmed]
    out = []
    for what, target in confirmed:
        if what == T_CANCEL:
            res = state.reservations.get(target)
            if res is not None and (
                state.flown(res)
                or (not state.cancellable(res) and (CABIN, target) not in confirmed)
            ):
                continue
        if what == T_CERTIFICATE and not any(
            cp.valid and state.eligible(state.reservations[cp.reservation_id])
            for cp in state.complaints
        ):
            continue
        out.append((what, target))
    return out


def carried_out(trace) -> set[Pair]:
    """What the steps of a simulated plan did, as confirmed-action pairs."""
    done: set[Pair] = set()
    for s in trace.steps:
        if s.violations:
            continue
        name, args = s.call.name, s.call.args
        rid = args.get("reservation_id", "")
        if name == T_FLIGHTS:
            if k_res(rid, "cabin") in s.changes:
                done.add((CABIN, rid))
            if k_res(rid, "flights") in s.changes:
                done.add((FLIGHTS, rid))
        elif name == T_CERTIFICATE:
            done.add((T_CERTIFICATE, args.get("user_id", "")))
        elif s.changes:
            done.add((name, rid))
    return done


def missing(confirmed, trace) -> list[Pair]:
    """Applicable confirmed pairs that no step of the plan carried out, in confirmed order."""
    done = carried_out(trace)
    out: list[Pair] = []
    for pair in confirmed:
        pair = tuple(pair)
        if pair not in done and pair not in out:
            out.append(pair)
    return out
