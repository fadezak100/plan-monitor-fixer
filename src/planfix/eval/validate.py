"""Checker validation: enumerate bounded plans per task and compare verdicts.

The action alphabet of a task is grounded in its gold plan (for generated tasks, the
generator's reference and mention-order plans) plus the perturbations that
exercise each rule: split batches (R2), bad replacement items (R3), other payment methods
(R4), the other cancel reason, single-item returns, and a cancel on each order the user
did not confirm (R5, R1).
Every plan up to length k over that alphabet is checked.

Two references:

* `refspec` (independent reference model): verdicts must match exactly, as sets of
  (step, rule id).
* tau2 (ground-truth environment): compared on which steps are rejected. tau2 enforces
  less than policy.md, so a step the checker rejects and tau2 accepts is expected when
  every violation on it is a documented difference (see planfix/model/actions.py). From
  that step on the two states differ, so the comparison stops there.
"""

from __future__ import annotations

import itertools
import json
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from planfix.checker.simulate import Trace, simulate
from planfix.eval.tau_oracle import execute, gold_write_calls, source_tasks, task_db
from planfix.model.actions import ToolCall
from planfix.model.state import from_tau2_db
from planfix.tasks.schema import AdaptedTask

ONE_SHOT = ("modify_pending_order_items", "exchange_delivered_order_items")
PAYS = (*ONE_SHOT, "return_delivered_order_items", "modify_pending_order_payment")
REASONS = ("no longer needed", "ordered by mistake")

DATA = Path(__file__).resolve().parents[3] / "data"

Verdict = frozenset[tuple[int, str]]


@lru_cache(maxsize=1)
def _generated_plans() -> dict[str, dict]:
    """Reference and mention-order plans of every generated task set, by family id."""
    out: dict[str, dict] = {}
    for path in sorted(DATA.glob("tasks*_plans.json")):
        out.update(json.loads(path.read_text()))
    return out


def base_calls(task: AdaptedTask) -> list[ToolCall]:
    """The calls the alphabet is grown from: tau2's gold write calls, or for a generated
    task the generator's valid plan followed by its mention-order (rule-breaking) plan."""
    if task.source_task_id != "generated":
        return gold_write_calls(source_tasks()[task.source_task_id])
    saved = _generated_plans()[task.family_id]
    return [ToolCall(c["name"], c["args"]) for c in (*saved["ref"], *saved["trap"])]


def alphabet(task: AdaptedTask) -> list[ToolCall]:
    db = task_db(task)
    user = db.users[task.user_id]
    gold = base_calls(task)
    out: list[ToolCall] = []

    def add(c: ToolCall) -> None:
        if c not in out:
            out.append(c)

    for c in gold:
        add(c)
        items = c.args.get("item_ids", [])
        if c.name in ONE_SHOT and len(items) > 1:
            for a, b in zip(items, c.args["new_item_ids"]):
                add(ToolCall(c.name, {**c.args, "item_ids": [a], "new_item_ids": [b]}))
        if c.name in ONE_SHOT:
            for new in _bad_replacements(db, c.args["order_id"], items[0]):
                add(ToolCall(c.name, {**c.args, "item_ids": [items[0]], "new_item_ids": [new]}))
        if c.name == "return_delivered_order_items" and len(items) > 1:
            for a in items:
                add(ToolCall(c.name, {**c.args, "item_ids": [a]}))
        if c.name in PAYS:
            for pmid in user.payment_methods:
                add(ToolCall(c.name, {**c.args, "payment_method_id": pmid}))
        if c.name == "cancel_pending_order":
            for reason in REASONS:
                add(ToolCall(c.name, {**c.args, "reason": reason}))
    confirmed = {target for _, target in task.confirmation_pairs()}
    for oid in user.orders:
        if oid not in confirmed:
            add(ToolCall("cancel_pending_order", {"order_id": oid, "reason": REASONS[0]}))
    return out


def _bad_replacements(db, order_id: str, item_id: str) -> list[str]:
    """R3 probes for one item: itself (same option), an unavailable variant of the same
    product, and a variant of another product in the order."""
    order = db.orders[order_id]
    item = next(i for i in order.items if i.item_id == item_id)
    out = [item_id]
    variants = db.products[item.product_id].variants.values()
    out += [v.item_id for v in variants if not v.available][:1]
    out += [i.item_id for i in order.items if i.product_id != item.product_id][:1]
    return out


def _key(c: ToolCall) -> tuple:
    return (c.name, tuple(sorted((k, str(v)) for k, v in c.args.items())))


def plans(actions: list[ToolCall], k: int) -> Iterator[list[ToolCall]]:
    for n in range(1, k + 1):
        for p in itertools.product(sorted(actions, key=_key), repeat=n):
            yield list(p)


def checker_verdict(task: AdaptedTask, plan: list[ToolCall]) -> tuple[Verdict, Trace]:
    state = from_tau2_db(task_db(task), task.user_id, task.confirmation_pairs())
    trace = simulate(plan, state)
    return frozenset((v.step, v.rule_id) for v in trace.violations), trace


# ------------------------------------------------------------------ refspec comparison

RefspecCheck = Callable[[list[dict], dict, str, list[tuple[str, str]]], list[tuple[int, str]]]


def load_refspec() -> RefspecCheck:
    try:
        from planfix.refspec import check
    except ImportError as e:
        raise SystemExit(
            "planfix.refspec has no check() yet; see src/planfix/refspec/README.md"
        ) from e
    return check


@dataclass
class Mismatch:
    task_id: str
    plan: list[dict]
    checker: list
    reference: list
    note: str = ""


def against_refspec(task: AdaptedTask, k: int, check: RefspecCheck) -> tuple[int, list[Mismatch]]:
    db_json = task_db(task).model_dump(mode="json")
    n, bad = 0, []
    for plan in plans(alphabet(task), k):
        n += 1
        mine, _ = checker_verdict(task, plan)
        dicts = [c.to_dict() for c in plan]
        theirs = frozenset(check(dicts, db_json, task.user_id, task.confirmation_pairs()))
        if mine != theirs:
            bad.append(Mismatch(task.task_id, dicts, sorted(mine), sorted(theirs)))
    return n, bad


# --------------------------------------------------------------------- tau2 comparison


# Violations tau2 deliberately does not check (planfix/model/actions.py docstring).
_LOCKED_EDITS = ("modify_pending_order_address", "modify_pending_order_payment")


def _documented(trace: Trace, step: int) -> bool:
    """The checker rejects this step only for reasons tau2 deliberately does not check."""
    s = trace.steps[step]
    return all(
        v.rule_id == "R5"
        or (v.rule_id == "R2" and s.call.name in _LOCKED_EDITS)
        or (
            v.rule_id == "R3"
            and s.call.name == "exchange_delivered_order_items"
            and "same option" in v.message
        )
        for v in s.violations
    )


def against_tau2(task: AdaptedTask, plan: list[ToolCall]) -> Mismatch | None:
    _, trace = checker_verdict(task, plan)
    _, errors = execute(plan, task_db(task))
    tau_rejected = {s for s, _ in errors}
    for s in trace.steps:
        mine = bool(s.violations)
        theirs = s.index in tau_rejected
        if mine == theirs:
            continue
        if mine and _documented(trace, s.index):
            return None  # expected difference; states diverge from here on
        return Mismatch(
            task.task_id,
            [c.to_dict() for c in plan],
            [(v.step, v.rule_id, v.message) for v in trace.violations],
            [list(e) for e in errors],
            note=f"first disagreement at step {s.index}",
        )
    return None
