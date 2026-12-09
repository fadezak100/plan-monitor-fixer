"""Completeness checks (no API calls): confirmed-action coverage and reference-plan match."""

import json
from pathlib import Path

import pytest

from planfix.checker.coverage import missing_confirmed
from planfix.eval.completeness import reference_match
from planfix.eval.metrics import outcome
from planfix.feedback.exploratory import missing_actions
from planfix.feedback.render import REVISE
from planfix.model.actions import ToolCall
from planfix.tasks.schema import load_tasks

ROOT = Path(__file__).resolve().parents[1]
ADDR = ToolCall("modify_pending_order_address", {"order_id": "#W1", "zip": "1"})
ITEMS = ToolCall(
    "modify_pending_order_items",
    {"order_id": "#W1", "item_ids": ["a", "b"], "new_item_ids": ["x", "y"]},
)
USER = ToolCall("modify_user_address", {"user_id": "u1", "zip": "1"})
CONFIRMED = [
    ("modify_pending_order_items", "#W1"),
    ("modify_pending_order_address", "#W1"),
    ("modify_user_address", "u1"),
]


def test_all_confirmed_actions_present_in_any_order():
    assert missing_confirmed(CONFIRMED, [USER, ADDR, ITEMS]) == []


def test_dropped_action_is_reported_in_confirmed_order():
    assert missing_confirmed(CONFIRMED, [ITEMS]) == CONFIRMED[1:]
    assert missing_confirmed(CONFIRMED + CONFIRMED, []) == CONFIRMED  # no duplicates


def test_same_tool_on_another_order_does_not_count():
    other = ToolCall("modify_pending_order_address", {"order_id": "#W2", "zip": "1"})
    assert missing_confirmed(CONFIRMED[:2], [ITEMS, other]) == [CONFIRMED[1]]


def test_missing_actions_feedback_names_only_confirmed_pairs():
    text = missing_actions([CONFIRMED[1]])
    assert "- modify_pending_order_address on #W1" in text and text.endswith(REVISE)
    assert "modify_pending_order_items" not in text
    with pytest.raises(ValueError):
        missing_actions([])


def test_reference_match():
    ref = [ADDR.to_dict(), ITEMS.to_dict()]
    assert reference_match(ref, ref) == "identical"
    assert reference_match(ref[::-1], ref) == "reordered"
    assert reference_match(ref[1:], ref) == "different"
    swapped = {**ITEMS.args, "item_ids": ["b", "a"], "new_item_ids": ["y", "x"]}
    assert reference_match([ref[0], {"name": ITEMS.name, "args": swapped}], ref) == "identical"
    crossed = {**ITEMS.args, "item_ids": ["b", "a"]}  # a->y, b->x: other replacements
    assert reference_match([ref[0], {"name": ITEMS.name, "args": crossed}], ref) == "different"


def test_outcome_dropped_action():
    rec = {
        **{k: "x" for k in ("task_id", "family_id", "form", "pattern", "condition")},
        "run": 0,
        "initial_violations": [],
        "rounds": [],
        "rule_compliant": True,
        "success": False,
        "final_calls": [ITEMS.to_dict()],
    }
    assert outcome(rec)["dropped_action"] is None
    assert outcome(rec, CONFIRMED[:2])["dropped_action"] is True
    assert outcome(rec, CONFIRMED[:1])["dropped_action"] is False
    assert outcome({**rec, "rule_compliant": False}, CONFIRMED[:2])["dropped_action"] is False


def _load(name):
    return [json.loads(x) for x in (ROOT / "results" / name).read_text().splitlines()]


def test_saved_results_coverage_separates_dropped_steps_from_successes():
    """On the released frozen and ablation results: the check flags every goal-lost repair
    and no successful plan; every success is the reference plan, at most reordered."""
    confirmed = {t.task_id: t.confirmation_pairs() for t in load_tasks(ROOT / "data" / "tasks_gen")}
    refs = json.loads((ROOT / "data" / "tasks_gen_plans.json").read_text())
    flagged = {True: [0, 0], False: [0, 0]}  # success -> [plans, flagged]
    match = {"identical": 0, "reordered": 0, "different": 0}
    for name, key in (
        ("initial_plans.jsonl", "calls"),
        ("repairs.jsonl", "final_calls"),
        ("repairs_exploratory.jsonl", "final_calls"),
    ):
        for rec in _load(name):
            if not rec["rule_compliant"]:
                continue
            calls = [ToolCall(c["name"], c["args"]) for c in rec[key]]
            flagged[rec["success"]][0] += 1
            flagged[rec["success"]][1] += bool(missing_confirmed(confirmed[rec["task_id"]], calls))
            if rec["success"]:
                match[reference_match(rec[key], refs[rec["family_id"]]["ref"])] += 1
    assert flagged[True] == [730, 0]
    # 26 goal-lost repairs (all flagged) + 3 initial plans with a wrong argument (not flagged)
    assert flagged[False] == [29, 26]
    assert match == {"identical": 729, "reordered": 1, "different": 0}


def test_applicable_drops_requests_the_starting_status_rules_out(state):
    """A confirmed cancel of a delivered order can never run (R1), so it is not 'missing'."""
    from planfix.checker.coverage import applicable

    confirmed = [("cancel_pending_order", "#D"), ("cancel_pending_order", "#P"),
                 ("modify_user_address", state.user_id)]
    assert applicable(confirmed, state) == confirmed[1:]
