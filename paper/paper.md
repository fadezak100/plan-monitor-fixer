# Checking and Repairing Tool-Use Plans Against Business Rules: A Checker Helps, More Feedback Does Not

**Fadi Zaqout, Mohammad Zakout, Mazen El Sedfy** — CS846, Fall 2026

> Draft of Nov 17, 2026. Every number comes from `results/` and is reproduced by
> `scripts/analyze.py`. Related work (Section 2) is a stub for the team to fill in.

## Abstract

An LLM agent that plans a sequence of tool calls can break business rules that depend on
the order of the calls. We formalize the write tools and policy of the tau2-bench Retail
domain as a transition system, check each plan by simulating it, and feed the result back
to the model for repair. We compare four feedback conditions on the same failed plans:
binary ("the plan is invalid"), the violation with the full simulation trace, the violation
with only the causally relevant earlier steps (minimal history, our proposal), and
self-critique without a checker. On 600 initial plans from Claude Haiku 5.5 over 200
generated ordering-trap tasks, 36 plans (6%) broke a rule, all by changing an order's
address or payment method after modifying its items. Every checker condition produced a
rule-compliant plan in one round, against 42% for self-critique. But the conditions differ
in what they did to the customer's request: binary feedback led to a fully correct plan
in all 36 cases, full trace in 33, and minimal history in 28. In the remaining cases the
model deleted the rejected step instead of moving it, which the checker cannot see. An
exploratory ablation suggests the deletions come with the violation message and history,
not with naming the failing step. Our hypothesis that selected failure history helps
repair is not supported on this task set.

## 1. Introduction

Tool-using agents in customer service act under a written policy. Some rules constrain a
single call (return only delivered orders); others constrain the plan as a whole. In the
Retail policy, an order's items can be modified once, and afterwards the order cannot be
modified again, so an address change must come before the item change, and all item
changes must go into one call. A model can state each rule and still emit a plan that
breaks one because of the order in which the customer mentioned things.

A deterministic checker can simulate a plan before it runs and reject it. The question is
what to tell the model then. We ask:

1. Does a checker with feedback repair rule violations better than the model reviewing its
   own plan?
2. Does feedback that selects the causally relevant history help more than a bare verdict
   or the full trace?
3. Does repairing one error introduce another?

Our answers on this task set are yes, no, and "not a new rule violation, but a lost goal".

## 2. Related work

*To be written by the team.* The benchmark is tau2-bench (Sierra Research), the successor
of tau-bench (Yao et al., 2024); we use its Retail domain, database and policy at tag
`v2.0.0`. Relevant lines of work to cover: plan verification and repair for LLM planners
with external checkers, self-refinement and self-critique, and feedback granularity in
program repair.

## 3. Method

### 3.1 Setting: plan-then-execute

The model receives the customer's request, the authenticated user id, the list of
(tool, order) pairs the customer confirmed, the customer's profile, orders and products as
JSON, and the policy text. It outputs the complete ordered list of write calls as
structured output. Nothing is executed until the plan is accepted.

### 3.2 Formal model and checker

State holds orders (status, items, payments, address), the user's payment methods and
gift-card balances, the authenticated user and the confirmed actions. The seven Retail
write tools are actions with preconditions and effects. Five rules are encoded from
`policy.md`:

| Rule | Content |
|---|---|
| R1 | Cancel or modify only pending orders; return or exchange only delivered orders |
| R2 | Items can be modified or exchanged once per order; afterwards the order is locked |
| R3 | A replacement is an available item of the same product with a different option |
| R4 | Payment methods belong to the user; refunds go to the original method or a gift card; a gift card must cover its charge |
| R5 | Act only on the authenticated user's orders and only on confirmed actions |

`simulate(plan, state)` runs the plan step by step and returns, per step, the violations,
the state keys read and written, and the state changes, plus whether the task's goal holds
at the end. Goals are terminal-state conditions generated from the same specification as
the request and are never shown to the model.

The model follows `policy.md` where tau2's implementation is more permissive. The
differences are documented and tested; the one that matters here is that tau2 accepts an
address or payment change after an item modification, while the policy says the order can
no longer be modified.

### 3.3 Feedback conditions

All checker conditions report the first failing step only.

- **Binary:** "The plan breaks the store policy."
- **Full trace:** the failing step, the violated rule with its policy text, and every step
  of the plan with its state changes.
- **Minimal history (ours):** the failing step, the violated rule with its policy text, and
  only the earlier steps in the backward slice: steps that wrote a state key the failed
  precondition read, transitively.
- **Self-critique:** the model is asked to review its plan against the policy. It never
  sees the checker.

Each feedback message ends with the same instruction to output a corrected, complete plan.
A test asserts that feedback is identical with and without the goal and names no id outside
the plan and the orders it acts on.

### 3.4 Repair loop

Every condition starts from the same saved failed plan and conversation and appends the
feedback as a user turn, for at most two rounds. Checker conditions stop at the first plan
that breaks no rule. A rule-compliant plan that misses the goal is not repaired further,
because saying so would reveal the hidden goal. Self-critique always runs both rounds,
since stopping early would leak the checker's verdict.

