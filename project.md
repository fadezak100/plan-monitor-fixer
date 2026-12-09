# Agentic Tool-Use Plans Monitor and Fixer

**Team:** Fadi Zaqout, Mohammad Zakout, Mazen El Sedfy — CS846, Fall 2026

## Research question

When an LLM agent plans a sequence of tool calls, does a deterministic checker that
simulates the plan against formalized business rules — and feeds back *selected*
failure history — help the model repair rule violations, especially when several rules
interact? And does repairing one error introduce another?

## Decisions

| Decision | Choice |
|---|---|
| Benchmark | `sierra-research/tau2-bench` Retail, tag `v2.0.0` (commit `989d328`), git submodule |
| Model | `claude-haiku-5-5`, effort `low`, via the Anthropic API for the whole study (current models do not accept temperature); no server-side fallbacks, refusals are logged. Chosen Nov 17 from the Nov 2 probes: Opus 5.5 medium broke no rules in 75 plans, Haiku 5.5 low broke rules in 7–8% of plans on the generated trap tasks |
| Feedback conditions | Binary · Violation + full trace · Violation + minimal history (ours) · Self-critique (optional) |
| Checker validation | Independent Python reference model (`refspec`) + exhaustive bounded-plan differential test |
| Execution mode | Plan-then-execute: model gets the relevant DB slice and user confirmations up front and emits the full plan of write calls |

## 1. System overview

```
Task (request + DB snapshot + confirmations)
        │
        ▼
   Planner LLM ──► Plan = ordered list of write tool calls (JSON)
        │
        ▼
   Checker (simulates plan on formal model)
        ├─ valid + goal reached ──► execute in τ-bench env ──► score
        └─ violation ──► Feedback generator (binary | full | minimal)
                              │
                              ▼
                       Repair LLM (≤ 2 rounds) ──► back to Checker
```

## 2. Formal model (finite-state transition system)

**State:** orders (status, items, payment method), user payment methods and gift-card
balances, per-order flags (items modified / exchanged), authenticated user, set of
confirmed actions.

**Actions (tool subset):** `cancel_pending_order`, `modify_pending_order_items`,
`modify_pending_order_address`, `modify_pending_order_payment`,
`exchange_delivered_order_items`, `return_delivered_order_items`, `modify_user_address` —
each with explicit preconditions (state read) and effects (state written). Effects mirror
tau2's implementation; deliberate differences (where the model follows `policy.md` over
tau2) are listed in `src/planfix/model/actions.py` and tested.

**Rules** (from Retail `policy.md`):

| ID | Rule | Interacts with |
|---|---|---|
| R1 | Status gating: cancel/modify only *pending*; return/exchange only *delivered* | R2 |
| R2 | One-shot: item modify/exchange **once per order**, so all items must be batched | R3, R4 |
| R3 | Replacement must be the same product, a different option, and available | R2 |
| R4 | Payment: refund to original method or gift card; gift card must cover price difference | R2 |
| R5 | Authentication and explicit user confirmation before any write | all |

**Goal predicate:** per-task terminal-state condition, written by hand **from the
disclosed user request only, never from hidden gold actions**.

## 3. Checker and feedback

- `simulate(plan, state0)` → per-step trace `(step, action, pre-state, post-state)`,
  first violation, goal satisfied at end. Deterministic, no LLM.
- **Binary:** "Plan is invalid."
- **Full trace:** violated rule + failing step + every step with its state diff.
- **Minimal history (ours):** violated rule + failing step + only the steps that
  causally matter — backward slice from the failed precondition's read-set through
  earlier steps' write-sets.
- **Self-critique (optional):** model reviews its own plan, no checker.
- A leakage test asserts feedback never contains gold-only information.

## 4. Tasks

- 40–50 Retail tasks adapted from the pinned tau2 commit into a schema: request, DB
  slice, confirmations, goal predicate, rule tags, `family_id`.
- **Matched variants:** each base task has an **isolated** version (one rule matters)
  and an **interacting** version (2+ rules matter together); shared `family_id` for
  clustering.
- **Pilot set:** ~8 extra tasks, excluded from the main set, used to finalize prompts.
- **Independent rule review:** the teammate who did *not* encode a rule checks it
  against `policy.md`; sign-off recorded in `rules_review.md`.

## 5. Experiment protocol

1. **Initial plans:** each task × 3 runs; save all plans, initial errors, tokens.
2. **Repairs:** every feedback condition runs from the **same saved failed plan**,
   ≤ 2 repair rounds.
3. **Ground truth:** success = checker finds no violation and goal holds, **and**
   executing in the tau2 env gives the expected DB state.
4. **Metrics:** initial error rate · full success · new errors introduced by repair ·
   repair rounds used · input/output tokens.
