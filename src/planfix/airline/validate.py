"""Checker validation for Airline: compare the model with the tau2 environment on plans.

tau2 enforces less than policy.md ("the API does not check ..."), so the comparison is:

* A step tau2 rejects must be rejected by the model.
* A step the model rejects and tau2 accepts is expected only if every violation on it is
  one tau2 does not check (`tau2_checks`). From there the two states differ, so the
  comparison stops.
* If the two agree on every step, the model's final state must equal tau2's final
  database: cabins, flights with prices, passengers, bags, payments, gift card balances
  and certificates.
"""

from __future__ import annotations

import itertools
from collections.abc import Iterator
from dataclasses import dataclass

from planfix.airline import oracle
from planfix.airline.model import CABINS, T_BAGGAGES, T_CANCEL, T_FLIGHTS, T_PASSENGERS
from planfix.checker.simulate import simulate
from planfix.model.actions import ToolCall
from planfix.model.rules import Violation


def tau2_checks(v: Violation) -> bool:
    """Does tau2's tool code reject a call for this reason too?"""
    if v.rule_id in ("A5", "WF"):
        return True
    if v.rule_id == "A2":
        return "is not available" in v.message or "too few" in v.message
    if v.rule_id == "A4":
        return "passengers" in v.message
    return False


@dataclass
class Mismatch:
    task_id: str
    plan: list[dict]
    checker: list
    reference: list
    note: str = ""


def against_tau2(task, plan: list[ToolCall]) -> Mismatch | None:
    start = oracle.state_of(task)
    trace = simulate(plan, start)
    db, errors = oracle.execute(plan, oracle.task_db(task))
    rejected = {s for s, _ in errors}

    def mismatch(note: str) -> Mismatch:
        return Mismatch(
            task.task_id,
            [c.to_dict() for c in plan],
            [(v.step, v.rule_id, v.message) for v in trace.violations],
            [list(e) for e in errors],
            note,
        )

    for s in trace.steps:
        mine, theirs = bool(s.violations), s.index in rejected
        if mine == theirs:
            continue
        if mine and not any(tau2_checks(v) for v in s.violations):
            return None  # expected difference; states diverge from here on
        return mismatch(f"first disagreement at step {s.index}")
    if any(s.violations for s in trace.steps):
        return None  # both rejected the same steps; tau2 may raise half-way through a call
    mine = trace.final_state.snapshot()
    theirs = oracle.state_of(task, db).snapshot()
    diff = {k: (mine[k], theirs.get(k)) for k in mine if mine[k] != theirs.get(k)}
    return mismatch(f"final states differ: {diff}") if diff else None


def _key(c: ToolCall) -> str:
    return repr((c.name, sorted((k, repr(v)) for k, v in c.args.items())))


def alphabet(task, base: list[ToolCall]) -> list[ToolCall]:
    """The task's own calls plus variants that exercise each rule."""
    db = oracle.task_db(task)
    user = db.users[task.user_id]
    out: list[ToolCall] = []

    def add(name: str, args: dict) -> None:
        c = ToolCall(name, args)
        if c not in out:
            out.append(c)

    for c in base:
        add(c.name, c.args)
        rid = c.args.get("reservation_id")
        res = db.reservations.get(rid) if rid else None
        if c.name == T_FLIGHTS and res is not None:
            current = [{"flight_number": f.flight_number, "date": f.date} for f in res.flights]
            for cabin in CABINS:
                add(c.name, {**c.args, "cabin": cabin})
                add(c.name, {**c.args, "cabin": cabin, "flights": current})
            for pmid in user.payment_methods:
                add(c.name, {**c.args, "payment_id": pmid})
        if c.name == T_PASSENGERS:
            add(c.name, {**c.args, "passengers": c.args["passengers"][:-1]})
        if c.name == T_BAGGAGES and res is not None:
            for total, nonfree in (
                (res.total_baggages - 1, res.nonfree_baggages),
                (c.args["total_baggages"], c.args["nonfree_baggages"] + 1),
                (c.args["total_baggages"] + 2, c.args["nonfree_baggages"] + 2),
            ):
                if total >= 0:
                    add(c.name, {**c.args, "total_baggages": total, "nonfree_baggages": nonfree})
            for pmid in user.payment_methods:
                add(c.name, {**c.args, "payment_id": pmid})
    for rid in user.reservations[:6]:
        add(T_CANCEL, {"reservation_id": rid})
    for rid, _ in task.complaints:
        n = len(db.reservations[rid].passengers)
        for amount in (50 * n, 100 * n, 1):
            add("send_certificate", {"user_id": task.user_id, "amount": amount})
    return out


def plans(actions: list[ToolCall], k: int) -> Iterator[list[ToolCall]]:
    for n in range(1, k + 1):
        for p in itertools.product(sorted(actions, key=_key), repeat=n):
            yield list(p)
