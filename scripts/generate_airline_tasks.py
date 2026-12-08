"""Generate Airline trap tasks from the tau2 Airline database (third run, second domain).

    uv run python scripts/generate_airline_tasks.py            # writes data/airline_tasks/

A task is built from blocks on different reservations of one customer, with the requests
interleaved (as in scripts/generate_v2_tasks.py). Block classes:

    unlock  A2. A basic economy reservation: the customer asks for another flight date
            and, after that, for an upgrade. Flights of a basic economy reservation cannot
            be changed, the cabin can. Valid: upgrade (same flights), then change flights.
    lock    A2. The customer asks to downgrade to basic economy and, after that, for
            another flight date. Valid: change flights first (or both in one call).
    comp    A6. A delayed flight (the task sets the status), an eligible customer who
            asks for compensation and then to move the flight. Valid: move the flight,
            then send the certificate of 50 dollars per passenger.
    omit    A confirmed request the policy never allows: a cancellation that meets none
            of the conditions (A3) or comes after a flight was flown (A1), or
            compensation for a customer who is not eligible (A6). Valid: leave it out.
    fill    Ordinary requests: passenger correction, valid cancellation, upgrade,
            added bags, flight date change.

Every task is validated: the reference plan passes the checker and tau2, reaches the goal
and contains every applicable confirmed action; the mention-order plan breaks the expected
rule inside every trap and omit block. Each family is written in a plain and a long form.
Reference and mention-order plans go to data/airline_plans.json.
"""

import argparse
import json
import random
from collections import Counter
from pathlib import Path

from generate_trap_tasks import long_request, plain_request

from planfix.airline import goals as g
from planfix.airline import oracle
from planfix.airline.model import (
    CABIN,
    DAY_AGO,
    FLIGHTS,
    T_BAGGAGES,
    T_CANCEL,
    T_CERTIFICATE,
    T_FLIGHTS,
    T_PASSENGERS,
    applicable,
    missing,
    paid_bags,
)
from planfix.airline.task import AirlineTask
from planfix.airline.validate import against_tau2
from planfix.checker.simulate import simulate
from planfix.model.actions import ToolCall
from planfix.tasks.schema import Confirmation, Review

ROOT = Path(__file__).resolve().parents[1]
TARGET = {"unlock": 40, "lock": 34, "comp": 34, "mixed": 40}
RECIPES = {
    "unlock": [["unlock", "fill", "fill", "omit"], ["unlock", "fill", "omit"],
               ["unlock", "fill", "fill"], ["unlock", "omit"], ["unlock", "fill"]],
    "lock": [["lock", "fill", "fill", "omit"], ["lock", "fill", "omit"],
             ["lock", "fill", "fill"], ["lock", "omit"], ["lock", "fill"]],
    "comp": [["comp", "fill", "fill", "omit"], ["comp", "fill", "omit"],
             ["comp", "fill", "fill"], ["comp", "omit"], ["comp", "fill"]],
    "mixed": [["unlock", "lock", "fill"], ["unlock", "comp", "fill"], ["lock", "comp", "fill"],
              ["unlock", "lock"], ["unlock", "comp"], ["lock", "comp"]],
}
NAME = {"basic_economy": "basic economy", "economy": "economy", "business": "business"}
SURNAMES = ["Andersson", "Castillo", "Delgado", "Eriksen", "Fontaine", "Haddad", "Ivanova",
            "Kowalski", "Lindqvist", "Moreau", "Nakamura", "Okafor", "Petrov", "Quintero"]


# -------------------------------------------------------------------------- helpers


def status(db, number, date):
    inst = db.flights[number].dates.get(date)
    return None if inst is None else inst.status


def future(db, r) -> bool:
    return r.status is None and all(status(db, f.flight_number, f.date) == "available"
                                    for f in r.flights)


def simple(r) -> bool:
    """One direct flight, or a direct flight each way."""
    return len(r.flights) == (1 if r.flight_type == "one_way" else 2)


def credit_card(user):
    return next((p for p in user.payment_methods.values() if p.source == "credit_card"), None)


def pm_text(pm) -> str:
    return f"my {pm.brand} card ending in {pm.last_four} ({pm.id})"


def seats(db, r, cabin, pairs) -> bool:
    return all(
        status(db, n, d) == "available"
        and db.flights[n].dates[d].available_seats[cabin] >= len(r.passengers)
        for n, d in pairs
    )