5. **Statistics:** paired comparisons between conditions on the same failed plans;
   bootstrap CIs clustered by `family_id`; isolated vs. interacting reported separately.

## 6. Checker validation

- `refspec/`: a separately written model of the rules that shares no code with the
  checker (written by a different teammate).
- Enumerate every plan up to length k (k = 3) over each task's grounded actions; checker
  and `refspec` verdicts and violated rules must match exactly.
- Execute a sample in the tau2 env to find rules tau2 enforces differently; document
  every deliberate difference.

## 7. Repo layout

```
plan-monitor-fixer/
├── pyproject.toml / uv.lock     # Python 3.12 via uv; tau2 is a submodule pinned at v2.0.0
├── README.md  project.md  .env.example  .gitignore
├── configs/                     # model id, temperature, k, repair budget, conditions
├── src/planfix/
│   ├── model/      state.py actions.py rules.py goals.py
│   ├── checker/    simulate.py
│   ├── feedback/   binary.py full_trace.py minimal.py
│   ├── agent/      llm.py planner.py repair.py prompts/
│   ├── tasks/      schema.py adapt.py
│   ├── eval/       tau_oracle.py metrics.py stats.py
│   └── refspec/    independent reference model
├── data/tasks/  data/pilot/     # adapted task JSONs (released)
├── runs/                        # saved plans and logs (gitignored, archived)
├── scripts/                     # pilot, gen_plans, repair, validate_checker, analyze
├── tests/
└── paper/
```

## 8. Five-week schedule (Oct 26 – Nov 29, 2026)

**Roles:** **A** = formal model, checker, feedback · **B** = tasks, rule review, tau2
ground truth · **C** = LLM runner, `refspec` validation, statistics.
`refspec` and the checker must be written by different people.

### Week 1 (Oct 26 – Nov 1): Foundations

| Owner | Work |
|---|---|
| A | State/action model (pre/effects for the 7 write tools); encode R1–R5; unit tests per rule |
| B | Pin tau2-bench, confirm Retail imports; task schema; pick ~55 candidate tasks; adapt first ~15 |
| C | Repo setup (uv, Python 3.12, configs, tests); LLM client with token logging; plan JSON schema; planner prompt draft |

**Done when:** tau2 runs locally, R1–R5 pass unit tests, 15 tasks adapted, planner
returns a well-formed plan for one task.

### Week 2 (Nov 2 – 8): Checker, feedback, validation

| Owner | Work |
|---|---|
| A | `simulate()` with trace, violations, goal check; binary / full / minimal (slicing) feedback; leakage test |
| B | Finish 40–50 tasks with matched isolated/interacting variants + ~8 pilot tasks; cross-review rules vs `policy.md`; tau2 ground-truth scorer |
| C | Independent `refspec`; harness enumerating all plans up to length 3 and diffing verdicts; repair prompt draft |

**Done when:** checker and `refspec` agree on **every** plan up to length 3; all tasks
adapted and reviewed; oracle scores gold plans as successful.

### Week 3 (Nov 9 – 15): Pilot, freeze, initial plans

| Owner | Work |
|---|---|
| All | Mon–Tue: run pilot, check the model makes enough errors, tune prompts |
| All | Wed: freeze prompts, config, model ID (git tag `frozen-v1`) |
| C | Wed–Fri: generate initial plans (tasks × 3 runs); save all plans and tokens |
| A + B | Check all initial plans and score in tau2; record initial error rates |

**Done when:** prompts frozen, all initial plans saved, initial error rate known for
isolated vs. interacting. If too few plans fail, add interacting tasks or switch to a
smaller model tier **before** the freeze.

### Week 4 (Nov 16 – 22): Repair runs and scoring

| Owner | Work |
|---|---|
| C | Run every feedback condition on the same saved failed plans, ≤ 2 repairs; reruns |
| A | Count repair-introduced errors; investigate odd checker behaviour |
| B | Score all final plans in tau2; manually spot-check checker/tau2 agreement |
| C | Metrics and cluster-bootstrap code (by `family_id`) |

**Done when:** full results table complete (initial errors, success, new errors after
repair, repair rounds, tokens per condition and task type).

### Week 5 (Nov 23 – 29): Analysis, write-up, release

| Owner | Work |
|---|---|
| C | Paired comparisons with clustered CIs; isolated vs. interacting; figures |
| A | Case studies: where minimal history helped and where repair introduced a new error |
| B | Release cleanup: tasks, checker, `refspec`, README, reproduction instructions |
| All | Paper: method, results, limitations; submit by Sat Nov 29 |

### Critical path and cut list

Critical path: **checker + `refspec` agree (W2) → prompt freeze (W3 Wed) → repair runs
(W4)**.

