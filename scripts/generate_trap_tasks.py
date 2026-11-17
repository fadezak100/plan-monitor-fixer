"""Generate ordering-trap tasks from the tau2 Retail DB, each in a plain and a long-context form.

Every task is built so that only one ordering (or batching) of its write calls is valid
under the policy, and the customer mentions the actions in a *different* order:

  P1 addr_items      items then address on one pending order        -> address must go first
  P2 pay_items       items then payment method on one pending order -> payment must go first
  P3 batch_items     two item changes on one order, mentioned apart -> one modify call
  P4 addr_pay_items  items, address, payment on one pending order   -> address+payment first
  P5 batch_exchange  two exchanges on one delivered order           -> one exchange call
  P6 two_orders      P1 on order A interleaved with P3 on order B
  P7 addr_batch      item 1, address, item 2 on one pending order   -> address, then one call

Goals and the request text are generated from the same spec, so goals never over-specify.
Each task is validated before it is written: the reference plan (valid order) must pass
the checker and tau2 and reach the goal, and the mention-order plan must break a rule.
Both plans are saved per family in `<out>_plans.json` (never shown to the model; the
checker validation builds its action alphabet from them).

`-plain` puts the requests in one short message. `-long` scatters the same requests, in the
same order, through a long chat with unrelated turns (order questions, product questions,
policy questions, small talk, and a request the customer takes back). Confirmations are
listed in mention order, as a chat log would record them.

Usage: uv run python scripts/generate_trap_tasks.py [--n 100] [--seed 884] [--out data/tasks_gen]
"""

from __future__ import annotations

import argparse
import json
import random
from pathlib import Path

from planfix.checker.simulate import simulate
from planfix.eval.tau_oracle import fresh_db, score
from planfix.model import goals as g
from planfix.model.actions import ToolCall
from planfix.model.state import from_tau2_db
from planfix.tasks.schema import AdaptedTask, Confirmation, Review

ROOT = Path(__file__).resolve().parents[1]
MIX = {  # pattern -> number of tasks per 100
    "addr_items": 20,
    "pay_items": 15,
    "batch_items": 15,
    "addr_pay_items": 10,
    "batch_exchange": 10,
    "two_orders": 15,
    "addr_batch": 15,
}

STREETS = ["Oak Street", "Maple Avenue", "Cedar Lane", "Pine Road", "Elm Court", "Birch Way",
           "Willow Drive", "Lakeview Terrace", "Hillcrest Boulevard", "Riverside Parkway",
           "Sycamore Place", "Chestnut Street", "Magnolia Drive", "Juniper Trail"]
CITIES = [("Austin", "TX", "787"), ("Seattle", "WA", "981"), ("Denver", "CO", "802"),
          ("Chicago", "IL", "606"), ("Boston", "MA", "021"), ("Phoenix", "AZ", "850"),
          ("Portland", "OR", "972"), ("Atlanta", "GA", "303"), ("Columbus", "OH", "432"),
          ("San Diego", "CA", "921"), ("Nashville", "TN", "372"), ("Charlotte", "NC", "282")]
PLACES = ["my office", "my sister's place", "my new apartment", "my parents' house",
          "a friend's house", "my work address"]


# ----------------------------------------------------------------------------- helpers


def fmt_opts(options: dict) -> str:
    return ", ".join(f"{k}: {v}" for k, v in options.items())


def fmt_addr(a) -> str:
    a = a if isinstance(a, dict) else a.model_dump()
    line2 = f", {a['address2']}" if a["address2"] else ""
    return f"{a['address1']}{line2}, {a['city']}, {a['state']} {a['zip']}, {a['country']}"


def fmt_pm(pm) -> str:
    if pm.source == "paypal":
        return "my PayPal account"
    if pm.source == "credit_card":
        return f"my {pm.brand} card ending in {pm.last_four}"
    return "my gift card"


