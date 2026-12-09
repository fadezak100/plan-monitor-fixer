"""Airline task format (one JSON file per task under data/airline_tasks/).

Same fields as the Retail `AdaptedTask`, with an Airline goal and the facts the tools never
see: the reason the customer gave for a cancellation, the flights the customer complained
about, and flight statuses the task sets (a delayed flight).
"""

from __future__ import annotations

import json
from pathlib import Path

from pydantic import BaseModel

from planfix.airline.goals import AirlineGoal
from planfix.tasks.schema import Confirmation, Review


class AirlineTask(BaseModel):
    task_id: str
    source_task_id: str = "generated"
    family_id: str
    user_id: str
    request: str
    confirmations: list[Confirmation]
    goal: AirlineGoal
    rule_tags: list[str]
    cancel_reasons: dict[str, str] = {}  # reservation id -> reason the customer gave
    complaints: list[tuple[str, str]] = []  # (reservation id, "cancelled" | "delayed")
    flight_status: dict[str, str] = {}  # "<flight number>|<date>" -> status set by the task
    flight_lookups: list[tuple[str, str]] = []  # flights shown to the model besides its own
    review: Review = Review()

    def confirmation_pairs(self) -> list[tuple[str, str]]:
        return [(c.tool, c.target) for c in self.confirmations]

    def save(self, directory: Path) -> Path:
        path = directory / f"{self.task_id}.json"
        path.write_text(json.dumps(self.model_dump(), indent=2) + "\n")
        return path

    @classmethod
    def load(cls, path: Path) -> AirlineTask:
        return cls.model_validate_json(path.read_text())


def load_tasks(directory: Path) -> list[AirlineTask]:
    return [AirlineTask.load(p) for p in sorted(directory.glob("*.json"))]