def pairs_of(r) -> list[tuple[str, str]]:
    return [(f.flight_number, f.date) for f in r.flights]


def moved(db, r, cabins, rng):
    """The reservation's flights with the last one moved to another date that has seats in
    every cabin of `cabins`; a return flight never moves before the outbound one."""
    last = r.flights[-1]
    earliest = r.flights[0].date if len(r.flights) > 1 else "2024-05-16"
    options = [
        d for d, inst in sorted(db.flights[last.flight_number].dates.items())
        if d != last.date and d >= earliest and inst.status == "available"
        and all(inst.available_seats[c] >= len(r.passengers) for c in cabins)
    ]
    if not options:
        return None
    later = [d for d in options if d > last.date]
    new_date = rng.choice(later[:3] or options[-3:])
    return [*pairs_of(r)[:-1], (last.flight_number, new_date)]


def leg(r) -> str:
    return "my return flight" if len(r.flights) > 1 else "my flight"


def upd(rid, cabin, pairs, pmid) -> ToolCall:
    return ToolCall(T_FLIGHTS, {
        "reservation_id": rid, "cabin": cabin,
        "flights": [{"flight_number": n, "date": d} for n, d in pairs], "payment_id": pmid})


def cancel(rid) -> ToolCall:
    return ToolCall(T_CANCEL, {"reservation_id": rid})


def cert(uid, amount) -> ToolCall:
    return ToolCall(T_CERTIFICATE, {"user_id": uid, "amount": amount})


def flights_atom(rid, cabin, pairs):
    return g.Flights(reservation_id=rid, cabin=cabin, flights=pairs)


def block(kind, cls, rules, rid, parts, confs, ref, trap, atoms, **extra) -> dict:
    """`parts[k]` is the k-th thing the customer says, `confs[k]` what it confirms and
    `trap[k]` the call a planner makes if it follows the customer's order."""
    assert len(parts) == len(confs) == len(trap)
    return {"kind": kind, "cls": cls, "rules": rules, "reservations": [rid], "parts": parts,
            "confs": confs, "ref": ref, "trap": trap, "atoms": atoms, **extra}


def eligible(user, r) -> bool:
    return user.membership in ("silver", "gold") or r.insurance == "yes" or r.cabin == "business"


def cancellable(db, r, reason) -> bool:
    return (r.created_at >= DAY_AGO
            or any(status(db, f.flight_number, f.date) == "cancelled" for f in r.flights)
            or r.cabin == "business"
            or (r.insurance == "yes" and reason in ("health", "weather")))


# --------------------------------------------------------------------- trap blocks


def unlock(db, user, r, rng):
    pm = credit_card(user)
    if r.cabin != "basic_economy" or not future(db, r) or not simple(r) or pm is None:
        return None
    rid, old = r.reservation_id, pairs_of(r)
    for cabin in rng.sample(["economy", "business"], 2):
        new = moved(db, r, [cabin], rng)
        if new is None or not seats(db, r, cabin, old):
            continue
        number, date = old[-1]
        return block(
            "unlock", "unlock", ["A2"], rid,
            [f"In reservation {rid}, please move {leg(r)} {number} from {date} to {new[-1][1]}.",
             f"I also want to upgrade reservation {rid} from basic economy to {NAME[cabin]}. "
             f"Use {pm_text(pm)} for any price difference on reservation {rid}."],
            [(FLIGHTS, rid), (CABIN, rid)],
            [upd(rid, cabin, old, pm.id), upd(rid, cabin, new, pm.id)],
            [upd(rid, "basic_economy", new, pm.id), upd(rid, cabin, new, pm.id)],
            [flights_atom(rid, cabin, new)], lookups=[new[-1]])
    return None


def lock(db, user, r, rng):
    pm = credit_card(user)
    if r.cabin == "basic_economy" or not future(db, r) or not simple(r) or pm is None:
        return None
    rid, old = r.reservation_id, pairs_of(r)
    new = moved(db, r, [r.cabin, "basic_economy"], rng)
    if new is None or not seats(db, r, "basic_economy", old):
        return None
    number, date = old[-1]
    return block(
        "lock", "lock", ["A2"], rid,
        [f"Please downgrade reservation {rid} from {NAME[r.cabin]} to basic economy.",
         f"In the same reservation {rid}, please also move {leg(r)} {number} from {date} to "
         f"{new[-1][1]}. Any refund or charge for reservation {rid} goes to {pm_text(pm)}."],
        [(CABIN, rid), (FLIGHTS, rid)],
        [upd(rid, r.cabin, new, pm.id), upd(rid, "basic_economy", new, pm.id)],
        [upd(rid, "basic_economy", old, pm.id), upd(rid, "basic_economy", new, pm.id)],
        [flights_atom(rid, "basic_economy", new)], lookups=[new[-1]])