If behind, cut in this order: (1) self-critique baseline, (2) tasks 50 → 40,
(3) validation plan length 3 → 2, (4) runs per task 3 → 2 (last resort).

## 9. Week 1 status (Oct 26)

Done:
- Repo, uv/Python 3.12, tau2 v2.0.0 submodule (Retail imports, 114 tasks).
- Formal model (7 write tools), rules R1–R5 + WF, `simulate()` with per-step read/write sets.
- 55 tests: per-rule unit tests; gold plans agree with tau2 (same end state); split
  one-shot plans rejected by both at the same step; documented differences tested.
- `data/candidates.csv`: 98 usable tasks (excl. 4, 5, 7, 64, 105, human transfers), 23 with
  R2 interaction potential. Model accepts all 98 gold plans.
- 15 draft tasks in `data/tasks/` (10 interacting, 5 simple). **All still `draft`.**
- Plan schema (structured outputs), LLM client with token/request logging, planner prompt,
  `scripts/plan_one.py` smoke test.
- **Live dry run (Oct 26):** one planning call per draft task with `claude-opus-5-5`, effort
  `medium`. All 15 plans were well-formed and rule-compliant (checker and tau2 agree);
  13/15 met their goal. Calls used about 2–17k input tokens, 50–560 output tokens, and
  the 5.4k-token system prompt was cached.
  - Bug found and fixed: the SDK's schema transform dropped the `tool` const, so step
    variants were indistinguishable to the grammar and address steps came back with
    another tool's arguments. `tool` is now a one-value enum, listed first; the LLM wrapper
    validates after logging, so invalid outputs raise `InvalidOutputError` and are logged.
  - Both goal failures were goal over-specification, not planner errors: `t038` (cancel
    reason not stated in the request) and `t098` ("the other card" is ambiguous). Notes are
    in each task's `review.notes`; the cancel goal's `reason` is now optional.

Open (carry into week 2):
- Human review of the 15 drafts. Goals over-specify payment methods and reasons (`t000`,
  `t038`, `t098`).
- Fill in `rules_review.md` encoder/reviewer names.

Design notes from week 1:
- **Confirmations narrow the plan.** Listing confirmed (tool, order) pairs tells the model
  which tools to use on which orders. Batching, ordering, item choice and payment choice are
  still open, and that is where R2–R4 errors happen.
- **Address+items ordering is an interacting case for free.** policy.md locks an order after
  item modification, so the address must change first; tau2 accepts either order.
- **The model may rarely fail on its first plan.** The dry run had zero rule violations. If
  the pilot confirms this, there is little to repair; options are harder task variants,
  dropping the listed confirmations, or a smaller model tier (team decision, Week 2 pilot).

## 10. Week 2 status (Oct 27)

Done:
- **Feedback** (`src/planfix/feedback/`): binary, full trace, and minimal history. Minimal
  history is a backward slice: start from the keys whose values failed the precondition,
  keep each earlier step that wrote one of them, add its reads. All three report the first
  failing step only (with every violation on it), so conditions differ only in history.
- **Leakage test** (`tests/test_feedback.py`): on rejected variants of every task's gold
  plan, feedback is identical with and without the goal, and names no id outside the plan
  and the orders it acts on.
- **tau2 scoring** (`eval/tau_oracle.py: score`): success = tau2 runs every call without
  error **and** the goal holds on tau2's DB. This replaces the planned DB-hash comparison,
  since relaxed goals (no payment method, no cancel reason) allow several correct end
  states. All gold plans score as successes.
- **Repair loop** (`agent/repair.py`): append-only conversation (earlier answers, thinking
  blocks included, are sent back unchanged), ≤ `max_repairs` rounds. Checker conditions stop
  once no rule is broken; a compliant plan that misses the goal is not repaired (that would
  reveal the goal). Self-critique never sees the checker and always runs every round.
- **Validation harness** (`eval/validate.py`, `scripts/validate_checker.py`): per-task action
  alphabet (gold calls, split batches, bad replacement items, other payment methods, other
  cancel reason, single-item returns, cancels on unconfirmed orders), every plan up to
  length k. The alphabets reach all five rules.
  - `refspec` mode: exact (step, rule) match. Waiting on `refspec`.
  - `tau2` mode, k = 3, all plans: **24,439 plans over all 25 tasks, 0 mismatches**
    (a step the checker rejects only for a documented difference ends the comparison for
    that plan). This checks the checker against tau2; it does not replace `refspec`.
- **Error-rate probe** (`scripts/probe_error_rate.py`): tasks × runs under one setting
  (`--model`, `--effort`, `--hide-confirmations`). Not run yet (costs API credits).
- **10 new interacting drafts**: t037, t041, t072, t096, t099, t101, t102, t104, t109, t111
  (skipped near-duplicates 42, 97, 112). 25 tasks total, all still `draft`.

