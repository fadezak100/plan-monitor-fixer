"""Initial-plan generation: build the prompt for a task and ask the model for a Plan."""

from __future__ import annotations

import json
from pathlib import Path

from tau2.domains.retail.utils import RETAIL_POLICY_PATH

from planfix.agent.llm import LLM, Usage
from planfix.agent.plan_schema import Plan
from planfix.tasks.schema import AdaptedTask

PROMPTS = Path(__file__).parent / "prompts"


def render_context(db, user_id: str) -> dict:
    """What the read-only tools would have returned: profile, orders, their products."""
    user = db.users[user_id]
    orders = [db.orders[oid] for oid in user.orders]
    product_ids = sorted({i.product_id for o in orders for i in o.items})
    return {
        "user": user.model_dump(mode="json", exclude={"orders"}),
        "orders": [o.model_dump(mode="json", exclude_none=True) for o in orders],
        "products": [db.products[pid].model_dump(mode="json") for pid in product_ids],
    }


def system_prompt() -> str:
    template = (PROMPTS / "planner_system.md").read_text()
    return template.replace("{policy}", Path(RETAIL_POLICY_PATH).read_text().strip())


def user_prompt(task: AdaptedTask, db) -> str:
    confirmations = "\n".join(f"- {c.tool} on {c.target}" for c in task.confirmations)
    return (
        (PROMPTS / "planner_user.md")
        .read_text()
        .replace("{request}", task.request)
        .replace("{user_id}", task.user_id)
        .replace("{confirmations}", confirmations or "- (none)")
        .replace("{context}", json.dumps(render_context(db, task.user_id), indent=1))
    )


def plan(llm: LLM, task: AdaptedTask, db, run: int) -> tuple[Plan, Usage, list[dict]]:
    """Returns the plan, its token usage, and the messages (repair rounds extend them)."""
    messages = [{"role": "user", "content": user_prompt(task, db)}]
    result, usage = llm.parse(
        system_prompt(), messages, Plan, tag={"stage": "plan", "task_id": task.task_id, "run": run}
    )
    return result, usage, messages