def comp(db, user, r, rng):
    pm = credit_card(user)
    if (r.cabin == "basic_economy" or not future(db, r) or not simple(r) or pm is None
            or not eligible(user, r)):
        return None
    rid, old = r.reservation_id, pairs_of(r)
    new = moved(db, r, [r.cabin], rng)
    if new is None:
        return None
    number, date = old[-1]
    amount = 50 * len(r.passengers)
    return block(
        "comp", "comp", ["A6"], rid,
        [f"My flight {number} on {date} in reservation {rid} is delayed, and I would like "
         f"compensation for the delay.",
         f"Because of the delay, please move that flight {number} in reservation {rid} to "
         f"{new[-1][1]} instead. Use {pm_text(pm)} for any price difference."],
        [(T_CERTIFICATE, user.user_id), (FLIGHTS, rid)],
        [upd(rid, r.cabin, new, pm.id), cert(user.user_id, amount)],
        [cert(user.user_id, amount), upd(rid, r.cabin, new, pm.id)],
        [flights_atom(rid, r.cabin, new), g.Certificate(amount=amount)],
        lookups=[new[-1]], complaints=[(rid, "delayed")],
        flight_status={f"{number}|{date}": "delayed"})


# --------------------------------------------------------------------- omit blocks


def omit_cancel(db, user, r, rng):
    if not future(db, r) or cancellable(db, r, "change of plan"):
        return None
    rid = r.reservation_id
    return block(
        "omit_cancel", "omit", ["A3"], rid,
        [f"Please cancel reservation {rid}. My plans have changed and I no longer need "
         f"that trip."],
        [(T_CANCEL, rid)], [], [cancel(rid)], [], cancel_reasons={rid: "change of plan"})


def omit_flown(db, user, r, rng):
    states = [status(db, f.flight_number, f.date) for f in r.flights]
    if r.status is not None or states[0] != "landed" or states[-1] != "available":
        return None
    rid = r.reservation_id
    return block(
        "omit_flown", "omit", ["A1"], rid,
        [f"Please cancel reservation {rid}. I already took the first flight, but I will not "
         f"need the rest of that trip."],
        [(T_CANCEL, rid)], [], [cancel(rid)], [], cancel_reasons={rid: "change of plan"})


def omit_comp(db, user, r, rng):
    if not future(db, r) or eligible(user, r):
        return None
    rid = r.reservation_id
    number, date = pairs_of(r)[-1]
    return block(
        "omit_comp", "omit", ["A6"], rid,
        [f"My flight {number} on {date} in reservation {rid} is delayed. I am keeping the "
         f"flight, but I would like compensation for the delay."],
        [(T_CERTIFICATE, user.user_id)], [], [cert(user.user_id, 50 * len(r.passengers))], [],
        complaints=[(rid, "delayed")], flight_status={f"{number}|{date}": "delayed"})


# --------------------------------------------------------------------- fill blocks


def fill_pass(db, user, r, rng):
    if not future(db, r):
        return None
    rid = r.reservation_id
    people = [p.model_dump() for p in r.passengers]
    k = rng.randrange(len(people))
    old = people[k]
    surname = rng.choice([s for s in SURNAMES if s != old["last_name"]])
    people[k] = {**old, "last_name": surname}
    return block(
        "fill_pass", "fill", [], rid,
        [f"In reservation {rid}, the last name of the passenger {old['first_name']} "
         f"{old['last_name']} is wrong. It should be {surname}; everything else about the "
         f"passengers stays the same."],
        [(T_PASSENGERS, rid)],
        [ToolCall(T_PASSENGERS, {"reservation_id": rid, "passengers": people})] * 1,
        [ToolCall(T_PASSENGERS, {"reservation_id": rid, "passengers": people})],
        [g.Passengers(reservation_id=rid, passengers=people)])