Open:
- `refspec/` (a teammate who did not write the checker), then the refspec comparison.
- Human review of 25 drafts; most goals fix a payment method the request does not name.
- Isolated variants (`tNNN-iso.json`) for the 20 interacting tasks; pilot set.
- Run the error-rate probe and choose the setting before more tasks are written.
- Repair prompt wording is the feedback text plus one instruction; tune in the pilot.

## 11. Week 3 status (Nov 17)

Decisions (frozen at git tag `frozen-v1`):
- **Model:** `claude-haiku-5-5`, effort `low`. In the Nov 2 probes Opus 5.5 medium broke no
  rule in 75 plans and Haiku broke none on the 25 hand-drafted tasks, so neither gave
  anything to repair.
- **Main task set:** the 200 generated ordering-trap tasks in `data/tasks_gen` (100 families,
  each in a plain and a long-context form; 7 patterns). The hand-drafted `data/tasks` and
  `data/tasks_auto` are not part of the study. The plain/long pair replaces the planned
  isolated/interacting pair; `family_id` still clusters the two forms.
- The Nov 2 probes on these tasks (one run each) served as the pilot. Prompts were not
  changed afterwards.

Done:
- `scripts/gen_plans.py`: tasks × 3 runs, each plan checked on the model and scored in tau2,
  saved with its conversation to `runs/initial/plans.jsonl` (resumable; `--summary` reports).
- **Initial plans: 600 plans, 0 refusals or invalid outputs.**

| | Plans with a rule violation |
|---|---|
| All | 36/600 (6%) |
| Plain form | 29/300 (10%) |
| Long form | 7/300 (2%) |
| `addr_items` | 23/120 (19%) |
| `two_orders` | 9/90 (10%) |
| `addr_batch` | 2/90 |
| `addr_pay_items` | 1/60 |
| `pay_items` | 1/90 |
| `batch_items`, `batch_exchange` | 0/150 |

- The 36 failed plans come from 30 tasks in 27 families. 561/600 plans are full successes;
  3 rule-compliant plans miss the goal (all long form). No plan passes the checker and is
  rejected by tau2.
- Tokens: 7.7M input, 3.2M cache read, 0.35M output.

Findings to carry into the paper:
- **Every failure is the same error:** an address or payment change placed after the item
  modification on the same order (R2; two plans also break R4). No plan split a batch.
- **tau2 accepts 34 of the 36 failed plans.** The address-after-items lock comes from
  `policy.md` and is a documented difference from tau2, so on these tasks the checker, not
  tau2, is what detects the error.
- **Long context lowered the error rate** (2% vs 10%), the opposite of what the long form
  was built for.

Open:
- Checker-vs-tau2 validation on the trap tasks: finished later the same day, see section 12.
- `refspec`, rule sign-off in `rules_review.md`, and human spot-check of the generated tasks.
- Week 4: repair runner over the 36 saved failed plans (4 conditions, ≤ 2 rounds), metrics,
  cluster bootstrap. Risk: the failed plans are short (2–3 calls) and share one fix, so all
  conditions may repair nearly all of them and differ mainly in tokens.

## 12. Week 4 status (Nov 17)

Done:
- `scripts/run_repairs.py`: every condition runs from the same saved failed plan and
  conversation, ≤ 2 rounds; each round is checked, the final plan is scored in tau2.
  Results in `runs/repair/results.jsonl` (resumable).
- `eval/metrics.py`, `eval/stats.py`, `scripts/analyze.py`: per-repair outcomes, cluster
  bootstrap by `family_id` (10,000 resamples, percentile 95% CI), paired differences;
  per-repair rows in `runs/repair/outcomes.csv`. 8 new tests.
- **Repair runs: 36 failed plans × 4 conditions = 144 repairs, 180 API calls, no refusals or
  invalid outputs, none near the token cap.** Tokens: 2.4M input, 1.0M cache read, 61k output.

- **Checker vs tau2 on the main set** (`scripts/validate_checker.py tau2`, k = 3, 300 sampled
  plans per task): **58,702 plans over all 200 trap tasks, 0 mismatches.** The action
  alphabet comes from the generator's saved valid and mention-order plans.

Results (36 failed plans, 27 families; 95% CI clustered by family):

| Condition | Full success | Rule-compliant | Compliant but goal lost | Rounds | Input tokens | Output tokens |
|---|---|---|---|---|---|---|
| Binary | 100% | 100% | 0% | 1.00 | 18,458 | 419 |
| Full trace | 92% [82, 100] | 100% | 8% [0, 18] | 1.00 | 19,027 | 349 |
| Minimal history (ours) | 78% [65, 89] | 100% | 22% [11, 35] | 1.00 | 18,887 | 407 |
| Self-critique | 42% [27, 57] | 42% [27, 57] | 0% | 2.00 | 37,389 | 532 |