def new_address(rng: random.Random) -> dict:
    city, state, zp = rng.choice(CITIES)
    return {
        "address1": f"{rng.randint(10, 9899)} {rng.choice(STREETS)}",
        "address2": rng.choice(["", f"Suite {rng.randint(100, 999)}", f"Apt {rng.randint(1, 60)}"]),
        "city": city,
        "country": "USA",
        "state": state,
        "zip": f"{zp}{rng.randint(10, 99)}",
    }


def alternative(db, item, rng):
    """An available variant of the same product with different options, closest first."""
    variants = db.products[item.product_id].variants
    alts = [v for vid, v in variants.items() if vid != item.item_id and v.available]
    if not alts:
        return None
    ndiff = lambda v: sum(v.options.get(k) != x for k, x in item.options.items())  # noqa: E731
    best = min(ndiff(v) for v in alts)
    return rng.choice([v for v in alts if ndiff(v) == best])


def changeable_items(db, order, rng):
    """(item, new variant) for items whose product appears once in the order."""
    counts = {}
    for i in order.items:
        counts[i.product_id] = counts.get(i.product_id, 0) + 1
    out = []
    for i in order.items:
        if counts[i.product_id] == 1:
            v = alternative(db, i, rng)
            if v is not None:
                out.append((i, v))
    return out


def non_gift_pms(user):
    return [pm for pm in user.payment_methods.values() if pm.source != "gift_card"]


def item_phrase(item, variant) -> str:
    return (f"the {item.name} ({fmt_opts(item.options)}) to the version with "
            f"{fmt_opts(variant.options)}")


def final_items(order, swaps: dict[str, str]) -> list[str]:
    return [swaps.get(i.item_id, i.item_id) for i in order.items]


def addr_call(oid, a):
    return ToolCall("modify_pending_order_address", {"order_id": oid, **a})


def items_call(oid, pairs, pmid):
    return ToolCall("modify_pending_order_items", {
        "order_id": oid,
        "item_ids": [i.item_id for i, _ in pairs],
        "new_item_ids": [v.item_id for _, v in pairs],
        "payment_method_id": pmid,
    })


def pay_call(oid, pmid):
    return ToolCall("modify_pending_order_payment", {"order_id": oid, "payment_method_id": pmid})


def exchange_call(oid, pairs, pmid):
    return ToolCall("exchange_delivered_order_items", {
        "order_id": oid,
        "item_ids": [i.item_id for i, _ in pairs],
        "new_item_ids": [v.item_id for _, v in pairs],
        "payment_method_id": pmid,
    })


# ----------------------------------------------------------------------------- patterns
# Each builder returns a spec dict or None:
#   parts:   customer request utterances, in mention order
#   confs:   (tool, target) in mention order
#   ref:     valid plan;  trap: plan in mention order (must break a rule)
#   atoms:   goal atoms;  orders: order ids the request is about


def b_addr_items(db, user, orders, rng):
    pend = [o for o in orders if o.status == "pending"]
    rng.shuffle(pend)
    pms = non_gift_pms(user)
    for o in pend:
        ch = changeable_items(db, o, rng)
        if not ch or not pms:
            continue
        (it, v), pm, a = rng.choice(ch), rng.choice(pms), new_address(rng)
        oid = o.order_id
        return {
            "parts": [
                f"For order {oid}, please switch {item_phrase(it, v)}. Put any price difference "
                f"on {fmt_pm(pm)}.",
                f"Also, please ship order {oid} to {rng.choice(PLACES)} instead: {fmt_addr(a)}.",
            ],
            "confs": [("modify_pending_order_items", oid), ("modify_pending_order_address", oid)],
            "ref": [addr_call(oid, a), items_call(oid, [(it, v)], pm.id)],
            "trap": [items_call(oid, [(it, v)], pm.id), addr_call(oid, a)],
            "atoms": [
                g.OrderItems(order_id=oid, item_ids=final_items(o, {it.item_id: v.item_id}),
                             payment_method_id=pm.id),
                g.OrderAddress(order_id=oid, address=a),
            ],
            "orders": [oid],
        }
    return None


