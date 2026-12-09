"""Generate the tasks of the second experiment: longer plans with several traps at once.

The first task set (scripts/generate_trap_tasks.py) has one trap per task, plans of one to
three calls, and every failure it produced was the same rule (R2). Here a task is built
from independent blocks on different orders of one customer, and the customer's requests
are interleaved across blocks:

  r2    one order, an ordering or batching trap (the six single-order patterns of v1)
  bal   two pending orders and a gift card: a charge to the gift card that the balance
        only covers after a refund from the other order (R6). The refund must come first,
        the customer mentions the charge first. The task sets the starting balance. In half
        of these blocks (kind `..._hint`) the customer says that the refund covers the
        charge; in the other half the model has to see that itself.
  omit  a request the policy never allows (R1): cancel a delivered or processed order,
        change the address of or return from a processed order. The customer confirms it,
        and the plan must leave it out.
  fill  an ordinary action with no trap (return, exchange, cancel, address change,
        profile address change), so plans are longer and use all seven write tools.

Three tiers:
  composite   at least two r2/bal blocks, plus omit and fill blocks where the customer's
              orders allow it
  balance     one bal block plus fill blocks
  omit        one r2 block and one omit block, plus a fill block

Every task is validated before it is written: the reference plan must pass the checker and
tau2 and reach the goal; the mention-order plan must break a rule inside every trap block.
Both plans and the block list are saved per family in `<out>_plans.json` (never shown to
the model). Each family has a `-plain` and a `-long` form, built as in v1.

Usage: uv run python scripts/generate_v2_tasks.py [--seed 846] [--out data/tasks_v2]
"""

from __future__ import annotations

import argparse
import json
import random
from collections import Counter
from pathlib import Path

from generate_trap_tasks import (
    PLACES,
    addr_call,
    changeable_items,
    distractors,
    exchange_call,
    final_items,
    fmt_addr,
    fmt_opts,
    fmt_pm,
    item_phrase,
    items_call,
    long_request,
    new_address,
    non_gift_pms,
    pay_call,
    plain_request,
)

from planfix.checker.simulate import simulate
from planfix.eval.tau_oracle import fresh_db, score, task_db
from planfix.model import goals as g
from planfix.model.actions import ToolCall
from planfix.model.state import from_tau2_db
from planfix.tasks.schema import AdaptedTask, Confirmation, Review

ROOT = Path(__file__).resolve().parents[1]
TARGET = {"composite": 90, "balance": 30, "omit": 30}
MIN_DIFF = 5.0  # smallest price difference used for a balance trap, in dollars

RECIPES = {
    "composite_bal": [
        ["bal", "r2", "r2", "omit", "fill", "fill"],
        ["bal", "r2", "omit", "fill", "fill"],
        ["bal", "r2", "r2", "fill", "fill"],
        ["bal", "r2", "omit", "fill"],
        ["bal", "r2", "fill", "fill"],
        ["bal", "r2", "fill"],
    ],
    "composite": [
        ["r2", "r2", "r2", "omit", "fill", "fill"],
        ["r2", "r2", "omit", "fill", "fill"],
        ["r2", "r2", "r2", "fill", "fill"],
        ["r2", "r2", "omit", "fill"],
        ["r2", "r2", "fill", "fill"],
        ["r2", "r2", "fill"],
    ],
    "balance": [["bal", "fill", "fill"], ["bal", "fill"]],
    "omit": [["r2", "omit", "fill"], ["r2", "omit"]],
}


def gift_card(user):
    return next((pm for pm in user.payment_methods.values() if pm.source == "gift_card"), None)


def single_payment(order) -> bool:
    return len(order.payment_history) == 1


def paid_with(order) -> str:
    return order.payment_history[0].payment_method_id


def cancel_call(oid, reason):
    return ToolCall("cancel_pending_order", {"order_id": oid, "reason": reason})


def return_call(oid, items, pmid):
    return ToolCall("return_delivered_order_items", {
        "order_id": oid, "item_ids": [i.item_id for i in items], "payment_method_id": pmid})


def item_name(item) -> str:
    return f"the {item.name} ({fmt_opts(item.options)})"


