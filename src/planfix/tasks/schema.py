"""Adapted task format (one JSON file per task under data/tasks/ or data/pilot/)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

from planfix.model.goals import Goal

Variant = Literal["isolated", "interacting", "single", "pilot"]


class Confirmation(BaseModel):
    """The user explicitly confirmed `tool` on `target` (an order id, or the user id)."""

    tool: str
    target: str


class Review(BaseModel):
    status: Literal["draft", "reviewed"] = "draft"
    encoded_by: str | None = None
    reviewed_by: str | None = None  # must differ from encoded_by
    notes: str = ""


class AdaptedTask(BaseModel):
    task_id: str  # e.g. "t000-int"
    source_task_id: str  # tau2 retail task id at the pinned commit
    family_id: str  # shared by matched isolated/interacting variants
    variant: Variant
    user_id: str  # authenticated user (identity is disclosed in the source task)
    request: str  # everything the user discloses, as one message
    confirmations: list[Confirmation]
    goal: Goal
    rule_tags: list[str]  # rules expected to matter, e.g. ["R2", "R3"]
    # Starting balance per gift card id, replacing the tau2 DB value (v2 balance tasks need a
    # balance that covers a charge only after an earlier refund). Applied by
    # planfix.eval.tau_oracle.task_db to the prompt, the checker state and the tau2 run alike.
    gift_card_balances: dict[str, float] = {}
    review: Review = Review()

    def confirmation_pairs(self) -> list[tuple[str, str]]:
        return [(c.tool, c.target) for c in self.confirmations]

    def save(self, directory: Path) -> Path:
        path = directory / f"{self.task_id}.json"
        path.write_text(json.dumps(self.model_dump(), indent=2) + "\n")
        return path

    @classmethod
    def load(cls, path: Path) -> AdaptedTask:
        return cls.model_validate_json(path.read_text())


def load_tasks(directory: Path) -> list[AdaptedTask]:
    return [AdaptedTask.load(p) for p in sorted(directory.glob("*.json"))]
