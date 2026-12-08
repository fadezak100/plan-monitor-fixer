"""The validation harness: alphabet, enumeration, and that it reports real disagreements."""

from pathlib import Path

from planfix.eval import validate
from planfix.eval.validate import against_tau2, alphabet, plans
from planfix.model.actions import ToolCall
from planfix.tasks.schema import AdaptedTask

DATA = Path(__file__).resolve().parents[1] / "data" / "tasks"
TASK = AdaptedTask.load(DATA / "t000.json")


def test_alphabet_covers_rule_probes():
    names = [(c.name, len(c.args.get("item_ids", []))) for c in alphabet(TASK)]
    assert ("exchange_delivered_order_items", 2) in names  # gold
    assert names.count(("exchange_delivered_order_items", 1)) >= 2  # split batch (R2)
    assert any(c.name == "cancel_pending_order" for c in alphabet(TASK))  # unconfirmed (R5)


def test_alphabet_reaches_every_rule():
    rules = set()
    for task in [TASK, *(AdaptedTask.load(DATA / f"{t}.json") for t in ("t040", "t078"))]:
        for plan in plans(alphabet(task), 2):
            verdict, _ = validate.checker_verdict(task, plan)
            rules |= {r for _, r in verdict}
    assert {"R1", "R2", "R3", "R4", "R5"} <= rules


def test_enumeration_counts():
    n = len(alphabet(TASK))
    assert sum(1 for _ in plans(alphabet(TASK), 2)) == n + n * n


def test_gold_agrees_with_tau2():
    gold = alphabet(TASK)[0]  # the alphabet starts with the gold calls
    assert against_tau2(TASK, [gold]) is None


def _cancel_delivered():
    return ToolCall("cancel_pending_order", {"order_id": "#W2378156", "reason": "no longer needed"})


def test_undocumented_disagreement_is_reported(monkeypatch):
    """If tau2 accepted a step the checker rejects for R1, the harness must flag it."""
    task = TASK.model_copy(deep=True)
    task.confirmations.append(
        task.confirmations[0].model_copy(update={"tool": "cancel_pending_order"})
    )
    monkeypatch.setattr(validate, "execute", lambda plan, db=None: (None, []))
    m = against_tau2(task, [_cancel_delivered()])
    assert m is not None and [r for _, r, _ in m.checker] == ["R1"]


def test_documented_difference_is_not_reported():
    """tau2 does not check confirmation (R5): the gold plan without it is an expected gap."""
    task = TASK.model_copy(deep=True)
    task.confirmations = []
    gold = alphabet(TASK)[0]
    _, trace = validate.checker_verdict(task, [gold])
    assert {v.rule_id for v in trace.violations} == {"R5"}
    assert against_tau2(task, [gold]) is None