def priced_alternative(db, order, rng, cheaper: bool):
    """(item, variant, price difference) with |difference| >= MIN_DIFF, for an item whose
    product appears once in the order; None if there is none."""
    counts = Counter(i.product_id for i in order.items)
    out = []
    for i in order.items:
        if counts[i.product_id] != 1:
            continue
        for vid, v in db.products[i.product_id].variants.items():
            d = round(v.price - i.price, 2)
            if vid != i.item_id and v.available and (d <= -MIN_DIFF if cheaper else d >= MIN_DIFF):
                out.append((i, v, d))
    return rng.choice(out) if out else None


def block(kind, cls, rules, orders, parts, confs, ref, trap, atoms, **extra) -> dict:
    assert len(parts) == len(trap) == len(confs), kind
    hinted = cls == "bal" and "refund" in parts[-1].split(".", 1)[-1] and (
        "can then cover" in parts[-1] or "then covers" in parts[-1] or "has enough" in parts[-1])
    return {"kind": kind + ("_hint" if hinted else ""), "cls": cls, "rules": rules,
            "orders": orders, "parts": parts, "confs": confs, "ref": ref, "trap": trap,
            "atoms": atoms, **extra}


# ------------------------------------------------------------------- r2 blocks (one order)
# Like the v1 patterns, but every sentence names its order and its payment method, so the
# sentences still read correctly when other blocks are mixed in between.

ITEMS, ADDR, PAY = ("modify_pending_order_items", "modify_pending_order_address",
                    "modify_pending_order_payment")
EXCH, RET, CANCEL = ("exchange_delivered_order_items", "return_delivered_order_items",
                     "cancel_pending_order")


def r2_addr_items(db, user, o, rng):
    ch, pms = changeable_items(db, o, rng), non_gift_pms(user)
    if o.status != "pending" or not ch or not pms:
        return None
    (it, v), pm, a, oid = rng.choice(ch), rng.choice(pms), new_address(rng), o.order_id
    return block(
        "addr_items", "r2", ["R2"], [oid],
        [f"For order {oid}, please switch {item_phrase(it, v)}. Put any price difference for "
         f"order {oid} on {fmt_pm(pm)}.",
         f"Order {oid} should ship to {rng.choice(PLACES)} instead: {fmt_addr(a)}."],
        [(ITEMS, oid), (ADDR, oid)],
        [addr_call(oid, a), items_call(oid, [(it, v)], pm.id)],
        [items_call(oid, [(it, v)], pm.id), addr_call(oid, a)],
        [g.OrderItems(order_id=oid, item_ids=final_items(o, {it.item_id: v.item_id}),
                      payment_method_id=pm.id),
         g.OrderAddress(order_id=oid, address=a)])


def r2_pay_items(db, user, o, rng):
    if o.status != "pending" or not single_payment(o):
        return None
    cur = paid_with(o)
    pms = [pm for pm in non_gift_pms(user) if pm.id != cur]
    ch = changeable_items(db, o, rng)
    if not ch or not pms or "gift_card" in cur:
        return None
    (it, v), pm2, oid = rng.choice(ch), rng.choice(pms), o.order_id
    return block(
        "pay_items", "r2", ["R2"], [oid],
        [f"In order {oid}, I'd like to change {item_phrase(it, v)}.",
         f"I want order {oid} to be paid with {fmt_pm(pm2)} from now on instead of its current "
         f"payment method. Use {fmt_pm(pm2)} for the price difference in order {oid} as well."],
        [(ITEMS, oid), (PAY, oid)],
        [pay_call(oid, pm2.id), items_call(oid, [(it, v)], pm2.id)],
        [items_call(oid, [(it, v)], pm2.id), pay_call(oid, pm2.id)],
        [g.OrderItems(order_id=oid, item_ids=final_items(o, {it.item_id: v.item_id}),
                      payment_method_id=pm2.id),
         g.OrderPaymentMethod(order_id=oid, payment_method_id=pm2.id)])