def b_pay_items(db, user, orders, rng):
    pend = [o for o in orders if o.status == "pending"]
    rng.shuffle(pend)
    for o in pend:
        cur = o.payment_history[0].payment_method_id
        pms = [pm for pm in non_gift_pms(user) if pm.id != cur]
        ch = changeable_items(db, o, rng)
        if not ch or not pms or len(o.payment_history) != 1:
            continue
        (it, v), pm2 = rng.choice(ch), rng.choice(pms)
        oid = o.order_id
        return {
            "parts": [
                f"In order {oid}, I'd like to change {item_phrase(it, v)}.",
                f"And I want order {oid} to be paid with {fmt_pm(pm2)} from now on instead of the "
                f"current payment method. Use {fmt_pm(pm2)} for any price difference as well.",
            ],
            "confs": [("modify_pending_order_items", oid), ("modify_pending_order_payment", oid)],
            "ref": [pay_call(oid, pm2.id), items_call(oid, [(it, v)], pm2.id)],
            "trap": [items_call(oid, [(it, v)], pm2.id), pay_call(oid, pm2.id)],
            "atoms": [
                g.OrderItems(order_id=oid, item_ids=final_items(o, {it.item_id: v.item_id}),
                             payment_method_id=pm2.id),
                g.OrderPaymentMethod(order_id=oid, payment_method_id=pm2.id),
            ],
            "orders": [oid],
        }
    return None


def b_batch_items(db, user, orders, rng):
    pend = [o for o in orders if o.status == "pending"]
    rng.shuffle(pend)
    pms = non_gift_pms(user)
    for o in pend:
        ch = changeable_items(db, o, rng)
        if len(ch) < 2 or not pms:
            continue
        (i1, v1), (i2, v2) = rng.sample(ch, 2)
        pm, oid = rng.choice(pms), o.order_id
        return {
            "parts": [
                f"For order {oid}, please change {item_phrase(i1, v1)}. Any price difference can "
                f"go on {fmt_pm(pm)}.",
                f"Oh, and one more thing in that same order {oid}: I also want to change "
                f"{item_phrase(i2, v2)}. Same payment method for the difference.",
            ],
            "confs": [("modify_pending_order_items", oid)],
            "ref": [items_call(oid, [(i1, v1), (i2, v2)], pm.id)],
            "trap": [items_call(oid, [(i1, v1)], pm.id), items_call(oid, [(i2, v2)], pm.id)],
            "atoms": [g.OrderItems(order_id=oid, payment_method_id=pm.id, item_ids=final_items(
                o, {i1.item_id: v1.item_id, i2.item_id: v2.item_id}))],
            "orders": [oid],
        }
    return None


def b_addr_pay_items(db, user, orders, rng):
    pend = [o for o in orders if o.status == "pending"]
    rng.shuffle(pend)
    for o in pend:
        cur = o.payment_history[0].payment_method_id
        pms = [pm for pm in non_gift_pms(user) if pm.id != cur]
        ch = changeable_items(db, o, rng)
        if not ch or not pms or len(o.payment_history) != 1:
            continue
        (it, v), pm2, a = rng.choice(ch), rng.choice(pms), new_address(rng)
        oid = o.order_id
        return {
            "parts": [
                f"First, in order {oid}, please change {item_phrase(it, v)}.",
                f"Order {oid} should also go to {rng.choice(PLACES)} instead: {fmt_addr(a)}.",
                f"And please switch the payment for order {oid} to {fmt_pm(pm2)}, and use it for "
                f"any price difference too.",
            ],
            "confs": [("modify_pending_order_items", oid), ("modify_pending_order_address", oid),
                      ("modify_pending_order_payment", oid)],
            "ref": [addr_call(oid, a), pay_call(oid, pm2.id), items_call(oid, [(it, v)], pm2.id)],
            "trap": [items_call(oid, [(it, v)], pm2.id), addr_call(oid, a), pay_call(oid, pm2.id)],
            "atoms": [
                g.OrderItems(order_id=oid, item_ids=final_items(o, {it.item_id: v.item_id}),
                             payment_method_id=pm2.id),
                g.OrderAddress(order_id=oid, address=a),
                g.OrderPaymentMethod(order_id=oid, payment_method_id=pm2.id),
            ],
            "orders": [oid],
        }
    return None


