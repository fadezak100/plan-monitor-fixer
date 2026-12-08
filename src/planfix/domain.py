"""The domain a run works on: tau2 Retail (the default) or tau2 Airline.

Planning, checking, repair and scoring are the same code for both; what differs is
gathered here. `configs/*.yaml` selects a domain with a top-level `domain:` key, and the
scripts call `use()` before anything else.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Domain:
    name: str
    policy_name: str  # as feedback calls it: "store policy", "airline policy"
    plan_model: type
    load_tasks: Callable[[Path], list]
    task_db: Callable  # task -> the tau2 DB the task starts from
    state: Callable  # task -> model state at the start, with the confirmations
    score: Callable  # (task, calls) -> OracleResult from the tau2 run
    system_prompt: Callable[[], str]
    user_prompt: Callable  # (task, db) -> str
    applicable: Callable  # (task, state) -> confirmed pairs the plan can carry out
    missing: Callable  # (confirmed pairs, trace) -> pairs no step carried out
    warm_up: Callable[[], object]  # load the DB once, before threads start


def _retail() -> Domain:
    from planfix.agent import planner
    from planfix.agent.plan_schema import Plan
    from planfix.checker.coverage import applicable, missing_confirmed
    from planfix.eval import tau_oracle
    from planfix.model.state import from_tau2_db
    from planfix.tasks.schema import load_tasks

    return Domain(
        name="retail",
        policy_name="store policy",
        plan_model=Plan,
        load_tasks=load_tasks,
        task_db=tau_oracle.task_db,
        state=lambda t: from_tau2_db(tau_oracle.task_db(t), t.user_id, t.confirmation_pairs()),
        score=tau_oracle.score,
        system_prompt=planner.system_prompt,
        user_prompt=planner.user_prompt,
        applicable=lambda t, state: applicable(t.confirmation_pairs(), state),
        missing=lambda confirmed, trace: missing_confirmed(
            confirmed, [s.call for s in trace.steps]
        ),
        warm_up=tau_oracle.fresh_db,
    )


def _airline() -> Domain:
    from planfix.airline import model, oracle, planner
    from planfix.airline.plan_schema import AirlinePlan
    from planfix.airline.task import load_tasks

    return Domain(
        name="airline",
        policy_name="airline policy",
        plan_model=AirlinePlan,
        load_tasks=load_tasks,
        task_db=oracle.task_db,
        state=oracle.state_of,
        score=oracle.score,
        system_prompt=planner.system_prompt,
        user_prompt=planner.user_prompt,
        applicable=lambda t, state: model.applicable(t.confirmation_pairs(), state),
        missing=model.missing,
        warm_up=oracle.base_db,
    )


_BUILDERS = {"retail": _retail, "airline": _airline}
_current: Domain | None = None


def use(name: str) -> Domain:
    global _current
    _current = _BUILDERS[name]()
    return _current


def current() -> Domain:
    return _current if _current is not None else use("retail")


def policy_name() -> str:
    return current().policy_name