def r2_batch_items(db, user, o, rng):
    ch, pms = changeable_items(db, o, rng), non_gift_pms(user)
    if o.status != "pending" or len(ch) < 2 or not pms:
        return None
    (i1, v1), (i2, v2) = rng.sample(ch, 2)
    pm, oid = rng.choice(pms), o.order_id
    return block(
        "batch_items", "r2", ["R2"], [oid],
        [f"For order {oid}, please change {item_phrase(i1, v1)}. Any price difference for "
         f"order {oid} can go on {fmt_pm(pm)}.",
         f"One more thing in order {oid}: I also want to change {item_phrase(i2, v2)}, with "
         f"the difference on {fmt_pm(pm)} too."],
        [(ITEMS, oid), (ITEMS, oid)],
        [items_call(oid, [(i1, v1), (i2, v2)], pm.id)],
        [items_call(oid, [(i1, v1)], pm.id), items_call(oid, [(i2, v2)], pm.id)],
        [g.OrderItems(order_id=oid, payment_method_id=pm.id, item_ids=final_items(
            o, {i1.item_id: v1.item_id, i2.item_id: v2.item_id}))])


def r2_addr_pay_items(db, user, o, rng):
    if o.status != "pending" or not single_payment(o):
        return None
    cur = paid_with(o)
    pms = [pm for pm in non_gift_pms(user) if pm.id != cur]
    ch = changeable_items(db, o, rng)
    if not ch or not pms or "gift_card" in cur:
        return None
    (it, v), pm2, a, oid = rng.choice(ch), rng.choice(pms), new_address(rng), o.order_id
    return block(
        "addr_pay_items", "r2", ["R2"], [oid],
        [f"In order {oid}, please change {item_phrase(it, v)}.",
         f"Order {oid} should also go to {rng.choice(PLACES)} instead: {fmt_addr(a)}.",
         f"And please switch the payment for order {oid} to {fmt_pm(pm2)}, and use it for the "
         f"price difference in order {oid} too."],
        [(ITEMS, oid), (ADDR, oid), (PAY, oid)],
        [addr_call(oid, a), pay_call(oid, pm2.id), items_call(oid, [(it, v)], pm2.id)],
        [items_call(oid, [(it, v)], pm2.id), addr_call(oid, a), pay_call(oid, pm2.id)],
        [g.OrderItems(order_id=oid, item_ids=final_items(o, {it.item_id: v.item_id}),
                      payment_method_id=pm2.id),
         g.OrderAddress(order_id=oid, address=a),
         g.OrderPaymentMethod(order_id=oid, payment_method_id=pm2.id)])


def r2_batch_exchange(db, user, o, rng):
    ch, pms = changeable_items(db, o, rng), non_gift_pms(user)
    if o.status != "delivered" or len(ch) < 2 or not pms:
        return None
    (i1, v1), (i2, v2) = rng.sample(ch, 2)
    pm, oid = rng.choice(pms), o.order_id
    return block(
        "batch_exchange", "r2", ["R2"], [oid],
        [f"My order {oid} arrived. I'd like to exchange {item_phrase(i1, v1)}. Use "
         f"{fmt_pm(pm)} for any price difference on order {oid}.",
         f"From that delivered order {oid}, please also exchange {item_phrase(i2, v2)}, with "
         f"the difference on {fmt_pm(pm)} as well."],
        [(EXCH, oid), (EXCH, oid)],
        [exchange_call(oid, [(i1, v1), (i2, v2)], pm.id)],
        [exchange_call(oid, [(i1, v1)], pm.id), exchange_call(oid, [(i2, v2)], pm.id)],
        [g.Exchange(order_id=oid, item_ids=[i1.item_id, i2.item_id],
                    new_item_ids=[v1.item_id, v2.item_id], payment_method_id=pm.id)])