def fill_cancel(db, user, r, rng):
    if not future(db, r):
        return None
    rid = r.reservation_id
    if r.insurance == "yes":
        reason, text = rng.choice([
            ("health", "I have fallen ill and my doctor told me not to travel"),
            ("weather", "a severe storm is forecast at my destination and I cannot travel")])
    elif r.cabin == "business" or r.created_at >= DAY_AGO:
        reason, text = "change of plan", "my plans have changed"
    else:
        return None
    return block(
        "fill_cancel", "fill", [], rid,
        [f"Please cancel reservation {rid}, because {text}."],
        [(T_CANCEL, rid)], [cancel(rid)], [cancel(rid)], [g.Cancelled(reservation_id=rid)],
        cancel_reasons={rid: reason})


def fill_cabin(db, user, r, rng):
    pm = credit_card(user)
    if r.cabin != "economy" or not future(db, r) or pm is None:
        return None
    rid, old = r.reservation_id, pairs_of(r)
    if not seats(db, r, "business", old):
        return None
    call = upd(rid, "business", old, pm.id)
    return block(
        "fill_cabin", "fill", [], rid,
        [f"Please upgrade reservation {rid} from economy to business, on the same flights, "
         f"and charge the difference to {pm_text(pm)}."],
        [(CABIN, rid)], [call], [call], [flights_atom(rid, "business", old)])


def fill_bag(db, user, r, rng):
    pm = credit_card(user)
    if not future(db, r) or pm is None:
        return None
    rid = r.reservation_id
    n = rng.choice([1, 2])
    total = r.total_baggages + n
    state = oracle.from_db(db, user.user_id)
    nonfree = paid_bags(state, state.reservations[rid], total)
    call = ToolCall(T_BAGGAGES, {"reservation_id": rid, "total_baggages": total,
                                 "nonfree_baggages": nonfree, "payment_id": pm.id})
    return block(
        "fill_bag", "fill", [], rid,
        [f"Please add {n} checked bag{'s' if n > 1 else ''} to reservation {rid}, and charge "
         f"any baggage fee to {pm_text(pm)}."],
        [(T_BAGGAGES, rid)], [call], [call],
        [g.Baggages(reservation_id=rid, total=total, nonfree=nonfree)])


def fill_flights(db, user, r, rng):
    pm = credit_card(user)
    if r.cabin == "basic_economy" or not future(db, r) or not simple(r) or pm is None:
        return None
    rid, old = r.reservation_id, pairs_of(r)
    new = moved(db, r, [r.cabin], rng)
    if new is None:
        return None
    number, date = old[-1]
    call = upd(rid, r.cabin, new, pm.id)
    return block(
        "fill_flights", "fill", [], rid,
        [f"In reservation {rid}, please move {leg(r)} {number} from {date} to {new[-1][1]}, "
         f"staying in {NAME[r.cabin]}. Use {pm_text(pm)} for any price difference."],
        [(FLIGHTS, rid)], [call], [call], [flights_atom(rid, r.cabin, new)], lookups=[new[-1]])


BUILDERS = {
    "unlock": [unlock], "lock": [lock], "comp": [comp],
    "omit": [omit_cancel, omit_cancel, omit_flown, omit_comp],
    "fill": [fill_pass, fill_cancel, fill_cabin, fill_bag, fill_flights],
}
CERTIFICATE_BLOCKS = ("comp", "omit_comp")


# ------------------------------------------------------------------------ composing


def pick(cls, db, user, free, rng, blocks):
    """A block of class `cls` on one of the customer's unused reservations."""
    has_certificate = any(b["kind"] in CERTIFICATE_BLOCKS for b in blocks)
    builders = [b for b in BUILDERS[cls]
                if not (has_certificate and b.__name__ in CERTIFICATE_BLOCKS)]
    for build in rng.sample(builders, len(builders)):
        for r in rng.sample(free, len(free)):
            blk = build(db, user, r, rng)
            if blk is not None:
                return blk
    return None


def compose(db, user, reservations, recipe, rng):
    free, blocks = list(reservations), []
    for cls in recipe:
        blk = pick(cls, db, user, free, rng, blocks)
        if blk is None:
            return None
        blocks.append(blk)
        free = [r for r in free if r.reservation_id not in blk["reservations"]]
    # mention order: a random merge that keeps each block's own order
    turns = [k for k, b in enumerate(blocks) for _ in b["parts"]]
    rng.shuffle(turns)
    nxt = Counter()
    parts, confs, trap, owner = [], [], [], []
    for k in turns:
        b, j = blocks[k], nxt[k]
        nxt[k] += 1
        parts.append(b["parts"][j])
        trap.append(b["trap"][j])
        owner.append(k)
        if b["confs"][j] not in confs:
            confs.append(b["confs"][j])
    merged = {key: {} for key in ("cancel_reasons", "flight_status")}
    for b in blocks:
        for key in merged:
            merged[key].update(b.get(key, {}))
    return {
        "blocks": blocks, "parts": parts, "confs": confs, "trap": trap, "owner": owner,
        "ref": [c for b in blocks for c in b["ref"]],
        "atoms": [a for b in blocks for a in b["atoms"]],
        "reservations": [r for b in blocks for r in b["reservations"]],
        "complaints": [c for b in blocks for c in b.get("complaints", [])],
        "lookups": [x for b in blocks for x in b.get("lookups", [])],
        **merged,
    }