### 3.5 Tasks

The planned set of adapted tau2 tasks produced no rule violations in pilot probes (0 of 75
plans with Claude Opus 5.5 at medium effort; 0 of 25 with Haiku 5.5 at low effort). We
therefore generated 100 task families from the tau2 Retail database. In each, only one
ordering or batching of the write calls is valid, and the customer mentions the actions in
a different order. Seven patterns cover address-after-items, payment-after-items, split
item changes, split exchanges, and combinations over one or two orders. Each family has a
**plain** form (one short message) and a **long** form (the same requests, in the same
order, scattered through a long chat with unrelated turns). Before a task is written, its
valid plan must pass the checker and tau2 and reach the goal, and its mention-order plan
must break a rule.

### 3.6 Protocol and metrics

One model, `claude-haiku-5-5` at effort `low`, with prompts, configuration and task set
frozen at git tag `frozen-v1` before any study run. Each of the 200 tasks was planned three
times (600 plans). Every plan that broke a rule was repaired under all four conditions.

A final plan is a **full success** if the checker finds no violation, the goal holds, and
tau2 executes every call and reaches a database on which the goal holds. We also report
**rule-compliant** final plans, **goal lost** (rule-compliant but the goal does not hold),
**new errors** (a repair round breaks a (rule, tool) pair the initial plan did not),
rounds, and tokens. Intervals are 95% percentile bootstrap intervals over 10,000 resamples
of task families, since plans from one family share a customer and orders. Comparisons
between conditions are paired on the failed plan.

### 3.7 Checker validation

The planned independent reference model was not written. The checker is validated against
the tau2 environment instead: for each task, every plan up to length three over an action
alphabet built from the valid and mention-order plans plus rule-specific perturbations
(split batches, bad replacements, other payment methods, unconfirmed orders). The checker
and tau2 must reject the same steps, except where the checker rejects for a documented
difference. On the 200 study tasks (300 sampled plans each) this gave **58,702 plans and 0
mismatches**; on the 25 adapted tasks, 24,439 plans and 0 mismatches.

## 4. Results

### 4.1 Initial plans

All 600 calls returned a well-formed plan. **36 plans (6%) broke a rule**, from 30 tasks in
27 families; 561 were full successes and 3 were rule-compliant but missed the goal.

![Initial error rate by pattern and form](figures/fig1_initial_errors.png)

*Figure 1. Share of initial plans that break a rule, by trap pattern and request form.*

- **One error type.** In all 36 plans the model changed an order's address or payment
  method after modifying its items (R2; two plans also broke R4). No plan split an item
  change or an exchange into two calls (0 of 150 plans on the two batching patterns).
- **Form.** Plain requests failed more often than long ones: 29 of 300 (10%) against 7 of
  300 (2%). The long form was built to be harder and was not.
- **Ground truth.** tau2 accepts 34 of the 36 failed plans, because it does not enforce the
  lock on address and payment changes. On these tasks the checker is what detects the error.

### 4.2 Repair

144 repairs (36 plans × 4 conditions), 180 calls, no refusals or invalid outputs.

![Repair outcomes by condition](figures/fig2_repair_outcomes.png)

*Figure 2. Outcome of each feedback condition on the 36 failed plans. The two lower rows
are exploratory (Section 4.3).*

| Condition | Full success | Rule-compliant | Goal lost | Rounds | Input tokens | Output tokens |
|---|---|---|---|---|---|---|
| Binary | 36/36 (100%) | 100% | 0% | 1.00 | 18,458 | 419 |
| Full trace | 33/36 (92%) [82, 100] | 100% | 8% [0, 18] | 1.00 | 19,027 | 349 |
| Minimal history | 28/36 (78%) [65, 89] | 100% | 22% [11, 35] | 1.00 | 18,887 | 407 |
| Self-critique | 15/36 (42%) [27, 57] | 42% [27, 57] | 0% | 2.00 | 37,389 | 532 |

Paired differences in full success:

| Comparison | Difference | 95% CI |
|---|---|---|
| Binary − minimal history | +22.2 pp | [+10.5, +35.0] |
| Binary − full trace | +8.3 pp | [0.0, +18.2] |
| Full trace − minimal history | +13.9 pp | [0.0, +27.0] |
| Minimal history − self-critique | +36.1 pp | [+13.9, +57.1] |
| Full trace − self-critique | +50.0 pp | [+29.7, +68.6] |
| Binary − self-critique | +58.3 pp | [+42.9, +73.0] |

**The checker helps.** Every checker condition reached a rule-compliant plan in one round.
Self-critique fixed 15 plans (13 in its first round, 2 in its second) and left 21 still
breaking the rule, at about twice the input tokens.

**More feedback did not help, and minimal history was worst among checker conditions.**
All 11 goal-lost repairs have the same shape: the model removed the rejected address change
and kept the item change (once it removed both). Binary feedback, which names no step,
always led to the reordered plan.