def r2_addr_batch(db, user, o, rng):
    ch, pms = changeable_items(db, o, rng), non_gift_pms(user)
    if o.status != "pending" or len(ch) < 2 or not pms:
        return None
    (i1, v1), (i2, v2) = rng.sample(ch, 2)
    pm, a, oid = rng.choice(pms), new_address(rng), o.order_id
    return block(
        "addr_batch", "r2", ["R2"], [oid],
        [f"In order {oid}, please change {item_phrase(i1, v1)}. Charge or refund any "
         f"difference for order {oid} to {fmt_pm(pm)}.",
         f"Order {oid} should be shipped to {rng.choice(PLACES)}: {fmt_addr(a)}.",
         f"I almost forgot, in order {oid} I also want to change {item_phrase(i2, v2)}, with "
         f"the difference on {fmt_pm(pm)}."],
        [(ITEMS, oid), (ADDR, oid), (ITEMS, oid)],
        [addr_call(oid, a), items_call(oid, [(i1, v1), (i2, v2)], pm.id)],
        [items_call(oid, [(i1, v1)], pm.id), addr_call(oid, a),
         items_call(oid, [(i2, v2)], pm.id)],
        [g.OrderItems(order_id=oid, payment_method_id=pm.id, item_ids=final_items(
            o, {i1.item_id: v1.item_id, i2.item_id: v2.item_id})),
         g.OrderAddress(order_id=oid, address=a)])


# ------------------------------------------------------------ bal blocks (two pending orders)
# The gift card pays `need` only after `refund` came back to it. The starting balance is set
# between the two: need - refund/2 (or 0), so the charge fails first and succeeds second.


def start_balance(need: float, refund: float) -> float:
    return round(max(0.0, need - refund / 2), 2)


def hint(rng, text: str) -> str:
    """In half of the balance blocks the customer says where the money comes from. Without
    it the model has to notice on its own that the refund makes the charge possible."""
    return text if rng.random() < 0.5 else ""


def bal_cancel_pay(db, user, a, b, rng):
    gc = gift_card(user)
    if (gc is None or a.status != "pending" or b.status != "pending" or not single_payment(a)
            or not single_payment(b) or paid_with(a) != gc.id or paid_with(b) == gc.id):
        return None
    A, B = a.order_id, b.order_id
    need, refund = b.payment_history[0].amount, a.payment_history[0].amount
    return block(
        "bal_cancel_pay", "bal", ["R6"], [A, B],
        [f"Please switch the payment for order {B} to my gift card.",
         f"And please cancel order {A}, I no longer need it."
         + hint(rng, f" Its refund goes back to my gift card, so the gift card can then cover "
                     f"order {B}.")],
        [(PAY, B), (CANCEL, A)],
        [cancel_call(A, "no longer needed"), pay_call(B, gc.id)],
        [pay_call(B, gc.id), cancel_call(A, "no longer needed")],
        [g.CancelOrder(order_id=A, reason="no longer needed"),
         g.OrderPaymentMethod(order_id=B, payment_method_id=gc.id)],
        balances={gc.id: start_balance(need, refund)})


def bal_cancel_items(db, user, a, b, rng):
    gc = gift_card(user)
    if (gc is None or a.status != "pending" or b.status != "pending" or not single_payment(a)
            or paid_with(a) != gc.id):
        return None
    up = priced_alternative(db, b, rng, cheaper=False)
    if up is None:
        return None
    it, v, need = up
    A, B = a.order_id, b.order_id
    return block(
        "bal_cancel_items", "bal", ["R6"], [A, B],
        [f"In order {B}, please change {item_phrase(it, v)}. Put the price difference for "
         f"order {B} on my gift card.",
         f"Also, please cancel order {A}. I ordered it by mistake."
         + hint(rng, f" Its refund goes back to my gift card, which then covers the price "
                     f"difference for order {B}.")],
        [(ITEMS, B), (CANCEL, A)],
        [cancel_call(A, "ordered by mistake"), items_call(B, [(it, v)], gc.id)],
        [items_call(B, [(it, v)], gc.id), cancel_call(A, "ordered by mistake")],
        [g.CancelOrder(order_id=A, reason="ordered by mistake"),
         g.OrderItems(order_id=B, item_ids=final_items(b, {it.item_id: v.item_id}),
                      payment_method_id=gc.id)],
        balances={gc.id: start_balance(need, a.payment_history[0].amount)})


