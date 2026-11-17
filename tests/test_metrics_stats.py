"""Outcome metrics and the cluster bootstrap (no API calls)."""

import pytest

from planfix.eval.metrics import outcome
from planfix.eval.stats import cluster_bootstrap

U = {
    "input_tokens": 100,
    "output_tokens": 10,
    "cache_read_input_tokens": 50,
    "cache_creation_input_tokens": 0,
}
ADDR = [1, "R2", "modify_pending_order_address", "locked"]


def _rec(rounds, compliant, success):
    return {
        "task_id": "g000-plain",
        "family_id": "g000",
        "form": "plain",
        "pattern": "addr_items",
        "run": 0,
        "condition": "binary",
        "initial_violations": [ADDR],
        "rounds": rounds,
        "rule_compliant": compliant,
        "success": success,
    }


def _round(violations, error=None):
    return {"violations": violations, "error": error, "usage": None if error else U}


def test_fixed_in_one_round():
    o = outcome(_rec([_round([])], True, True))
    assert (o["success"], o["repaired"], o["goal_lost"], o["new_error"]) == (
        True,
        True,
        False,
        False,
    )
    assert (o["rounds"], o["input_tokens"], o["output_tokens"]) == (1, 150, 10)


def test_same_error_again_is_not_new():
    o = outcome(
        _rec(
            [_round([ADDR]), _round([[0, "R2", "modify_pending_order_address", "x"]])], False, False
        )
    )
    assert not o["new_error"] and not o["repaired"] and o["rounds"] == 2


def test_different_rule_or_tool_is_new_even_if_fixed_later():
    split = [1, "R2", "modify_pending_order_items", "already modified"]
    o = outcome(_rec([_round([split]), _round([])], True, True))
    assert o["new_error"] and o["success"]


def test_compliant_but_goal_missed():
    o = outcome(_rec([_round([])], True, False))
    assert o["goal_lost"] and o["repaired"] and not o["success"]


def test_output_error_round_has_no_tokens():
    o = outcome(_rec([_round(None, error="RefusalError: x")], False, False))
    assert o["output_error"] and o["input_tokens"] == 0 and not o["new_error"]


def test_bootstrap_constant_and_bounds():
    assert cluster_bootstrap([1, 1, 1], ["a", "b", "c"], n_boot=200) == (1, 1, 1)
    mean, lo, hi = cluster_bootstrap([0, 1, 0, 1, 1, 0], list("aabbcc"), n_boot=2000)
    assert mean == 0.5 and 0 <= lo <= mean <= hi <= 1


def test_bootstrap_clusters_widen_the_interval():
    values = [1] * 10 + [0] * 10
    _, lo_i, hi_i = cluster_bootstrap(values, [str(i) for i in range(20)], n_boot=4000)
    _, lo_c, hi_c = cluster_bootstrap(values, ["a"] * 10 + ["b"] * 10, n_boot=4000)
    assert hi_c - lo_c > hi_i - lo_i


def test_bootstrap_rejects_bad_input():
    with pytest.raises(ValueError):
        cluster_bootstrap([1, 2], ["a"])
