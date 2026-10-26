# Adapted tasks

One JSON file per task (schema: `src/planfix/tasks/schema.py`). Files here start as drafts
from `scripts/draft_tasks.py`; nothing with `review.status == "draft"` goes into an
experiment run.

## Reviewing a draft

1. **Request:** `request` must contain everything the plan needs from the customer. It is
   built from the tau2 user scenario (known info, reason for call, instructions). Add any
   detail the simulated user would only reveal when asked (e.g. which payment method to use).
2. **Goal:** every atom must follow from the request text plus the database. Drafts are
   derived from the gold run's end state, so they can over-specify. Example: `t000` fixes
   `payment_method_id` although the request never names one. Either add the payment
   preference to the request or set the field to `null`.
3. **Confirmations:** one entry per (tool, order) the customer agrees to.
4. **Rule tags:** the rules a plausible plan could break. `R2` means the task needs batching
   or ordering across one-shot actions.
5. Set `review.encoded_by`, `review.reviewed_by` (a different person) and `status: "reviewed"`.

## Variants (week 2)

For matched comparisons, each interacting task (`R2` tag) gets an `isolated` sibling with the
same `family_id` where only one rule matters (e.g. exchange one item instead of two). Name
them `t000-int.json` / `t000-iso.json`.

## Excluded tau2 tasks

4, 5, 7 (tau2 issue reports), 64 and 105 (gold plan fails in tau2), and all tasks that
transfer to a human agent.