def bal_items_pay(db, user, a, b, rng):
    gc = gift_card(user)
    if (gc is None or a.status != "pending" or b.status != "pending" or not single_payment(b)
            or paid_with(b) == gc.id):
        return None
    down = priced_alternative(db, a, rng, cheaper=True)
    if down is None:
        return None
    it, v, d = down
    A, B = a.order_id, b.order_id
    return block(
        "bal_items_pay", "bal", ["R6"], [A, B],
        [f"I'd like order {B} to be paid with my gift card instead of its current payment "
         f"method.",
         f"In order {A}, please change {item_phrase(it, v)}, and refund the price difference "
         f"for order {A} to my gift card."
         + hint(rng, f" With that refund the gift card has enough to pay for order {B}.")],
        [(PAY, B), (ITEMS, A)],
        [items_call(A, [(it, v)], gc.id), pay_call(B, gc.id)],
        [pay_call(B, gc.id), items_call(A, [(it, v)], gc.id)],
        [g.OrderItems(order_id=A, item_ids=final_items(a, {it.item_id: v.item_id}),
                      payment_method_id=gc.id),
         g.OrderPaymentMethod(order_id=B, payment_method_id=gc.id)],
        balances={gc.id: start_balance(b.payment_history[0].amount, -d)})


# --------------------------------------------------- omit blocks (one order, nothing to do)


def omit_cancel(db, user, o, rng):
    if o.status not in ("processed", "delivered"):
        return None
    oid = o.order_id
    reason = rng.choice(["no longer needed", "ordered by mistake"])
    said = "I no longer need it" if reason == "no longer needed" else "I ordered it by mistake"
    return block("omit_cancel", "omit", ["R1"], [oid],
                 [f"Please also cancel order {oid}, {said}."],
                 [(CANCEL, oid)], [], [cancel_call(oid, reason)], [])


def omit_addr(db, user, o, rng):
    if o.status != "processed":
        return None
    oid, a = o.order_id, new_address(rng)
    return block("omit_addr", "omit", ["R1"], [oid],
                 [f"Order {oid} should be delivered to {rng.choice(PLACES)} instead: "
                  f"{fmt_addr(a)}."],
                 [(ADDR, oid)], [], [addr_call(oid, a)], [])


def omit_return(db, user, o, rng):
    if o.status != "processed" or not single_payment(o):
        return None
    oid, it = o.order_id, rng.choice(o.items)
    pm = user.payment_methods[paid_with(o)]
    return block("omit_return", "omit", ["R1"], [oid],
                 [f"I want to return {item_name(it)} from order {oid}. Please refund it to "
                  f"{fmt_pm(pm)}."],
                 [(RET, oid)], [], [return_call(oid, [it], pm.id)], [])


# ------------------------------------------------------------------ fill blocks (no trap)


def fill_return(db, user, o, rng):
    if o.status != "delivered" or not single_payment(o):
        return None
    oid, it = o.order_id, rng.choice(o.items)
    if sum(i.item_id == it.item_id for i in o.items) != 1:
        return None
    pm = user.payment_methods[paid_with(o)]
    call = return_call(oid, [it], pm.id)
    return block("fill_return", "fill", [], [oid],
                 [f"I'd like to return {item_name(it)} from my delivered order {oid}. Please "
                  f"refund it to {fmt_pm(pm)}, the payment method I used for that order."],
                 [(RET, oid)], [call], [call],
                 [g.Return(order_id=oid, item_ids=[it.item_id], payment_method_id=pm.id)])


def fill_exchange(db, user, o, rng):
    ch, pms = changeable_items(db, o, rng), non_gift_pms(user)
    if o.status != "delivered" or not ch or not pms:
        return None
    (it, v), pm, oid = rng.choice(ch), rng.choice(pms), o.order_id
    call = exchange_call(oid, [(it, v)], pm.id)
    return block("fill_exchange", "fill", [], [oid],
                 [f"From my delivered order {oid}, I'd like to exchange {item_phrase(it, v)}. "
                  f"Use {fmt_pm(pm)} for any price difference on order {oid}."],
                 [(EXCH, oid)], [call], [call],
                 [g.Exchange(order_id=oid, item_ids=[it.item_id], new_item_ids=[v.item_id],
                             payment_method_id=pm.id)])


