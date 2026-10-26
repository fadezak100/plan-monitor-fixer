"""Planner plumbing without API calls: schema, prompt, conversion, logging."""

import json
from pathlib import Path
from types import SimpleNamespace

from anthropic.lib._parse._transform import transform_schema
from pydantic import TypeAdapter

from planfix.agent.llm import LLM
from planfix.agent.plan_schema import Plan
from planfix.agent.planner import plan, system_prompt, user_prompt
from planfix.checker.simulate import simulate
from planfix.eval.tau_oracle import fresh_db
from planfix.model.state import from_tau2_db
from planfix.tasks.schema import AdaptedTask

TASK = AdaptedTask.load(Path(__file__).resolve().parents[1] / "data" / "tasks" / "t000.json")


def test_plan_schema_transforms():
    schema = transform_schema(TypeAdapter(Plan).json_schema())
    assert "steps" in json.dumps(schema)


def test_prompts_contain_task_but_not_goal():
    system, user = system_prompt(), user_prompt(TASK, fresh_db())
    assert "Exchange or modify order tools can only be called once per order" in system
    assert TASK.request in user and "#W2378156" in user
    # Target items appear only as catalog variants, never as an answer.
    assert "7706410293" in user
    assert '"new_item_ids"' not in user and '"atoms"' not in user


class _FakeMessages:
    def __init__(self, plan_json):
        self.plan_json = plan_json

    def parse(self, **kwargs):
        parsed = Plan.model_validate(self.plan_json)
        return SimpleNamespace(
            stop_reason="end_turn",
            parsed_output=parsed,
            content=[],
            usage=SimpleNamespace(
                input_tokens=100,
                output_tokens=20,
                cache_creation_input_tokens=None,
                cache_read_input_tokens=0,
            ),
        )


def test_plan_round_trip_through_checker(tmp_path):
    split = {
        "steps": [
            {
                "tool": "exchange_delivered_order_items",
                "order_id": "#W2378156",
                "item_ids": ["1151293680"],
                "new_item_ids": ["7706410293"],
                "payment_method_id": "credit_card_9513926",
            },
            {
                "tool": "exchange_delivered_order_items",
                "order_id": "#W2378156",
                "item_ids": ["4983901480"],
                "new_item_ids": ["7747408585"],
                "payment_method_id": "credit_card_9513926",
            },
        ]
    }
    llm = LLM(
        "test-model",
        "medium",
        1000,
        tmp_path / "log.jsonl",
        client=SimpleNamespace(messages=_FakeMessages(split)),
    )
    result, usage, _ = plan(llm, TASK, fresh_db(), run=0)
    state = from_tau2_db(fresh_db(), TASK.user_id, TASK.confirmation_pairs())
    trace = simulate(result.tool_calls(), state, TASK.goal)
    assert [(v.step, v.rule_id) for v in trace.violations] == [(1, "R2")]
    assert usage.total == 120
    log = json.loads((tmp_path / "log.jsonl").read_text())
    assert log["tag"] == {"stage": "plan", "task_id": "t000", "run": 0}
