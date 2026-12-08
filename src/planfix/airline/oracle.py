"""Bridge to the pinned tau2 Airline environment (ground-truth simulator).

`task_db` returns a small FlightDB for one task: the customer, their reservations, and the
flight table. tau2's tools never write to flights, so the table is shared; a task that
sets a flight status gets its own copy of that one flight.
"""

from __future__ import annotations

from functools import lru_cache

from tau2.domains.airline.data_model import FlightDateStatusDelayed, FlightDB
from tau2.domains.airline.tools import AirlineTools
from tau2.domains.airline.utils import AIRLINE_DB_PATH

from planfix.airline.model import ACTIONS, from_db
from planfix.eval.tau_oracle import OracleResult
from planfix.model.actions import ToolCall


@lru_cache(maxsize=1)
def base_db() -> FlightDB:
    return FlightDB.load(AIRLINE_DB_PATH)


def fresh_db() -> FlightDB:
    return base_db()


def user_db(user_id: str, flight_status: dict[str, str] | None = None) -> FlightDB:
    base = base_db()
    user = base.users[user_id].model_copy(deep=True)
    flights = base.flights
    if flight_status:
        flights = dict(flights)
        for key, status in flight_status.items():
            number, date = key.split("|")
            if status != "delayed":
                raise ValueError(f"unsupported flight status {status!r}")
            flight = flights[number].model_copy(deep=True)
            flight.dates[date] = FlightDateStatusDelayed(
                status="delayed",
                estimated_departure_time_est=f"{date}T{flight.scheduled_departure_time_est}",
                estimated_arrival_time_est=f"{date}T{flight.scheduled_arrival_time_est}",
            )
            flights[number] = flight
    return FlightDB.model_construct(
        flights=flights,
        users={user_id: user},
        reservations={
            rid: base.reservations[rid].model_copy(deep=True) for rid in user.reservations
        },
    )


def task_db(task) -> FlightDB:
    return user_db(task.user_id, task.flight_status)


def state_of(task, db=None, confirmed: bool = True):
    """The model state a task starts from (or the state of `db` after a tau2 run)."""
    return from_db(
        db if db is not None else task_db(task),
        task.user_id,
        task.confirmation_pairs() if confirmed else (),
        task.cancel_reasons,
        task.complaints,
    )


def execute(calls: list[ToolCall], db: FlightDB) -> tuple[FlightDB, list[tuple[int, str]]]:
    """Run calls against tau2's tools. Returns the DB and (step, error) per failed call."""
    tools = AirlineTools(db)
    errors = []
    for i, call in enumerate(calls):
        if call.name not in ACTIONS:
            errors.append((i, f"{call.name} is not a modelled write tool"))
            continue
        try:
            getattr(tools, call.name)(**call.args)
        except Exception as e:  # noqa: BLE001  tau2 raises ValueError, KeyError, pydantic errors
            errors.append((i, f"{type(e).__name__}: {e}"[:300]))
    return db, errors


def score(task, calls: list[ToolCall]) -> OracleResult:
    """Run `calls` in tau2 and check the task's goal on the resulting DB."""
    db, errors = execute(calls, task_db(task))
    initial = state_of(task, confirmed=False)
    return OracleResult(errors, task.goal.evaluate(initial, state_of(task, db, confirmed=False)))