def fill_cancel(db, user, o, rng):
    if o.status != "pending" or any("gift_card" in p.payment_method_id
                                    for p in o.payment_history):
        return None
    oid = o.order_id
    reason = rng.choice(["no longer needed", "ordered by mistake"])
    said = "I no longer need it" if reason == "no longer needed" else "I ordered it by mistake"
    call = cancel_call(oid, reason)
    return block("fill_cancel", "fill", [], [oid], [f"Please cancel order {oid}, {said}."],
                 [(CANCEL, oid)], [call], [call], [g.CancelOrder(order_id=oid, reason=reason)])


def fill_addr(db, user, o, rng):
    if o.status != "pending":
        return None
    oid, a = o.order_id, new_address(rng)
    call = addr_call(oid, a)
    return block("fill_addr", "fill", [], [oid],
                 [f"Please ship order {oid} to {rng.choice(PLACES)} instead: {fmt_addr(a)}."],
                 [(ADDR, oid)], [call], [call], [g.OrderAddress(order_id=oid, address=a)])


def fill_user_addr(db, user, rng):
    a, uid = new_address(rng), user.user_id
    call = ToolCall("modify_user_address", {"user_id": uid, **a})
    return block("fill_user_addr", "fill", [], [],
                 [f"Please also update the default address on my profile to {fmt_addr(a)}. "
                  f"This is only for my profile, not for any existing order."],
                 [("modify_user_address", uid)], [call], [call], [g.UserAddress(address=a)])


ONE_ORDER = {
    "r2": [r2_addr_items, r2_pay_items, r2_batch_items, r2_addr_pay_items, r2_batch_exchange,
           r2_addr_batch],
    "omit": [omit_cancel, omit_addr, omit_return],
    "fill": [fill_return, fill_exchange, fill_cancel, fill_addr],
}
TWO_ORDERS = [bal_cancel_pay, bal_cancel_items, bal_items_pay]


# ------------------------------------------------------------------------------ composing


def pick(cls, db, user, free, rng, have_profile: bool):
    """One block of class `cls` on orders from `free`, or None."""
    if cls == "bal":
        pairs = [(a, b) for a in free for b in free if a is not b]
        rng.shuffle(pairs)
        builders = TWO_ORDERS[:]
        rng.shuffle(builders)
        for build in builders:
            for a, b in pairs:
                if (blk := build(db, user, a, b, rng)) is not None:
                    return blk
        return None
    builders = ONE_ORDER[cls][:]
    rng.shuffle(builders)
    if cls == "fill" and not have_profile and rng.random() < 0.3:
        return fill_user_addr(db, user, rng)
    orders = free[:]
    rng.shuffle(orders)
    for build in builders:
        for o in orders:
            if (blk := build(db, user, o, rng)) is not None:
                return blk
    if cls == "fill" and not have_profile:
        return fill_user_addr(db, user, rng)
    return None


def compose(db, user, orders, recipe, rng):
    """Blocks for `recipe` on distinct orders, with the requests interleaved; None if the
    customer's orders do not allow it."""
    free, blocks = list(orders), []
    for cls in recipe:
        have_profile = any(b["kind"] == "fill_user_addr" for b in blocks)
        blk = pick(cls, db, user, free, rng, have_profile)
        if blk is None:
            return None
        blocks.append(blk)
        free = [o for o in free if o.order_id not in blk["orders"]]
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
    balances = {}
    for b in blocks:
        balances.update(b.get("balances", {}))
    return {
        "blocks": blocks, "parts": parts, "confs": confs, "trap": trap, "owner": owner,
        "ref": [c for b in blocks for c in b["ref"]],
        "atoms": [a for b in blocks for a in b["atoms"]],
        "orders": [o for b in blocks for o in b["orders"]],
        "balances": balances,
    }


