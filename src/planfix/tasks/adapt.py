"""Draft adapted tasks from tau2 Retail tasks.

Drafts are a starting point for manual encoding, not final tasks:

* `request` concatenates what the simulated user would disclose over the conversation.
* `user_id` is resolved by running the task's own identity lookup (name+zip or email),
  which only uses disclosed information.
* `goal` and `confirmations` are drafted from the gold run's end state. A human must check
  every atom against the request text and set review.status = "reviewed"; atoms the
  request does not justify must be removed or rewritten.
"""

from __future__ import annotations

from collections import Counter

from planfix.eval.tau_oracle import execute, fresh_db, gold_calls, gold_write_calls
from planfix.model import goals as g
from planfix.model.state import from_tau2_db
from planfix.tasks.schema import AdaptedTask, Confirmation

ORDER_TOOLS_WITH_ITEMS = ("modify_pending_order_items", "exchange_delivered_order_items")


def resolve_user(task) -> str:
    """The authenticated user. Uses the task's first successful identity lookup; tasks
    without one (ids 70+) disclose name+zip in known_info, so the owner of the orders the
    task acts on is the same user."""
    from tau2.domains.retail.tools import RetailTools

    tools = RetailTools(fresh_db())
    for c in gold_calls(task):
        if c.name.startswith("find_user_id"):
            try:
                return getattr(tools, c.name)(**c.args)
            except ValueError:
                continue  # e.g. the user first gives a wrong email
    db = fresh_db()
    owners = {
        db.orders[c.args["order_id"]].user_id
        for c in gold_write_calls(task)
        if "order_id" in c.args
    }
    owners |= {c.args["user_id"] for c in gold_write_calls(task) if "user_id" in c.args}
    if len(owners) != 1:
        raise ValueError(f"cannot resolve a single user for task {task.id}: {owners}")
    return owners.pop()


def request_text(task) -> str:
    ins = task.user_scenario.instructions
    parts = [ins.known_info, ins.reason_for_call, ins.task_instructions]
    return "\n\n".join(p.strip() for p in parts if p and p.strip())


def draft_goal(user_id: str, task) -> g.Goal:
    before = from_tau2_db(fresh_db(), user_id)
    after_db, errors = execute(gold_write_calls(task))
    if errors:
        raise ValueError(f"gold run of task {task.id} raised {errors}")
    after = from_tau2_db(after_db, user_id)
    atoms: list = []
    if after.user_address != before.user_address:
        atoms.append(g.UserAddress(address=after.user_address))
    for oid, o in after.orders.items():
        b = before.orders[oid]
        if o.status == "cancelled" and b.status != "cancelled":
            atoms.append(g.CancelOrder(order_id=oid, reason=o.cancel_reason))
            continue
        if o.status == "exchange requested" and b.status != o.status:
            atoms.append(
                g.Exchange(
                    order_id=oid,
                    item_ids=o.exchange_items,
                    new_item_ids=o.exchange_new_items,
                    payment_method_id=o.exchange_payment_method_id,
                )
            )
        if o.status == "return requested" and b.status != o.status:
            atoms.append(
                g.Return(
                    order_id=oid,
                    item_ids=o.return_items,
                    payment_method_id=o.return_payment_method_id,
                )
            )
        items_changed = Counter(i.item_id for i in o.items) != Counter(i.item_id for i in b.items)
        if items_changed:
            atoms.append(
                g.OrderItems(
                    order_id=oid,
                    item_ids=[i.item_id for i in o.items],
                    payment_method_id=o.payments[-1].payment_method_id,
                )
            )
        if o.address != b.address:
            atoms.append(g.OrderAddress(order_id=oid, address=o.address))
        if not items_changed and len(o.payments) != len(b.payments) and o.status == b.status:
            atoms.append(
                g.OrderPaymentMethod(
                    order_id=oid,
                    payment_method_id=[p for p in o.payments if p.transaction_type == "payment"][
                        -1
                    ].payment_method_id,
                )
            )
    return g.Goal(atoms=atoms)


def draft_confirmations(user_id: str, task) -> list[Confirmation]:
    out = []
    for c in gold_write_calls(task):
        target = c.args.get("order_id") or c.args.get("user_id") or user_id
        conf = Confirmation(tool=c.name, target=target)
        if conf not in out:
            out.append(conf)
    return out


def interaction_features(task) -> dict:
    """Signals that more than one rule constrains the plan (used to pick candidates)."""
    writes = gold_write_calls(task)
    per_order = Counter(c.args.get("order_id") for c in writes if "order_id" in c.args)
    max_items = max(
        (len(c.args.get("item_ids", [])) for c in writes if c.name in ORDER_TOOLS_WITH_ITEMS),
        default=0,
    )
    tools_per_order: dict[str, set[str]] = {}
    for c in writes:
        if "order_id" in c.args:
            tools_per_order.setdefault(c.args["order_id"], set()).add(c.name)
    return {
        "write_tools": sorted({c.name for c in writes}),
        "n_writes": len(writes),
        "n_orders": len(per_order),
        "max_items_one_shot": max_items,
        "multi_tool_same_order": any(len(t) > 1 for t in tools_per_order.values()),
        "uses_gift_card": any(
            "gift_card" in str(c.args.get("payment_method_id", "")) for c in writes
        ),
    }


def draft_rule_tags(task) -> list[str]:
    f = interaction_features(task)
    tools = set(f["write_tools"])
    tags = {"R5"}
    if tools - {"modify_user_address"}:
        tags.add("R1")
    if f["max_items_one_shot"] > 1 or f["multi_tool_same_order"]:
        tags.add("R2")
    if tools & set(ORDER_TOOLS_WITH_ITEMS):
        tags.add("R3")
    if tools & {
        *ORDER_TOOLS_WITH_ITEMS,
        "return_delivered_order_items",
        "modify_pending_order_payment",
    }:
        tags.add("R4")
    return sorted(tags)


def draft_task(task, variant: str = "single") -> AdaptedTask:
    user_id = resolve_user(task)
    return AdaptedTask(
        task_id=f"t{int(task.id):03d}",
        source_task_id=task.id,
        family_id=f"f{int(task.id):03d}",
        variant=variant,
        user_id=user_id,
        request=request_text(task),
        confirmations=draft_confirmations(user_id, task),
        goal=draft_goal(user_id, task),
        rule_tags=draft_rule_tags(task),
    )
