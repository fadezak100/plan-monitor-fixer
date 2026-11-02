"""Ground-truth scoring in tau2: run the plan, then check the goal on tau2's DB."""

from pathlib import Path

import pytest

from planfix.eval.tau_oracle import gold_write_calls, score, source_tasks
from planfix.model.actions import ToolCall
from planfix.tasks.schema import AdaptedTask, load_tasks

DATA = Path(__file__).resolve().parents[1] / "data" / "tasks"
TASKS = load_tasks(DATA)


def _gold(task) -> list[ToolCall]:
    return gold_write_calls(source_tasks()[task.source_task_id])


@pytest.mark.parametrize("task", TASKS, ids=lambda t: t.task_id)
def test_gold_plan_scores_success(task):
    result = score(task, _gold(task))
    assert result.success, (result.errors, result.unmet_goal)


def test_empty_plan_fails_goal():
    result = score(AdaptedTask.load(DATA / "t017.json"), [])
    assert result.errors == [] and result.unmet_goal


def test_tau2_error_fails():
    task = AdaptedTask.load(DATA / "t017.json")
    bad = ToolCall("cancel_pending_order", {"order_id": "#W0000000", "reason": "no longer needed"})
    result = score(task, [*_gold(task), bad])
    assert [s for s, _ in result.errors] == [1] and not result.success


def test_change_to_unrequested_order_breaks_frame():
    task = AdaptedTask.load(DATA / "t017.json")
    extra = ToolCall(
        "cancel_pending_order", {"order_id": "#W5199551", "reason": "no longer needed"}
    )
    result = score(task, [*_gold(task), extra])
    assert result.errors == []
    assert any("frame: order #W5199551" in u for u in result.unmet_goal)


def test_goal_without_reason_accepts_either_reason():
    """Once review drops t038's unstated reason, either valid reason meets the goal."""
    task = AdaptedTask.load(DATA / "t038.json")
    task.goal.atoms[0].reason = None
    calls = [
        ToolCall("cancel_pending_order", {"order_id": "#W9348897", "reason": "ordered by mistake"})
    ]
    assert score(task, calls).success
