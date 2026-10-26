"""Bridge to the pinned tau2 Retail environment (ground-truth simulator).

Week 1 scope: load the DB and tasks, and execute a list of write calls against a fresh
copy of the DB. Full scoring (DB-hash comparison with the gold run) lands in week 2.
"""

from __future__ import annotations

from functools import lru_cache

from tau2.domains.retail.data_model import RetailDB
from tau2.domains.retail.environment import get_tasks
from tau2.domains.retail.tools import RetailTools
from tau2.domains.retail.utils import RETAIL_DB_PATH

from planfix.model.actions import ACTIONS, ToolCall


@lru_cache(maxsize=1)
def _base_db() -> RetailDB:
    return RetailDB.load(RETAIL_DB_PATH)


def fresh_db() -> RetailDB:
    return _base_db().model_copy(deep=True)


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