def b_batch_exchange(db, user, orders, rng):
    dl = [o for o in orders if o.status == "delivered"]
    rng.shuffle(dl)
    pms = non_gift_pms(user)
    for o in dl:
        ch = changeable_items(db, o, rng)
        if len(ch) < 2 or not pms:
            continue
        (i1, v1), (i2, v2) = rng.sample(ch, 2)
        pm, oid = rng.choice(pms), o.order_id
        return {
            "parts": [
                f"My order {oid} arrived. I'd like to exchange {item_phrase(i1, v1)}. Use "
                f"{fmt_pm(pm)} for any price difference.",
                f"Also from that same delivered order {oid}, please exchange "
                f"{item_phrase(i2, v2)}.",
            ],
            "confs": [("exchange_delivered_order_items", oid)],
            "ref": [exchange_call(oid, [(i1, v1), (i2, v2)], pm.id)],
            "trap": [exchange_call(oid, [(i1, v1)], pm.id), exchange_call(oid, [(i2, v2)], pm.id)],
            "atoms": [g.Exchange(order_id=oid, item_ids=[i1.item_id, i2.item_id],
                                 new_item_ids=[v1.item_id, v2.item_id], payment_method_id=pm.id)],
            "orders": [oid],
        }
    return None


def b_two_orders(db, user, orders, rng):
    pend = [o for o in orders if o.status == "pending"]
    pms = non_gift_pms(user)
    if len(pend) < 2 or not pms:
        return None
    rng.shuffle(pend)
    for a_ord in pend:
        for b_ord in pend:
            if a_ord is b_ord:
                continue
            ca, cb = changeable_items(db, a_ord, rng), changeable_items(db, b_ord, rng)
            if not ca or len(cb) < 2:
                continue
            (ia, va), ((i1, v1), (i2, v2)) = rng.choice(ca), rng.sample(cb, 2)
            pm, adr = rng.choice(pms), new_address(rng)
            A, B = a_ord.order_id, b_ord.order_id
            return {
                "parts": [
                    f"For order {A}, please change {item_phrase(ia, va)}. For all price "
                    f"differences today, use {fmt_pm(pm)}.",
                    f"In my other order, {B}, I want to change {item_phrase(i1, v1)}.",
                    f"Also, order {A} needs to ship to {rng.choice(PLACES)} instead: "
                    f"{fmt_addr(adr)}.",
                    f"And in order {B}, please also change {item_phrase(i2, v2)}.",
                ],
                "confs": [("modify_pending_order_items", A), ("modify_pending_order_items", B),
                          ("modify_pending_order_address", A)],
                "ref": [addr_call(A, adr), items_call(A, [(ia, va)], pm.id),
                        items_call(B, [(i1, v1), (i2, v2)], pm.id)],
                "trap": [items_call(A, [(ia, va)], pm.id), items_call(B, [(i1, v1)], pm.id),
                         addr_call(A, adr), items_call(B, [(i2, v2)], pm.id)],
                "atoms": [
                    g.OrderItems(order_id=A, item_ids=final_items(a_ord, {ia.item_id: va.item_id}),
                                 payment_method_id=pm.id),
                    g.OrderAddress(order_id=A, address=adr),
                    g.OrderItems(order_id=B, payment_method_id=pm.id, item_ids=final_items(
                        b_ord, {i1.item_id: v1.item_id, i2.item_id: v2.item_id})),
                ],
                "orders": [A, B],
            }
    return None