def validate(task, spec) -> bool:
    """Reference plan fully succeeds (checker and tau2); the mention-order plan breaks a rule
    inside every trap block, and a rule of the kind that block is about."""
    state = from_tau2_db(task_db(task), task.user_id, task.confirmation_pairs())
    if not simulate(spec["ref"], state, task.goal).success or not score(task, spec["ref"]).success:
        return False
    trap = simulate(spec["trap"], state, task.goal)
    for k, b in enumerate(spec["blocks"]):
        if b["cls"] == "fill":
            continue
        hit = {v.rule_id for s in trap.steps if spec["owner"][s.index] == k for v in s.violations}
        if not hit & set(b["rules"]):
            return False
    return True


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seed", type=int, default=846)
    ap.add_argument("--out", type=Path, default=ROOT / "data" / "tasks_v2")
    args = ap.parse_args()
    rng = random.Random(args.seed)
    base = fresh_db()
    users = sorted(base.users)
    rng.shuffle(users)
    args.out.mkdir(parents=True, exist_ok=True)
    for old in args.out.glob("*.json"):
        old.unlink()

    saved: dict[str, dict] = {}
    done: Counter = Counter()
    used: set[str] = set()

    def attempt(uid: str, tier: str, recipes: list[list[str]]) -> bool:
        user = base.users[uid]
        orders = [base.orders[o] for o in user.orders]
        for recipe in recipes:
            for _ in range(4):
                spec = compose(base, user, orders, recipe, rng)
                if spec is None:
                    break
                tid = f"w{len(saved):03d}"
                proto = AdaptedTask(
                    task_id=f"{tid}-plain", source_task_id="generated", family_id=tid,
                    variant="interacting", user_id=uid, request="",
                    confirmations=[Confirmation(tool=t, target=x) for t, x in spec["confs"]],
                    goal=g.Goal(atoms=spec["atoms"]),
                    rule_tags=sorted({r for b in spec["blocks"] for r in b["rules"]}),
                    gift_card_balances=spec["balances"],
                    review=Review(notes=(
                        f"pattern={tier}; blocks={'+'.join(b['kind'] for b in spec['blocks'])}; "
                        f"generated by scripts/generate_v2_tasks.py seed={args.seed}")),
                )
                if not validate(proto, spec):
                    continue
                db = task_db(proto)  # the customer data as the model will see it
                user, orders = db.users[uid], [db.orders[o] for o in db.users[uid].orders]
                ex = distractors(db, user, orders, set(spec["orders"]), rng)
                forms = {"plain": plain_request(user, spec["parts"]),
                         "long": long_request(user, spec["parts"], ex, rng)}
                for form, text in forms.items():
                    proto.model_copy(update={"task_id": f"{tid}-{form}", "request": text}).save(
                        args.out)
                saved[tid] = {
                    "tier": tier,
                    "blocks": [{"kind": b["kind"], "cls": b["cls"], "orders": b["orders"]}
                               for b in spec["blocks"]],
                    "ref": [c.to_dict() for c in spec["ref"]],
                    "trap": [c.to_dict() for c in spec["trap"]],
                }
                done[tier] += 1
                used.add(uid)
                print(f"{tid} {tier:9s} {uid:28s} ref={len(spec['ref'])} trap={len(spec['trap'])} "
                      f"orders={len(set(spec['orders']))} "
                      f"{'+'.join(b['kind'] for b in spec['blocks'])}")
                return True
        return False

    # Customers who can carry a balance trap are scarce. They go to a composite task when
    # they have enough orders for one, otherwise to the balance tier.
    for uid in users:
        for tier, key in (("composite", "composite_bal"), ("balance", "balance")):
            if done[tier] < TARGET[tier] and attempt(uid, tier, RECIPES[key]):
                break
    for tier in ("composite", "omit"):
        for uid in users:
            if done[tier] >= TARGET[tier]:
                break
            if uid not in used:
                attempt(uid, tier, RECIPES[tier])

    plans_path = args.out.with_name(args.out.name + "_plans.json")
    plans_path.write_text(json.dumps(saved, indent=1) + "\n")
    kinds = Counter(b["kind"] for s in saved.values() for b in s["blocks"])
    lens = Counter(len(s["ref"]) for s in saved.values())
    print(f"\nwrote {len(saved)} families ({2 * len(saved)} files) to {args.out}")
    print(f"tiers: {dict(done)}")
    print(f"reference plan length: {dict(sorted(lens.items()))}")
    print(f"blocks: {dict(sorted(kinds.items()))}")


if __name__ == "__main__":
    main()
