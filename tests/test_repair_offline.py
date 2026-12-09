"""Repair loop without API calls: stopping, append-only conversation, error handling."""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from planfix.agent.llm import LLM
from planfix.agent.planner import plan
from planfix.agent.repair import SELF_CRITIQUE, repair
from planfix.checker.simulate import simulate
from planfix.eval.tau_oracle import fresh_db
from planfix.model.state import from_tau2_db
from planfix.tasks.schema import AdaptedTask

TASK = AdaptedTask.load(Path(__file__).resolve().parents[1] / "data" / "tasks" / "t000.json")


def _step(items, new_items):
    return {
        "tool": "exchange_delivered_order_items",
        "order_id": "#W2378156",
        "item_ids": items,
        "new_item_ids": new_items,
        "payment_method_id": "credit_card_9513926",
    }


SPLIT = {"steps": [_step(["1151293680"], ["7706410293"]), _step(["4983901480"], ["7747408585"])]}
BATCHED = {"steps": [_step(["1151293680", "4983901480"], ["7706410293", "7747408585"])]}


class _Block(SimpleNamespace):
    def model_dump(self, mode="json"):
        return dict(self.__dict__)


class _Scripted:
    """Returns the queued outputs in order and records every request."""

    def __init__(self, outputs):
        self.outputs = list(outputs)
        self.requests = []

    def create(self, **kwargs):
        self.requests.append(json.loads(json.dumps(kwargs["messages"])))
        out = self.outputs.pop(0)
        return SimpleNamespace(
            stop_reason="end_turn",
            content=[
                _Block(type="thinking", thinking="", signature="sig"),
                _Block(type="text", text=out if isinstance(out, str) else json.dumps(out)),
            ],
            usage=SimpleNamespace(
                input_tokens=10,
                output_tokens=5,
                cache_creation_input_tokens=0,
                cache_read_input_tokens=0,
            ),
        )


def _run(tmp_path, outputs, condition, max_rounds=2):
    scripted = _Scripted(outputs)
    llm = LLM(
        "m", "medium", 1000, tmp_path / "log.jsonl", client=SimpleNamespace(messages=scripted)
    )
    initial = from_tau2_db(fresh_db(), TASK.user_id, TASK.confirmation_pairs())
    first, _, messages = plan(llm, TASK, fresh_db(), run=0)
    trace = simulate(first.tool_calls(), initial, TASK.goal)
    rounds = repair(llm, TASK, initial, messages, trace, condition, max_rounds, run=0)
    return rounds, scripted.requests, trace


@pytest.mark.parametrize("condition", ["binary", "full_trace", "minimal_history"])
def test_checker_conditions_stop_when_compliant(tmp_path, condition):
    rounds, requests, trace = _run(tmp_path, [SPLIT, BATCHED, BATCHED], condition)
    assert [v.rule_id for v in trace.violations] == ["R2"]
    assert len(rounds) == 1 and rounds[0].trace.success
    assert len(requests) == 2  # initial plan + one repair


def test_conversation_is_append_only(tmp_path):
    rounds, requests, _ = _run(tmp_path, [SPLIT, SPLIT, BATCHED], "minimal_history")
    assert len(rounds) == 2
    first, second, third = requests
    # Every request extends the previous one; the assistant turns keep their thinking blocks.
    assert second[: len(first)] == first and third[: len(second)] == second
    assert [m["role"] for m in third] == ["user", "assistant", "user", "assistant", "user"]
    assert third[1]["content"][0]["type"] == "thinking"
    assert third[2]["content"] == rounds[0].feedback and "R2" in rounds[0].feedback


def test_budget_is_respected(tmp_path):
    rounds, requests, _ = _run(tmp_path, [SPLIT, SPLIT, SPLIT], "binary")
    assert len(rounds) == 2 and not rounds[-1].trace.rule_compliant
    assert len(requests) == 3


def test_self_critique_never_stops_early(tmp_path):
    rounds, _, _ = _run(tmp_path, [SPLIT, BATCHED, BATCHED], "self_critique")
    assert [r.feedback for r in rounds] == [SELF_CRITIQUE, SELF_CRITIQUE]
    assert rounds[0].trace.success and rounds[1].trace.success


def test_invalid_output_ends_the_loop(tmp_path):
    rounds, _, _ = _run(tmp_path, [SPLIT, "not json"], "full_trace")
    assert len(rounds) == 1 and rounds[0].error.startswith("InvalidOutputError")


def test_coverage_condition_asks_for_a_dropped_confirmed_action(tmp_path):
    """A compliant repair that drops a confirmed action gets missing-actions feedback."""
    pair = TASK.confirmation_pairs()[0]
    rounds, requests, _ = _run(
        tmp_path, [SPLIT, {"steps": []}, BATCHED], "minimal_history_coverage"
    )
    assert len(rounds) == 2 and len(requests) == 3
    assert "R2" in rounds[0].feedback and rounds[0].trace.rule_compliant
    assert f"- {pair[0]} on {pair[1]}" in rounds[1].feedback and "R2" not in rounds[1].feedback
    assert rounds[1].trace.success
    # The base condition stops at the empty (rule-compliant) plan.
    rounds, _, _ = _run(tmp_path, [SPLIT, {"steps": []}, BATCHED], "minimal_history")
    assert len(rounds) == 1 and not rounds[0].trace.success


def test_coverage_condition_stops_when_complete(tmp_path):
    rounds, requests, _ = _run(tmp_path, [SPLIT, BATCHED, BATCHED], "full_trace_coverage")
    assert len(rounds) == 1 and rounds[0].trace.success and len(requests) == 2


def test_unknown_condition(tmp_path):
    with pytest.raises(ValueError):
        _run(tmp_path, [SPLIT], "oracle")


def test_missing_action_feedback_with_state_shows_the_simulation():
    """The second experiment's omission feedback: the missing pair plus the plan's own trace."""
    from planfix.checker.simulate import simulate
    from planfix.feedback.exploratory import missing_actions, missing_actions_with_state

    state = from_tau2_db(fresh_db(), TASK.user_id, TASK.confirmation_pairs())
    trace = simulate([], state, TASK.goal)
    pair = TASK.confirmation_pairs()[0]
    text = missing_actions_with_state([pair], trace)
    assert f"- {pair[0]} on {pair[1]}" in text and "Simulation of the plan as it stands" in text
    assert text.endswith(missing_actions([pair]).split("\n")[-1])  # same closing instruction
    for atom in TASK.goal.atoms:  # the goal is never rendered
        assert str(atom.model_dump()) not in text