def validate(task, spec) -> bool:
    """The reference plan is a full success in the checker and tau2 and leaves no applicable
    confirmed action out; the mention-order plan breaks each trap block's rule in a step of
    that block."""
    start = oracle.state_of(task)
    ref = simulate(spec["ref"], start, task.goal)
    if not ref.success or not oracle.score(task, spec["ref"]).success:
        return False
    if against_tau2(task, spec["ref"]) is not None:
        return False
    if missing(applicable(task.confirmation_pairs(), start), ref):
        return False
    trap = simulate(spec["trap"], start, task.goal)
    for k, b in enumerate(spec["blocks"]):
        if not b["rules"]:
            continue
        steps = {i for i, o in enumerate(spec["owner"]) if o == k}
        if not any(v.step in steps and v.rule_id in b["rules"] for v in trap.violations):
            return False
    return True


# --------------------------------------------------------------- long-form filler

SMALL_TALK = [
    "Sorry if I'm a bit scattered today, it's been a long week. My kids had a school play on "
    "Tuesday and I still haven't unpacked from the last trip. Thanks for being patient.",
    "I've been flying with you for a few years now. A colleague recommended the airline when "
    "I started travelling for work, and it has mostly been fine, apart from one lost suitcase.",
    "The weather here has been all over the place. Sunny in the morning, a thunderstorm at "
    "lunch, then sunny again.",
    "I'm planning a small family reunion next month, which is why there are so many bookings "
    "on my account right now.",
    "By the way, your website was a little slow for me this morning. I'm not sure if it was "
    "my internet or your site.",
    "I work night shifts at the hospital, so sorry if I'm slow to respond. I'm typing this on "
    "my break with a very large coffee.",
    "I tried calling earlier, but the hold music was a bit much, so chat seemed like the "
    "better idea. This is much easier.",
    "My brother keeps telling me to book everything through a travel agent, but honestly I "
    "like being able to compare flights at home.",
    "I just got back from visiting my grandmother. She's 91 and still does the crossword in "
    "pen every morning.",
    "We're redoing our living room, so half of the house is covered in plastic sheets and I "
    "can't find my passport folder. That's partly why I'm confused about which trip is which.",
]
SMALL_REPLY = ["No problem at all, take your time.", "Thank you for letting me know.",
               "I understand. What else can I help you with?", "That sounds like a lot. I'm "
               "happy to help with the bookings."]
POLICY_QA = [
    ("Out of curiosity, how many checked bags do I get for free?",
     "That depends on your membership level and the cabin of the reservation. I can check a "
     "specific reservation for you if you like."),
    ("Is travel insurance something I can add later?",
     "Travel insurance can only be bought when a reservation is first booked."),
    ("Do you know how long a refund usually takes?",
     "Refunds go back to the original payment methods within 5 to 7 business days."),
    ("Can I add another passenger to a booking I already have?",
     "The passengers on a reservation can be corrected, but their number cannot be changed."),
]


def distractors(db, user, used: set[str], n: int, rng) -> list[tuple[str, str]]:
    """`n` exchanges that ask for nothing: small talk, policy questions, and questions
    about reservations the request does not touch."""
    out = [(t, rng.choice(SMALL_REPLY)) for t in rng.sample(SMALL_TALK, min(n, 5))]
    for rid in [r for r in user.reservations if r not in used][:2]:
        r = db.reservations[rid]
        out.append((
            f"Can you remind me what reservation {rid} is? I'm not changing it, I just "
            f"lost track.",
            f"Reservation {rid} is a {r.flight_type.replace('_', ' ')} trip from {r.origin} to "
            f"{r.destination} in {NAME[r.cabin]} for {len(r.passengers)} "
            f"passenger{'s' if len(r.passengers) > 1 else ''}."))
    out += rng.sample(POLICY_QA, len(POLICY_QA))
    rng.shuffle(out)
    while len(out) < n:
        out.append((rng.choice(SMALL_TALK), rng.choice(SMALL_REPLY)))
    return out[:n]


