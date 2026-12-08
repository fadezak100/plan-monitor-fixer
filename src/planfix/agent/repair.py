"""Repair loop: feed feedback on a failed plan back to the model, up to `max_rounds` times.

Each round appends the feedback as a user turn and the model's new plan as an assistant
turn, so the conversation stays append-only (the model's earlier answers, thinking blocks
included, are sent back unchanged).

* Checker conditions (binary, full_trace, minimal_history) render feedback from the
  checker's trace and stop as soon as the plan breaks no rule. A rule-compliant plan that
  misses the goal is not repaired: saying so would reveal the hidden goal.
* self_critique never sees the checker. It always runs all `max_rounds` rounds, since
  stopping early would leak the checker's verdict.
* Coverage conditions (post-freeze, e.g. minimal_history_coverage) behave like their base
  condition, except that a rule-compliant plan which leaves out a confirmed action does
  not end the loop: the next round names the missing (tool, target) pairs. Those pairs are
  in the planner's prompt, so this reveals nothing about the goal.
  `full_trace_coverage_state` adds the simulation of the current plan to that feedback.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from planfix.agent.llm import LLM, IncompleteOutputError, InvalidOutputError, RefusalError, Usage
from planfix.agent.plan_schema import Plan
from planfix.agent.planner import system_prompt
from planfix.checker.coverage import applicable, missing_confirmed
from planfix.checker.simulate import Trace, simulate
from planfix.feedback import RENDERERS
from planfix.feedback.exploratory import (
    COVERAGE,
    COVERAGE_STATE,
    COVERAGE_SUFFIX,
    EXPLORATORY,
    missing_actions,
    missing_actions_with_state,
)
from planfix.model.actions import ToolCall
from planfix.model.state import State
from planfix.tasks.schema import AdaptedTask

SELF_CRITIQUE = (Path(__file__).parent / "prompts" / "self_critique.md").read_text().strip()
CONDITIONS = (*RENDERERS, "self_critique")  # the frozen study
ALL_RENDERERS = {**RENDERERS, **EXPLORATORY}  # plus post-freeze exploratory variants


@dataclass
class Round:
    index: int  # 1-based repair round
    feedback: str
    calls: list[ToolCall] = field(default_factory=list)
    trace: Trace | None = None
    usage: Usage | None = None
    error: str | None = None  # refusal, truncated or invalid output; the loop stops


def feedback_for(condition: str, trace: Trace) -> str:
    if condition == "self_critique":
        return SELF_CRITIQUE
    return ALL_RENDERERS[condition](trace)


def repair(
    llm: LLM,
    task: AdaptedTask,
    initial: State,
    messages: list[dict],
    trace: Trace,
    condition: str,
    max_rounds: int,
    run: int,
) -> list[Round]:
    """Repair the plan whose conversation is `messages` and whose check is `trace`.

    `initial` is the state the plan starts from (with the task's confirmations). Returns
    the rounds actually run; `messages` is not modified.
    """
    known = (*CONDITIONS, *EXPLORATORY, *COVERAGE, COVERAGE_STATE)
    if condition not in known:
        raise ValueError(f"unknown condition {condition!r}; expected one of {known}")
    with_state = condition == COVERAGE_STATE
    coverage = condition in COVERAGE or with_state
    base = "full_trace" if with_state else condition.removesuffix(COVERAGE_SUFFIX)
    base = base if coverage else condition
    confirmed = applicable(task.confirmation_pairs(), initial)
    messages = list(messages)
    rounds: list[Round] = []
    for index in range(1, max_rounds + 1):
        if base != "self_critique" and trace.rule_compliant:
            missing = (
                missing_confirmed(confirmed, [s.call for s in trace.steps]) if coverage else []
            )
            if not missing:
                break
            feedback = (
                missing_actions_with_state(missing, trace)
                if with_state
                else missing_actions(missing)
            )
        else:
            feedback = feedback_for(base, trace)
        r = Round(index, feedback)
        rounds.append(r)
        messages.append({"role": "user", "content": r.feedback})
        tag = {"stage": "repair", "task_id": task.task_id, "run": run, "condition": condition}
        try:
            result, r.usage, content = llm.parse(
                system_prompt(), messages, Plan, tag={**tag, "round": index}
            )
        except (RefusalError, IncompleteOutputError, InvalidOutputError) as e:
            r.error = f"{type(e).__name__}: {e}"
            break
        messages.append({"role": "assistant", "content": content})
        r.calls = result.tool_calls()
        r.trace = trace = simulate(r.calls, initial, task.goal)
    return rounds