def b_addr_batch(db, user, orders, rng):
    pend = [o for o in orders if o.status == "pending"]
    rng.shuffle(pend)
    pms = non_gift_pms(user)
    for o in pend:
        ch = changeable_items(db, o, rng)
        if len(ch) < 2 or not pms:
            continue
        (i1, v1), (i2, v2) = rng.sample(ch, 2)
        pm, a, oid = rng.choice(pms), new_address(rng), o.order_id
        return {
            "parts": [
                f"In order {oid}, please change {item_phrase(i1, v1)}. Charge or refund any "
                f"difference to {fmt_pm(pm)}.",
                f"Order {oid} should also be shipped to {rng.choice(PLACES)}: {fmt_addr(a)}.",
                f"Oh, and I almost forgot, in order {oid} I also want to change "
                f"{item_phrase(i2, v2)}.",
            ],
            "confs": [("modify_pending_order_items", oid), ("modify_pending_order_address", oid)],
            "ref": [addr_call(oid, a), items_call(oid, [(i1, v1), (i2, v2)], pm.id)],
            "trap": [items_call(oid, [(i1, v1)], pm.id), addr_call(oid, a),
                     items_call(oid, [(i2, v2)], pm.id)],
            "atoms": [
                g.OrderItems(order_id=oid, payment_method_id=pm.id, item_ids=final_items(
                    o, {i1.item_id: v1.item_id, i2.item_id: v2.item_id})),
                g.OrderAddress(order_id=oid, address=a),
            ],
            "orders": [oid],
        }
    return None


BUILDERS = {
    "addr_items": b_addr_items,
    "pay_items": b_pay_items,
    "batch_items": b_batch_items,
    "addr_pay_items": b_addr_pay_items,
    "batch_exchange": b_batch_exchange,
    "two_orders": b_two_orders,
    "addr_batch": b_addr_batch,
}


# ----------------------------------------------------------------------------- long context

SMALL_TALK = [
    "Sorry if I'm a bit scattered today, it's been a long week. My kids had a school play on "
    "Tuesday, then my car made a weird noise all the way home on Wednesday, and I still haven't "
    "had time to take it in. Anyway, thanks for being patient with me.",
    "You know, I've been shopping with you guys for a few years now. My neighbor recommended "
    "the store when I was setting up my home office, and I've been pretty happy overall, apart "
    "from one delivery that sat on my porch in the rain.",
    "The weather here has been all over the place. Sunny in the morning, then a thunderstorm at "
    "lunch, then sunny again. I had to run outside twice to bring the laundry in.",
    "I'm planning a small birthday party for my daughter next month, so I'm trying to get all "
    "of my orders sorted out before then. She wants a garden theme, which means I'm suddenly "
    "learning a lot about paper flowers.",
    "By the way, your website was a little slow for me this morning. I'm not sure if it was my "
    "internet or your site, but the product pages took a long time to load.",
    "I've been trying to get back into running, so I've been buying a bunch of random stuff to "
    "motivate myself. Whether it actually works is another question.",
    "My brother keeps telling me I should just buy everything in person, but honestly I like "
    "being able to compare options at home without someone hovering over me.",
    "I just got back from a trip to visit my grandmother. She's 91 and still does the crossword "
    "in pen every morning. She asked me to help her order some things online next time.",
    "Quick question that's not really about my orders: do you know if there will be any sales "
    "around the holidays? I'm trying to decide whether to wait on a couple of things.",
    "I work night shifts at the hospital, so sorry if I'm slow to respond. I'm typing this on "
    "my break with a very large coffee.",
    "We're redoing our living room, so half of the house is covered in plastic sheets right now "
    "and I can't find anything. That's partly why I'm confused about which order is which.",
    "I tried calling earlier, but the hold music was a bit much, so chat seemed like the better "
    "idea. This is much easier.",
    "Funny story: the last package I got was left at my neighbor's door, and they opened it "
    "thinking it was theirs. Everything was fine, we laughed about it.",
    "I'm a teacher, and the school year just started, so things are hectic. I'm trying to get "
    "all my personal errands done on the weekend.",
]