Paired differences in full success on the same failed plans:

| Comparison | Difference | 95% CI |
|---|---|---|
| Binary − minimal history | +22.2 pp | [+10.5, +35.0] |
| Binary − full trace | +8.3 pp | [0.0, +18.2] |
| Full trace − minimal history | +13.9 pp | [0.0, +27.0] |
| Minimal history − self-critique | +36.1 pp | [+13.9, +57.1] |
| Full trace − self-critique | +50.0 pp | [+29.7, +68.6] |
| Binary − self-critique | +58.3 pp | [+42.9, +73.0] |

By form: plain (29 plans) binary 100%, full trace 90%, minimal 83%, self-critique 31%;
long (7 plans) binary 100%, full trace 100%, minimal 57%, self-critique 86%. The long
group is too small to read on its own.

Findings:
- **The checker matters; the feedback detail did not help.** Every checker condition
  produced a rule-compliant plan in one round. Self-critique fixed 15 of 36 (13 in its
  first round, 2 in its second) at twice the input tokens.
- **Detailed feedback made the model delete the failing step instead of moving it.** All 11
  goal-lost repairs (8 minimal history, 3 full trace) dropped the address change and kept
  the item change; one dropped both. Binary feedback, which names no step, always led to the
  reordered plan. A likely cause is the rule text shown with the violation ("afterwards the
  order cannot be modified or cancelled anymore"), which reads as "this step is impossible".
  Not tested.
- **The checker cannot see this.** A plan that drops a step breaks no rule, and the repair
  loop stops on the first compliant plan because revealing an unmet goal would leak it.
- **No repair introduced a new error** (no (rule, tool) violation that was not in the
  initial plan), so the "does repair introduce errors" question gets a negative answer on
  this set, with the goal-lost repairs as the cost instead.
- Token differences between checker conditions are small (binary is 430–570 input tokens
  cheaper), because the 16–20k-token conversation dominates.

Limits:
- 36 failed plans from one error type (address or payment change after the item change),
  2–3 calls long. Minimal history and full trace differ by one line on such plans, so this
  set cannot show what slicing buys on long plans.
- One model at one effort level; tau2 accepts 34 of the 36 initial plans (see section 11).

Open:
- `refspec`, rule sign-off, human spot-check of generated tasks (unchanged).
- Week 5: figures, case studies (the goal-lost repairs), paper.

## 13. Week 5 status (Nov 17)

Done:
- **Exploratory ablation** (after the freeze; `feedback/exploratory.py`,
  `runs/repair_exploratory/`): two more feedback variants on the same 36 failed plans.

| Feedback | Full success | Goal lost |
|---|---|---|
| Binary (frozen) | 36/36 | 0 |
| Failing step only | 36/36 | 0 |
| Minimal history without the rule's policy text | 21/36 | 15 |
| Minimal history (frozen) | 28/36 | 8 |

  Naming the failing step causes no deletions; they come with the violation message and
  history. Removing the policy text made them more frequent (−19.4 pp, CI [−37.5, −2.6]),
  so the week 4 guess that the policy sentence causes the deletions is wrong.
- **Figures:** `scripts/make_figures.py` → `paper/figures/` (initial errors by pattern and
  form; repair outcomes by condition).
- **Paper draft:** `paper/paper.md` (method, results, case study, discussion, limitations,
  reproduction). Related work is a stub.
- **Released results:** `scripts/export_results.py` → `results/` (plans, repairs, outcomes;
  no raw API logs), so the numbers can be checked without API access.

Open, for the team before Nov 29:
- Related work section and a read-through of the draft; convert to the course format.
- Rule sign-off in `rules_review.md`; hand spot-check of a sample of generated tasks.
- `refspec` was not written; the paper states the tau2 comparison as the validation.
- Archive `runs/` (93 MB, gitignored: raw API logs and conversations) outside the repo.

## 14. Completeness check (Dec 7, after the report)

Post-freeze and exploratory, like the section 13 ablation. The frozen config, prompts and
results are unchanged.

- **Check** (`checker/coverage.py`): a plan is complete if it has a call for every
  confirmed (tool, target) pair. The pairs are in the planner prompt, so the check does not
  use or reveal the goal. It looks at which actions are present, not at their arguments.
- **On the saved plans, no model** (`scripts/analyze.py`, last section): the check flags 0 of
  730 full successes and 26 of 26 goal-lost repairs (frozen + ablation). It does not flag
  the 3 initial plans that missed the goal: they have every confirmed action with a wrong
  argument. Against the generator's reference plans, 729 of the 730 successes are identical
  and 1 has the same calls in another order.
- **In the repair loop** (`agent/repair.py`, conditions `full_trace_coverage` and
  `minimal_history_coverage`; `runs/repair_coverage/`, 72 repairs, no refusals or invalid
  outputs): a rule-compliant repair that leaves out a confirmed action gets one more round
  that names the missing action.

| Condition | Full success | Dropped a step in round 1 | Restored in round 2 |
|---|---|---|---|
| Full trace (frozen) | 33/36 | 3 | n/a |
| Full trace + check | 36/36 | 3 | 3 |
| Minimal history (frozen) | 28/36 | 8 | n/a |
| Minimal history + check | 31/36 | 11 | 6 |

  9 of 14 dropped steps were restored, always in the valid order. The 5 that were not
  (all minimal history; 3 `two_orders`, 1 `addr_items`, 1 `addr_batch`) returned the same
  plan again. No repair broke a rule in round 2. Minimal history + check against frozen
  minimal history is +8.3 pp, CI [-2.9, +20.5]: the first round is a new sample and dropped
  11 steps where the frozen run dropped 8. Mean input tokens: full trace + check 20.2k,
  minimal history + check 24.9k (frozen: 19.0k and 18.9k).
- The check uses the second and last repair round, so a plan that needs both a rule fix
  and a restored step has no round left. That did not happen here.

The report (`paper/report.tex`) covers this and the second experiment in its section
"Exploratory Follow-up" (added Dec 8). The older draft `paper/paper.md` does not.

## 15. Second experiment (Dec 8)

Why: the first study had one trap per task, plans of 1 to 3 calls, 36 failed plans, and every
failure was R2. `scripts/generate_v2_tasks.py` builds 146 families (plain + long, 292 tasks,
`data/tasks_v2/`) from blocks on different orders of one customer, with the requests
interleaved: `r2` (the v1 single-order traps), `bal` (a gift-card charge that the balance
covers only after a refund from another order; the task sets the starting balance; in half
of them the customer says the refund covers the charge), `omit` (a confirmed request the
policy never allows, R1), `fill` (ordinary actions). Tiers: 90 composite, 26 balance,
30 must-omit. Reference plans are 2 to 8 calls (mean 3.8); the mention-order plans 3 to 11.

Code changes: R6 (gift card balance) split out of R4; `AdaptedTask.gift_card_balances` and
`tau_oracle.task_db`; `coverage.applicable` (the completeness check skips requests the
starting status rules out); conditions `binary_coverage` and `full_trace_coverage_state`
(omission feedback plus the simulation of the plan as it stands); `run_repairs.py` also
repairs plans that leave out a confirmed action (`experiment.repair_omissions`); 3 rounds.
Config `configs/experiment_v2.yaml`. Not frozen with a tag: the task set and the eighth
condition were changed after two pilots of 20 families (`runs/v2_pilot`, not reused).

Checker vs tau2 on the new tasks: 4,380 sampled plans, 0 mismatches.

Results, Haiku 5.5 low effort, 876 initial plans (`scripts/analyze_v2.py`, `results/v2_*`):

* Initial: 77% success, 9% violation (80 plans, 49 families; R2 73, R1 5, R2+R4 2),
  13% omission (116 plans, 29 families), 1% other. No R6 violation: on balance tasks the
  model leaves the charge out instead of misordering it. Unstated dependency: 88/90 plans
  omit, 0 succeed. Stated: 92% success plain, 64% long.
* Violations (80 plans), full success: binary 95%, full trace 76%, minimal history 62%,
  self-critique 41%; with the completeness check 95 / 89 / 80%; full trace + check + state
  96%. binary - minimal +32.5 pp [+21.3, +44.2], binary - full +18.8 [+9.5, +29.3].
  This repeats the first study on more than twice as many plans.
* Omissions (116 plans): the rule checker gives no signal (0%). Self-critique 6%. Naming
  the missing action: 14 to 16%, and 93 to 97 of 116 repairs return the same plan every
  round. Naming it and showing the simulated state: 85% [72, 98] (99/116; 28/28 stated,
  71/88 unstated), +70 pp over the check alone [+56, +84].
* Cost: 3,291 API calls, $6.55.

Medium-effort arm (`configs/experiment_v2_medium.yaml`): stopped after 149 of 876 initial
plans when the API credit ran out. Those 149 are the first families in id order, which are
all balance tasks, so they are not comparable with the low-effort totals. Rerunning the same
commands resumes it.

## 16. Planned third run: tau2 Airline (planned Dec 8, not started)

Why: review feedback asked for more than one benchmark. Everything so far is tau2 Retail.
The checker is a hand-written model of one domain, so a new domain means a new model, task
generator and validation. Airline ships in the tau2 submodule already (`v2.0.0`: 500 users,
2,000 reservations, 300 flights, 50 tasks, 6 write tools), so the harness, scoring and
statistics carry over. It is the same benchmark, so it answers "more than one domain", not
"more than one benchmark".

Purpose: a frozen replication of the two findings on a domain with different rules.
Hypotheses, fixed before the run:

* H1 (violations): full success is ordered binary >= full trace >= minimal history.
* H2 (omissions): full trace + check + state repairs more than full trace + check.

Scope: the five write tools on existing reservations (`cancel_reservation`,
`update_reservation_flights`, `update_reservation_baggages`,
`update_reservation_passengers`, `send_certificate`). `book_reservation` is out of scope
for this run (it needs flight search and pricing).

Rules from `policy.md` (A2, A5, A6 and the lock in A1 depend on earlier steps):

| Rule | Content |
|---|---|
| A1 | No cabin change once a segment has flown; a cancelled reservation cannot be changed |
| A2 | Basic economy flights cannot be changed; a cabin change keeps the flights. So for a basic economy reservation the cabin upgrade must come first, in its own call |
| A3 | Cancel only if booked within 24 h, cancelled by the airline, business cabin, or insured with a covered reason |
| A4 | Passenger count is fixed; bags can be added, not removed; no insurance after booking |
| A5 | Payment methods belong to the user; flight changes use one gift card or credit card, never a certificate; a gift card must cover its charge |
| A6 | Compensation only for silver/gold, insured or business; $100 x passengers for a cancelled flight; $50 x passengers for a delayed flight, and only after the reservation was changed or cancelled |
| A7 | Act only on the user's own reservations and on confirmed actions |

Trap kinds (checked against the code and database on Dec 8):

* Unlock trap (A2): basic economy reservation; the customer asks for a new flight and,
  later in the message, an upgrade. Valid: upgrade, then change flights. 400 basic economy
  reservations have no departed segment; 227 users have one plus another open reservation.
  tau2 does not enforce this ("the API does not check"), as with the Retail lock.
* Compensation order (A6): delayed flight, eligible customer, asks for compensation and a
  change. Valid: change, then certificate. Only 9 eligible reservations exist, so the task
  must set the flight status, the way v2 tasks set gift card balances.
* Refund, then charge (A5): a cabin downgrade or cheaper flight refunds the difference to a
  gift card at once (`_payment_for_update` subtracts a negative amount); a later charge on
  that card is covered only after it. Stated and unstated variants, as in v2. Note that
  `cancel_reservation` does NOT credit the gift card (policy: refund in 5 to 7 business
  days), so the Retail version of this trap does not carry over.
* Impossible request (A3, A4): cancelling an uninsured economy reservation older than 24 h,
  removing a bag, adding insurance, changing the passenger count. The valid plan omits it.
* Filler: passenger name correction, added bags.

Steps and gates:

0. Read tau2's own Airline tasks for how a combined cabin-and-flight call is treated, and
   fix A2 accordingly before modelling. Open question, decides the unlock trap.
1. `planfix/domains/airline`: state, actions, rules, tau2 adapter. The Retail code is
   domain-specific today (`model/actions.py`, `state.from_tau2_db`, `tau_oracle`), so this
   needs a small domain interface. Gate: 0 unexplained mismatches against tau2 on bounded
   plans, differences documented.
2. Generator and tasks: about 120 families x plain/long. Gate: every reference plan passes
   checker and tau2 and reaches the goal; every trap plan breaks the expected rule.
3. Pilot: 20 families, not reused. Gate: enough failures to repair (the Retail tau2 tasks
   gave none). If the model does not fail, change the tasks now, not after the freeze.
4. Freeze prompts, config and tasks under a git tag.
5. Run: Haiku 5.5 low effort, 3 plans per task (about 720), the same 8 conditions, 3 rounds.
6. Analyse with the v2 script; report H1 and H2 with intervals clustered by family.

Cost: v2 cost $6.55 for 876 plans and their repairs. Airline prompts carry reservation and
flight data, so estimate $6 to $12; cap $20. Blocked on API credit (exhausted Dec 8; the
medium-effort Retail arm stopped for the same reason). Steps 0 to 2 need no API calls.

### Status before the run (Dec 8, written before the freeze tag `frozen-airline`)

Built: `src/planfix/airline/` (model with rules A1-A7, goals, task format, tau2 bridge,
plan schema, prompts, validation), `src/planfix/domain.py` (planning, repair and the
scripts work on either domain; `domain: airline` in the config),
`scripts/generate_airline_tasks.py`, `scripts/validate_airline.py`,
`configs/experiment_airline.yaml`, `tests/test_airline.py`.

Differences from the plan above:

* Step 0 settled: tau2's own Airline task 32 upgrades a basic economy reservation and
  changes its flights in two calls, and tasks 15 and 16 change cabin and flights of a
  non-basic reservation in one call. So A2 looks at the cabin the reservation has when the
  call is made.
* No refund-then-charge trap. The policy does not say that a refund from a cheaper cabin
  reaches a gift card at once, so a plan that waits would not be wrong.
* Added a lock trap (A2): downgrade to basic economy, then another flight date. Valid:
  flights first, or both in one call.
* One tool changes cabin and flights, so the two are confirmed as separate actions, and the
  completeness check for Airline looks at what the simulated steps did, not at tool names.
* The compensation trap sets the flight's status to delayed in the task (only 9
  reservations in the database have a delayed flight and an eligible customer).

