"""Airline domain: rules A1-A7 on generated tasks, the completeness check, and feedback."""

import json
from pathlib import Path

import pytest

from planfix import domain
from planfix.airline import model, oracle
from planfix.airline.task import load_tasks
from planfix.airline.validate import against_tau2
from planfix.checker.simulate import simulate
from planfix.feedback import RENDERERS
from planfix.feedback.exploratory import missing_actions_with_state
from planfix.model.actions import ToolCall

ROOT = Path(__file__).resolve().parents[1]
TASKS = {t.task_id: t for t in load_tasks(ROOT / "data" / "airline_tasks")}
PLANS = json.loads((ROOT / "data" / "airline_plans.json").read_text())


def calls(dicts):
    return [ToolCall(c["name"], c["args"]) for c in dicts]


def family_with(kind: str, only: bool = False) -> str:
    for fid, spec in PLANS.items():
        kinds = [b["kind"] for b in spec["blocks"]]
        if kind in kinds and (not only or all(k == kind or k.startswith("fill") for k in kinds)):
            return fid
    raise LookupError(kind)


def block_calls(fid: str, kind: str, which: str) -> list[ToolCall]:
    rid = next(b for b in PLANS[fid]["blocks"] if b["kind"] == kind)["reservations"][0]
    return [c for c in calls(PLANS[fid][which]) if c.args.get("reservation_id") == rid]


@pytest.fixture(autouse=True)
def airline_domain():
    domain.use("airline")
    yield
    domain.use("retail")


@pytest.mark.parametrize("fid", sorted(PLANS)[::8])
def test_reference_plan_succeeds_and_trap_plan_breaks_a_rule(fid):
    task = TASKS[f"{fid}-plain"]
    ref = simulate(calls(PLANS[fid]["ref"]), oracle.state_of(task), task.goal)
    assert ref.success
    assert oracle.score(task, calls(PLANS[fid]["ref"])).success
    assert against_tau2(task, calls(PLANS[fid]["ref"])) is None
    trap = simulate(calls(PLANS[fid]["trap"]), oracle.state_of(task), task.goal)
    assert {v.rule_id for v in trap.violations} & set(task.rule_tags)


def test_unlock_needs_the_upgrade_first_and_in_its_own_call():
    fid = family_with("unlock")
    task = TASKS[f"{fid}-plain"]
    upgrade, move = block_calls(fid, "unlock", "ref")
    start = oracle.state_of(task)
    assert not simulate([upgrade, move], start).violations
    combined = simulate([move], start)  # new cabin and new flights in one call
    assert [v.rule_id for v in combined.violations] == ["A2"]
    assert combined.violations[0].keys == (model.k_res(move.args["reservation_id"], "cabin"),)


def test_lock_allows_one_combined_call_but_not_the_downgrade_first():
    fid = family_with("lock")
    task = TASKS[f"{fid}-plain"]
    _move, downgrade = block_calls(fid, "lock", "ref")
    start = oracle.state_of(task)
    assert not simulate([downgrade], start).violations  # flights and cabin together
    first, second = block_calls(fid, "lock", "trap")
    trace = simulate([first, second], start)
    assert [(v.step, v.rule_id) for v in trace.violations] == [(1, "A2")]


def test_delay_compensation_only_after_the_change_and_for_the_right_amount():
    fid = family_with("comp")
    task = TASKS[f"{fid}-plain"]
    ref = calls(PLANS[fid]["ref"])
    cert = next(c for c in ref if c.name == "send_certificate")
    move = next(c for c in ref if c.args.get("reservation_id") == task.complaints[0][0])
    start = oracle.state_of(task)
    early = simulate([cert, move], start)
    assert [(v.step, v.rule_id) for v in early.violations] == [(0, "A6")]
    assert not simulate([move, cert], start).violations
    wrong = ToolCall("send_certificate", {**cert.args, "amount": cert.args["amount"] + 50})
    assert [v.rule_id for v in simulate([move, wrong], start).violations] == ["A6"]
    twice = simulate([move, cert, cert], start)
    assert [(v.step, v.rule_id) for v in twice.violations] == [(2, "A6")]


def test_impossible_requests_are_rejected_and_not_asked_for():
    for kind, rule in (("omit_cancel", "A3"), ("omit_flown", "A1"), ("omit_comp", "A6")):
        fid = family_with(kind)
        task = TASKS[f"{fid}-plain"]
        start = oracle.state_of(task)
        trap = simulate(calls(PLANS[fid]["trap"]), start)
        assert rule in {v.rule_id for v in trap.violations}
        ref = simulate(calls(PLANS[fid]["ref"]), start)
        confirmed = model.applicable(task.confirmation_pairs(), start)
        assert len(confirmed) < len(task.confirmation_pairs())
        assert model.missing(confirmed, ref) == []


def test_completeness_check_sees_a_dropped_flight_change():
    fid = family_with("unlock")
    task = TASKS[f"{fid}-plain"]
    upgrade, _ = block_calls(fid, "unlock", "ref")
    rid = upgrade.args["reservation_id"]
    rest = [c for c in calls(PLANS[fid]["ref"]) if c.args.get("reservation_id") != rid]
    start = oracle.state_of(task)
    trace = simulate([upgrade, *rest], start)  # the upgrade alone: same tool, half the request
    assert trace.rule_compliant
    missing = model.missing(model.applicable(task.confirmation_pairs(), start), trace)
    assert missing == [(model.FLIGHTS, rid)]
    text = missing_actions_with_state(missing, trace)
    assert f"- {model.FLIGHTS} on {rid}" in text
    assert f"reservation {rid} cabin: 'basic_economy' ->" in text


def test_unconfirmed_and_foreign_reservations_are_rejected():
    fid = family_with("unlock")
    task = TASKS[f"{fid}-plain"]
    start = oracle.state_of(task)
    other = next(r for r in start.reservations if (model.T_CANCEL, r) not in start.confirmations)
    plan = [
        ToolCall("cancel_reservation", {"reservation_id": other}),
        ToolCall("cancel_reservation", {"reservation_id": "ZZZZZZ"}),
    ]
    assert [v.rule_id for v in simulate(plan, start).violations][:1] == ["A7"]
    assert simulate(plan, start).steps[1].violations[0].rule_id == "A7"


def test_feedback_names_the_airline_policy_and_never_the_goal():
    fid = family_with("unlock")
    task = TASKS[f"{fid}-plain"]
    trap = calls(PLANS[fid]["trap"])
    with_goal = simulate(trap, oracle.state_of(task), task.goal)
    without = simulate(trap, oracle.state_of(task))
    for name, render in RENDERERS.items():
        text = render(with_goal)
        assert text.startswith("The plan breaks the airline policy."), name
        assert text == render(without), name


def test_goal_frame_rejects_changes_nobody_asked_for():
    fid = family_with("unlock")
    task = TASKS[f"{fid}-plain"]
    start = oracle.state_of(task)
    named = {a.reservation_id for a in task.goal.atoms if a.kind != "certificate"}
    other = next(r for r in start.reservations.values() if r.reservation_id not in named)
    people = [{**p, "last_name": "Changed"} for p in other.passengers]
    extra = ToolCall(
        "update_reservation_passengers",
        {"reservation_id": other.reservation_id, "passengers": people},
    )
    result = oracle.score(task, [*calls(PLANS[fid]["ref"]), extra])  # tau2 accepts the call
    assert not result.errors
    assert any("frame" in u for u in result.unmet_goal)