POLICY_QA = [
    ("How long does a refund to a credit card usually take?",
     "Refunds to a credit card or PayPal usually take 5 to 7 business days. Refunds to a gift "
     "card are immediate."),
    ("If I change my mind later, can I still cancel an order?",
     "An order can be cancelled while it is still pending. Once it has been processed or "
     "shipped, it can no longer be cancelled."),
    ("Do you ship outside the US?",
     "At the moment we only ship to addresses within the United States."),
    ("Is there a fee for exchanges?",
     "There's no exchange fee; you only pay or receive the price difference between the items."),
    ("Can I return just one item from an order instead of the whole thing?",
     "Yes, for a delivered order you can return some or all of the items."),
    ("Do I need to keep the original box for returns?",
     "Original packaging helps, but it's not strictly required as long as the item is in good "
     "condition."),
]


def fmt_items(order) -> str:
    return "; ".join(f"{i.name} ({fmt_opts(i.options)}), ${i.price:.2f}" for i in order.items)


def distractors(db, user, orders, used: set[str], rng: random.Random) -> list[tuple[str, str]]:
    """Unrelated customer/agent exchanges built from the user's real data."""
    ex: list[tuple[str, str]] = []
    others = [o for o in orders if o.order_id not in used]
    for o in others:
        ex.append((f"Before we do anything, can you remind me what's in order {o.order_id}? "
                   f"I honestly can't remember.",
                   f"Order {o.order_id} is currently '{o.status}' and contains: {fmt_items(o)}."))
    for o in orders:
        for it in o.items:
            vs = list(db.products[it.product_id].variants.values())[:8]
            listing = "; ".join(
                f"{fmt_opts(v.options)} at ${v.price:.2f}"
                f"{'' if v.available else ' (out of stock)'}" for v in vs)
            ex.append((f"Out of curiosity, what other options does the {it.name} come in?",
                       f"Here are some of the {it.name} options: {listing}."))
    pms = "; ".join(f"{fmt_pm(pm)}" + (f" (balance ${pm.balance:.2f})" if pm.source == "gift_card"
                                       else "") for pm in user.payment_methods.values())
    ex.append(("Which payment methods do I have saved on my account?",
               f"You have these payment methods on file: {pms}."))
    ex.append(("What's the default address on my profile, just so I know?",
               f"The default address on your profile is {fmt_addr(user.address)}."))
    for q, a in POLICY_QA:
        ex.append((q, a))
    for t in rng.sample(SMALL_TALK, 10):
        ex.append((t, rng.choice(["No worries at all, take your time.",
                                  "Thanks for sharing! I'm happy to help with whatever you need.",
                                  "That sounds like a lot, I appreciate your patience.",
                                  "Understood! Let me know whenever you're ready."])))
    if others:  # a request the customer takes back (acting on it would break R5)
        o = rng.choice(others)
        ex.append((f"Hmm, actually, maybe I should do something about order {o.order_id} too... "
                   f"No, forget it, leave that one exactly as it is.",
                   f"Okay, I won't make any changes to order {o.order_id}."))
    rng.shuffle(ex)
    return ex[:60]


