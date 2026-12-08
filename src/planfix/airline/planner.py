"""Prompts for Airline tasks: the policy, the customer's data, and the request."""

from __future__ import annotations

import json
from pathlib import Path

from tau2.domains.airline.utils import AIRLINE_POLICY_PATH

PROMPTS = Path(__file__).parents[1] / "agent" / "prompts"


def render_context(db, task) -> dict:
    """What the read-only tools would have returned: profile, reservations (each flight
    with its current status), and the flights the customer asked about."""
    user = db.users[task.user_id]
    reservations = []
    for rid in user.reservations:
        r = db.reservations[rid].model_dump(mode="json", exclude_none=True)
        for f in r["flights"]:
            f["status"] = db.flights[f["flight_number"]].dates[f["date"]].status
        reservations.append(r)
    lookups = []
    for number, date in task.flight_lookups:
        flight = db.flights[number]
        lookups.append(
            {
                "flight_number": number,
                "origin": flight.origin,
                "destination": flight.destination,
                "date": date,
                **flight.dates[date].model_dump(mode="json"),
            }
        )
    return {
        "user": user.model_dump(mode="json", exclude={"reservations"}),
        "reservations": reservations,
        "flight_search_results": lookups,
    }


def system_prompt() -> str:
    template = (PROMPTS / "airline_system.md").read_text()
    return template.replace("{policy}", Path(AIRLINE_POLICY_PATH).read_text().strip())


def user_prompt(task, db) -> str:
    confirmations = "\n".join(f"- {c.tool} on {c.target}" for c in task.confirmations)
    return (
        (PROMPTS / "airline_user.md")
        .read_text()
        .replace("{request}", task.request)
        .replace("{user_id}", task.user_id)
        .replace("{confirmations}", confirmations or "- (none)")
        .replace("{context}", json.dumps(render_context(db, task), indent=1))
    )
