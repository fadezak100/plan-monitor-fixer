# plan-monitor-fixer — Agentic Tool-Use Plan Monitor and Fixer

CS846 Fall 2026 project (Fadi Zaqout, Mohammad Zakout, Mazen El Sedfy).
The Python package is `planfix` (`src/planfix`).
Design, schedule and roles: [project.md](project.md).

## Setup

```bash
git clone --recurse-submodules <repo>   # or: git submodule update --init
uv sync                                  # Python 3.12, installs tau2 (pinned v2.0.0) from the submodule
cp .env.example .env                     # add ANTHROPIC_API_KEY (or use `ant auth login`)
uv run pytest                            # model unit tests + agreement tests against tau2
```

## Layout

| Path | What |
|---|---|
| `src/planfix/model/` | Formal model: `state.py`, `actions.py` (preconditions/effects), `rules.py` (R1–R6), `goals.py` |
| `src/planfix/checker/` | `simulate()`: runs a plan on the model, returns a trace; `coverage.py`: are all confirmed actions still in the plan |
| `src/planfix/feedback/` | Week 2: binary / full-trace / minimal-history feedback |
| `src/planfix/agent/` | LLM client (token logging), plan schema, planner + prompts |
| `src/planfix/tasks/` | Task schema and drafting from tau2 tasks |
| `src/planfix/eval/` | tau2 bridge (ground truth), checker validation, outcome metrics, cluster bootstrap |
| `src/planfix/refspec/` | Week 2: independent reference model (see its README) |
| `data/candidates.csv` | All usable tau2 Retail tasks with interaction features |
| `data/tasks/` | Adapted tasks (drafts until reviewed — see `data/tasks/README.md`) |
| `data/tasks_gen/` | **Main set:** 100 generated ordering-trap families, each in a plain and a long-context form |
| `data/tasks_gen_plans.json` | The generator's valid and mention-order plans per family (never shown to the model) |
| `data/tasks_v2/` | **Second experiment:** 146 families (composite, balance, must-omit), plain and long form; `data/tasks_v2_plans.json` holds their reference plans |
| `rules_review.md` | Independent rule sign-off |
| `results/` | Saved initial plans, repairs and outcomes behind the paper's numbers |
| `paper/` | Draft (`paper.md`) and figures |
| `third_party/tau2-bench` | Pinned tau2-bench submodule |

## Scripts

```bash
uv run python scripts/select_candidates.py        # rebuild data/candidates.csv, cross-check model vs tau2
uv run python scripts/draft_tasks.py 0 20 21       # draft tasks into data/tasks/ (never overwrites)
uv run python scripts/plan_one.py g000-plain       # live smoke test: plan one task and check it
uv run python scripts/generate_trap_tasks.py       # rebuild data/tasks_gen/ (main set) and its saved plans
uv run python scripts/validate_checker.py tau2     # checker vs tau2 on bounded plans over the main set
uv run python scripts/gen_plans.py                 # week 3: initial plans (tasks x 3 runs) -> runs/initial/
uv run python scripts/gen_plans.py --summary       # initial error rates from the saved plans
uv run python scripts/run_repairs.py               # week 4: every feedback condition on the failed plans -> runs/repair/
uv run python scripts/run_repairs.py --conditions full_trace_coverage minimal_history_coverage \
    --out runs/repair_coverage                     # post-freeze: completeness check in the repair loop
uv run python scripts/analyze.py                   # results tables with clustered bootstrap CIs, completeness report
uv run python scripts/generate_v2_tasks.py         # second experiment: rebuild data/tasks_v2/
C=configs/experiment_v2.yaml                       # or configs/experiment_v2_medium.yaml (medium effort)
uv run python scripts/validate_checker.py tau2 --config $C --sample 30
uv run python scripts/gen_plans.py --config $C     # -> runs/v2/initial/
uv run python scripts/run_repairs.py --config $C   # violations and omissions, eight conditions -> runs/v2/repair/
uv run python scripts/analyze_v2.py --config $C    # second experiment's tables
uv run python scripts/make_figures.py              # paper/figures/
uv run python scripts/export_results.py            # runs/ -> results/ (tracked, no raw API logs)
```