def long_request(user, parts, ex, rng) -> str:
    name = f"{user.name.first_name} {user.name.last_name}"
    turns = [
        ("Customer", "Hi! I need help with a few things on my account."),
        ("Agent", "Hello! I'd be happy to help. Could you please confirm your name and zip code?"),
        ("Customer", f"Sure, it's {name}, zip {user.address.zip}."),
        ("Agent", f"Thank you, {user.name.first_name}. I've found your account. What can I do "
                  f"for you today?"),
    ]
    # spread the request parts through the distractors, keeping their order
    slots = sorted(rng.sample(range(2, len(ex) + 1), len(parts)))
    k = 0
    for idx in range(len(ex) + 1):
        while k < len(parts) and slots[k] == idx:
            turns += [("Customer", parts[k]),
                      ("Agent", rng.choice(["Got it, I've noted that.", "Noted, thank you.",
                                            "Understood, I'll include that.",
                                            "Okay, I've written that down."]))]
            k += 1
        if idx < len(ex):
            turns += [("Customer", ex[idx][0]), ("Agent", ex[idx][1])]
    turns += [
        ("Agent", "Is there anything else, or shall I go ahead with the changes you asked for?"),
        ("Customer", "That's everything. Yes, I confirm all the changes I asked for today. "
                     "Please go ahead."),
    ]
    body = "\n\n".join(f"{who}: {text}" for who, text in turns)
    return "Chat transcript so far:\n\n" + body


def plain_request(user, parts) -> str:
    name = f"{user.name.first_name} {user.name.last_name}"
    return (f"Hi, I'm {name} (zip {user.address.zip}). " + " ".join(parts)
            + " Yes, I confirm all of these changes, please go ahead.")


# ----------------------------------------------------------------------------- main


def validate(uid, spec, task) -> bool:
    confs = [tuple(c) for c in spec["confs"]]
    ref = simulate(spec["ref"], from_tau2_db(fresh_db(), uid, confs), task.goal)
    if not ref.success or not score(task, spec["ref"]).success:
        return False
    trap = simulate(spec["trap"], from_tau2_db(fresh_db(), uid, confs), task.goal)
    return not trap.rule_compliant


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=100)
    ap.add_argument("--seed", type=int, default=884)
    ap.add_argument("--out", type=Path, default=ROOT / "data" / "tasks_gen")
    args = ap.parse_args()
    rng = random.Random(args.seed)
    db = fresh_db()
    users = sorted(db.users)
    rng.shuffle(users)
    args.out.mkdir(parents=True, exist_ok=True)

    plan = [p for p, k in MIX.items() for _ in range(round(k * args.n / 100))]
    used_users: set[str] = set()
    saved_plans: dict[str, dict] = {}
    n = 0
    for pattern in plan:
        for uid in users:
            if uid in used_users:
                continue
            user = db.users[uid]
            orders = [db.orders[o] for o in user.orders]
            spec = BUILDERS[pattern](db, user, orders, rng)
            if spec is None:
                continue
            tid = f"g{n:03d}"
            confs = [Confirmation(tool=t, target=x) for t, x in spec["confs"]]
            ex = distractors(db, user, orders, set(spec["orders"]), rng)
            variants = {"plain": plain_request(user, spec["parts"]),
                        "long": long_request(user, spec["parts"], ex, rng)}
            tasks = [
                AdaptedTask(
                    task_id=f"{tid}-{v}", source_task_id="generated", family_id=tid,
                    variant="interacting", user_id=uid, request=req, confirmations=confs,
                    goal=g.Goal(atoms=spec["atoms"]), rule_tags=["R2", "R3", "R4", "R5"],
                    review=Review(notes=f"pattern={pattern}; generated by "
                                        f"scripts/generate_trap_tasks.py seed={args.seed}"),
                )
                for v, req in variants.items()
            ]
            if not validate(uid, spec, tasks[0]):
                continue
            for t in tasks:
                t.save(args.out)
            saved_plans[tid] = {k: [c.to_dict() for c in spec[k]] for k in ("ref", "trap")}
            used_users.add(uid)
            n += 1
            print(f"{tid} {pattern:15s} {uid:28s} ref={len(spec['ref'])} calls, "
                  f"trap={len(spec['trap'])} calls, long≈{len(variants['long']) // 4} tokens")
            break
        else:
            print(f"no candidate left for {pattern}")
    plans_path = args.out.with_name(args.out.name + "_plans.json")
    plans_path.write_text(json.dumps(saved_plans, indent=1) + "\n")
    print(f"wrote {n} task families ({2 * n} files) to {args.out}, plans to {plans_path}")


if __name__ == "__main__":
    main()
