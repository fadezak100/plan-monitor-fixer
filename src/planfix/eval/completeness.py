"""Compare a plan with the task's reference plan (no API calls).

For the generated tasks, data/tasks_gen_plans.json holds the generator's valid plan per
family. A plan is `identical` to it, `reordered` (the same calls in another order), or
`different` (a call is missing, extra, or has other arguments). Item lists are compared as
(old item, new item) pairs, so the order of items inside one call does not matter.
"""

from __future__ import annotations

import json
from collections import Counter


def _key(call: dict) -> str:
    args = dict(call["args"])
    if "item_ids" in args and "new_item_ids" in args:
        args["item_pairs"] = sorted(zip(args.pop("item_ids"), args.pop("new_item_ids")))
    elif "item_ids" in args:
        args["item_ids"] = sorted(args["item_ids"])
    return json.dumps([call["name"], args], sort_keys=True)


def reference_match(calls: list[dict], reference: list[dict]) -> str:
    """`calls` and `reference` are lists of {"name": ..., "args": {...}}."""
    got, ref = [_key(c) for c in calls], [_key(c) for c in reference]
    if got == ref:
        return "identical"
    return "reordered" if Counter(got) == Counter(ref) else "different"
