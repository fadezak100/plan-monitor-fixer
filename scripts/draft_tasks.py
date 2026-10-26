"""Write draft adapted tasks for the given tau2 task ids into data/tasks/.

Existing files are never overwritten (they may contain manual edits).

Usage: uv run python scripts/draft_tasks.py 0 20 21 ...
"""

import sys
from pathlib import Path

from planfix.eval.tau_oracle import source_tasks
from planfix.tasks.adapt import draft_task

OUT = Path(__file__).resolve().parents[1] / "data" / "tasks"


def main(ids: list[str]) -> None:
    tasks = source_tasks()
    OUT.mkdir(parents=True, exist_ok=True)
    for tid in ids:
        draft = draft_task(tasks[tid])
        path = OUT / f"{draft.task_id}.json"
        if path.exists():
            print(f"skip {path.name} (exists)")
            continue
        draft.save(OUT)
        print(f"wrote {path.name}: tags={draft.rule_tags} atoms={len(draft.goal.atoms)}")


if __name__ == "__main__":
    main(sys.argv[1:])
