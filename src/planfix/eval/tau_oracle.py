"""Bridge to the pinned tau2 Retail environment (ground-truth simulator).

Loads the DB and tasks, executes write calls against a fresh copy of the DB, and scores
a plan. A plan counts as a ground-truth success when tau2 runs every call without error
and the task's goal holds on tau2's resulting DB. We check the goal rather than comparing
DB hashes with the gold run: once goals leave out details the request does not state (a
payment method, a cancel reason), several end states are correct.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache

from tau2.domains.retail.data_model import RetailDB
from tau2.domains.retail.environment import get_tasks
from tau2.domains.retail.tools import RetailTools
from tau2.domains.retail.utils import RETAIL_DB_PATH

from planfix.model.actions import ACTIONS, ToolCall
from planfix.model.state import from_tau2_db


@lru_cache(maxsize=1)
def _base_db() -> RetailDB:
    return RetailDB.load(RETAIL_DB_PATH)


def fresh_db() -> RetailDB:
    return _base_db().model_copy(deep=True)


def task_db(task) -> RetailDB:
    """A fresh DB with the task's starting-state changes applied (gift card balances)."""
    db = fresh_db()
    for pmid, balance in getattr(task, "gift_card_balances", {}).items():
        db.users[task.user_id].payment_methods[pmid].balance = balance
    return db


@lru_cache(maxsize=1)
def source_tasks() -> dict[str, object]:
    return {t.id: t for t in get_tasks(None)}


def gold_calls(task) -> list[ToolCall]:
    """All gold actions of a tau2 task (reads included), in order."""
    return [ToolCall(a.name, dict(a.arguments)) for a in task.evaluation_criteria.actions or []]


def gold_write_calls(task) -> list[ToolCall]:
    return [c for c in gold_calls(task) if c.name in ACTIONS]


def execute(
    calls: list[ToolCall], db: RetailDB | None = None
) -> tuple[RetailDB, list[tuple[int, str]]]:
    """Run calls against tau2's tools. Returns the final DB and (step, error) per failed call."""
    db = db if db is not None else fresh_db()
    tools = RetailTools(db)
    errors = []
    for i, call in enumerate(calls):
        try:
            getattr(tools, call.name)(**call.args)
        except (ValueError, TypeError, KeyError) as e:  # tau2 signals rule failures with ValueError
            errors.append((i, str(e)))
    return db, errors


@dataclass
class OracleResult:
    errors: list[tuple[int, str]]  # (step, error) for each call tau2 rejected
    unmet_goal: list[str]

    @property
    def success(self) -> bool:
        return not self.errors and not self.unmet_goal


def score(task, calls: list[ToolCall]) -> OracleResult:
    """Run `calls` in tau2 and check the task's goal on the resulting DB."""
    db, errors = execute(calls, task_db(task))
    initial = from_tau2_db(task_db(task), task.user_id)
    return OracleResult(errors, task.goal.evaluate(initial, from_tau2_db(db, task.user_id)))