Task set: 136 families x plain/long = 272 tasks (`data/airline_tasks`,
`data/airline_plans.json`): 34 unlock, 28 lock, 34 comp, 40 mixed (two traps). Reference
plans 2 to 5 calls. Checker vs tau2: 54,400 sampled plans, 0 mismatches; on plans both
accept, the final states (cabins, flights, prices, passengers, bags, payments, gift card
balances, certificates) are equal.

Pilot (`configs/experiment_airline_pilot.yaml`, 16 families from other customers, 96 plans,
not reused; $0.46): 66% success, 10% rule violations, 24% omissions. All omissions are the
unlock trap: the model upgrades the cabin and leaves the flight change out (17 of 18 plans
in the unlock tier). 6 of the 10 violations were a malformed cabin string ("basic economy").
Repairs in the pilot, full success: violations (10 plans) binary 10, full trace 9, minimal
history 8; omissions (23 plans) check alone 4 to 7, check + state 8. So the pilot does not
suggest that H2 will hold here. The hypotheses stay as stated.

Changed after the pilot, before the freeze:

1. `cabin` in the plan schema is an enum, as in tau2's tool schema (removes the malformed
   calls).
2. The state display lists a reservation's prices apart from its flights. In the pilot a
   cabin change showed up as "flights: ... -> ..." because the tuples carried prices, which
   says the flights changed when they did not.
