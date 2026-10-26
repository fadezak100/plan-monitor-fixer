# refspec — independent reference model (week 2, owner C)

A second implementation of the same rules, used to validate the checker by exhaustively
comparing verdicts on every plan up to length 3.

To be a meaningful check it must be written **independently**:

- Written by a teammate who did not write `planfix/model/` or `planfix/checker/`.
- Written from `policy.md` and `rules_review.md`, without reading `model/actions.py`.
- Must not import anything from `planfix.model` or `planfix.checker`. Share only the plan
  format (`list` of `{"name", "args"}`) and the rule ids R1–R5/WF.
- Prefer a different style (e.g. declarative precondition tables over a dict-based state).

Interface expected by the diff harness: `check(plan, initial_db_json, user_id, confirmations)
-> list[tuple[step, rule_id]]`.