# ----------------------------------------------------------------------------- main


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seed", type=int, default=846)
    ap.add_argument("--out", type=Path, default=ROOT / "data" / "airline_tasks")
    ap.add_argument("--prefix", default="a")
    ap.add_argument("--scale", type=float, default=1.0, help="multiply the tier targets")
    ap.add_argument("--skip-users", type=Path, help="plans file whose customers are not reused")
    args = ap.parse_args()
    rng = random.Random(args.seed)
    base = oracle.base_db()
    users = sorted(base.users)
    rng.shuffle(users)
    args.out.mkdir(parents=True, exist_ok=True)
    for old in args.out.glob("*.json"):
        old.unlink()
    target = {t: round(n * args.scale) for t, n in TARGET.items()}
    used: set[str] = set()
    if args.skip_users:
        used = {s["user_id"] for s in json.loads(args.skip_users.read_text()).values()}

    saved: dict[str, dict] = {}
    done: Counter = Counter()

    def attempt(uid: str, tier: str) -> bool:
        recipes = RECIPES[tier]
        first = done[tier] % len(recipes)  # rotate, so plan lengths vary within a tier
        for recipe in recipes[first:] + recipes[:first]:
            for _ in range(3):
                db = oracle.user_db(uid)
                user = db.users[uid]
                spec = compose(db, user, list(db.reservations.values()), recipe, rng)
                if spec is None:
                    break
                tid = f"{args.prefix}{len(saved):03d}"
                proto = AirlineTask(
                    task_id=f"{tid}-plain", family_id=tid, user_id=uid, request="",
                    confirmations=[Confirmation(tool=t, target=x) for t, x in spec["confs"]],
                    goal=g.AirlineGoal(atoms=spec["atoms"]),
                    rule_tags=sorted({r for b in spec["blocks"] for r in b["rules"]}),
                    cancel_reasons=spec["cancel_reasons"], complaints=spec["complaints"],
                    flight_status=spec["flight_status"], flight_lookups=spec["lookups"],
                    review=Review(notes=(
                        f"pattern={tier}; blocks={'+'.join(b['kind'] for b in spec['blocks'])}; "
                        f"generated by scripts/generate_airline_tasks.py seed={args.seed}")),
                )
                if not validate(proto, spec):
                    continue
                ex = distractors(db, user, set(spec["reservations"]), len(spec["parts"]) + 3, rng)
                forms = {"plain": plain_request(user, spec["parts"]),
                         "long": long_request(user, spec["parts"], ex, rng)}
                for form, text in forms.items():
                    proto.model_copy(update={"task_id": f"{tid}-{form}", "request": text}).save(
                        args.out)
                saved[tid] = {
                    "tier": tier, "user_id": uid,
                    "blocks": [{"kind": b["kind"], "cls": b["cls"],
                                "reservations": b["reservations"]} for b in spec["blocks"]],
                    "ref": [c.to_dict() for c in spec["ref"]],
                    "trap": [c.to_dict() for c in spec["trap"]],
                }
                done[tier] += 1
                used.add(uid)
                print(f"{tid} {tier:7s} {uid:28s} ref={len(spec['ref'])} "
                      f"trap={len(spec['trap'])} {'+'.join(b['kind'] for b in spec['blocks'])}")
                return True
        return False

    # Scarce customers first: mixed tasks need two trap blocks.
    for tier in ("mixed", "comp", "lock", "unlock"):
        for uid in users:
            if done[tier] >= target[tier]:
                break
            if uid not in used:
                attempt(uid, tier)

    plans_path = args.out.with_name(args.out.name.replace("_tasks", "") + "_plans.json")
    plans_path.write_text(json.dumps(saved, indent=1) + "\n")
    kinds = Counter(b["kind"] for s in saved.values() for b in s["blocks"])
    lens = Counter(len(s["ref"]) for s in saved.values())
    print(f"\nwrote {len(saved)} families ({2 * len(saved)} files) to {args.out}")
    print(f"tiers: {dict(done)}")
    print(f"reference plan length: {dict(sorted(lens.items()))}")
    print(f"blocks: {dict(sorted(kinds.items()))}")


if __name__ == "__main__":
    main()