3. More lock and comp families (the pilot had few rule violations): 136 families, the most
   the database supports with one family per customer.

### Results (run Dec 8 at tag `frozen-airline`; `results/airline_analysis.txt`)

Haiku 5.5, low effort, 272 tasks x 3 plans, 3 repair rounds, 8 conditions. Cost $3.83
(816 planning calls, 3,711 repair calls). Rerun the analysis with
`uv run python scripts/analyze_v2.py --config configs/experiment_airline.yaml`.

Initial plans (816): 511 full success (63% [55, 70]), 35 rule violations (4%; 21 A6,
14 A2), 270 omissions (33%). 267 of the omissions are the unlock block: the plan upgrades
the cabin and leaves the flight change out (9 of 204 unlock-tier plans succeed). The lock
tier had no rule violation.

Full success after repair:

| Condition | Violations (n=35, 29 families) | Omissions (n=270, 53 families) |
|---|---|---|
| binary | 80% [65, 92] | 0 |
| full trace | 83% [69, 94] | 0 |
| minimal history | 83% [69, 94] | 0 |
| self-critique | 54% [38, 70] | 4% [2, 7] |
| binary + check | 100% | 36% [28, 44] |
| full trace + check | 94% [85, 100] | 32% [26, 39] |
| minimal history + check | 94% [85, 100] | 39% [32, 46] |
| check + state | 97% [91, 100] | 44% [35, 54] |

* **H1 not supported.** Binary minus minimal history: -2.9 pp [-17.6, +11.8]. All three
  lose steps (7, 6, 6 repairs end with a confirmed action missing). Small sample.
* **H2 supported, small effect.** Check + state minus full trace + check: +11.9 pp
  [+3.1, +20.7] (Retail: +70.7). Mixed families 62 vs 41 of 76; unlock tier 56 vs 45 of
  193. In 150 of 270 repairs with the state the model returns the same plan every round.
  The model's reasoning was not recorded, so the cause is unknown.
* Held in both domains: checker beats self-critique (+25.7 pp [+5.7, +44.7] for binary);
  the completeness check adds 11 to 20 pp on violations.
* 9 repairs introduced a new rule violation (all conditions together).

The report has these results as the section "Replication on a Second Domain: Airline".

## 17. Risks

- **Model rarely fails:** pilot measures base error rate; add interacting tasks or a smaller model.
- **Model/tau2 rule mismatch:** caught by the validation diff; document deliberate differences.
- **Feedback leaks the answer:** goals come only from the request; leakage test enforces it.
- **Cost:** ~135 initial plans + a few hundred repair calls; hard token cap per run.