**No new rule violations.** No repair round broke a rule the initial plan had not broken.
The cost of repair appears as dropped requests, which the checker accepts and which the
loop cannot report without leaking the goal.

**Tokens.** Checker conditions differ by a few hundred input tokens (binary is 430 to 570
cheaper), since the 16–20k-token conversation dominates each call.

**By form.** Plain (29 plans): binary 100%, full trace 90%, minimal history 83%,
self-critique 31%. Long (7 plans): 100%, 100%, 57%, 86%. The long group is too small to
interpret alone.

### 4.3 Exploratory ablation (after the freeze)

To see which part of the feedback goes with the deletions, we ran two more variants on the
same 36 plans after the frozen runs. These were not pre-planned and are reported as
exploratory.

| Feedback | Contains | Full success | Goal lost |
|---|---|---|---|
| Binary | verdict | 36/36 | 0 |
| Failing step only | + which step failed | 36/36 | 0 |
| Minimal history, no policy text | + violation message, causal history | 21/36 (58%) [42, 74] | 15 |
| Minimal history (frozen) | + policy text of the rule | 28/36 (78%) [65, 89] | 8 |

Naming the failing step alone caused no deletions. They appear once the violation message
and history are shown, and removing the rule's policy text made them more frequent
(−19.4 pp, [−37.5, −2.6]), not less. Our first guess, that the policy sentence "afterwards
the order cannot be modified" reads as "this step is impossible", is therefore not
supported. A reading consistent with the data is that the violation message ("its one-shot
item change was already used, so modify_pending_order_address is no longer allowed") frames
the step as forbidden, while the policy text ("only once per order") gives the model what
it needs to see that order matters. We did not test this further.

### 4.4 Case study

Task `g012-plain`: the customer asks to switch a camera to another variant on a pending
order and then to ship the order to their office.

- **Initial plan:** `modify_pending_order_items`, then `modify_pending_order_address`. The
  checker rejects step 1 (R2: the order is locked after the item change). tau2 accepts both
  calls.
- **Binary feedback:** the model returns the address change first, then the item change.
  Full success.
- **Minimal history and full trace:** the model returns only the item change. No rule is
  broken, the customer's address request is silently dropped, and the loop stops.

## 5. Discussion

For a short plan with one misplaced step, the model needs to be told that something is
wrong, and nothing more: it re-reads the policy and reorders. Detailed feedback changed
the repair from "re-plan" to "patch the named step", and the cheapest patch for a rejected
step is to delete it. A checker that validates rules but not goals rewards that patch.

Two consequences for systems of this kind. First, a repair loop needs a check that the
repaired plan still does what the request asked, for example comparing the set of
(tool, target) pairs before and after, which does not require the hidden goal. Second,
feedback wording is part of the method: the same slice with and without one sentence moved
success by 19 points.

## 6. Limitations

- **One error type and short plans.** All 36 failed plans share one mistake and have two or
  three calls. On such plans minimal history and full trace differ by about one line, so
  this study cannot show what slicing buys on long plans with distant causes.
- **Small sample.** 36 failed plans from 27 families; the long form contributes 7. One
  repair attempt per plan and condition, so repair-level sampling noise is not separated.
- **One model, one effort level,** chosen because stronger settings produced no failures.
- **Generated tasks.** The tasks are templated and were not reviewed by hand; the adapted
  tau2 tasks did not elicit errors.
- **Policy versus environment.** The error the study rests on is enforced by `policy.md`
  and by our checker, and not by tau2. A reader who takes tau2's behaviour as ground truth
  would count 34 of the 36 initial plans as correct.
- **Validation.** The checker was validated against tau2, not against an independently
  written reference model, and the independent rule review is not signed off.
- **Exploratory results** in Section 4.3 were run after seeing the frozen results.

## 7. Reproduction

```bash
git clone --recurse-submodules <repo> && cd plan-monitor-fixer && git checkout frozen-v1
uv sync && cp .env.example .env            # add ANTHROPIC_API_KEY
uv run pytest
uv run python scripts/validate_checker.py tau2     # checker vs tau2 (about an hour)
uv run python scripts/gen_plans.py                 # 600 initial plans
```

The repair, analysis and figure scripts were added after the tag; run them from `main`:

```bash
uv run python scripts/run_repairs.py
uv run python scripts/run_repairs.py --conditions step_only minimal_no_policy --out runs/repair_exploratory
uv run python scripts/analyze.py && uv run python scripts/make_figures.py
```

`results/` holds the saved plans, repairs and outcomes behind every number above. Model
outputs are not deterministic, so a rerun will not reproduce the counts exactly.

## References

- Yao, S., Shinn, N., Razavi, P., Narasimhan, K. (2024). τ-bench: A Benchmark for
  Tool-Agent-User Interaction in Real-World Domains.
- Sierra Research. tau2-bench, tag `v2.0.0`. https://github.com/sierra-research/tau2-bench
