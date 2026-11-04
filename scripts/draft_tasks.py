"""Write draft adapted tasks for the given tau2 task ids into data/tasks/.

Existing files are never overwritten (they may contain manual edits).

Usage: uv run python scripts/draft_tasks.py 0 20 21 ...
       uv run python scripts/draft_tasks.py --out data/tasks_auto 3 6 8   # other folder
"""

import sys
from pathlib import Path

from planfix.eval.tau_oracle import source_tasks
from planfix.tasks.adapt import draft_task

OUT = Path(__file__).resolve().parents[1] / "data" / "tasks"


def main(ids: list[str], out: Path = OUT) -> None:
    tasks = source_tasks()
    out.mkdir(parents=True, exist_ok=True)
    for tid in ids:
        draft = draft_task(tasks[tid])
        path = out / f"{draft.task_id}.json"
        if path.exists():
            print(f"skip {path.name} (exists)")
            continue
        draft.save(out)
        print(f"wrote {path.name}: tags={draft.rule_tags} atoms={len(draft.goal.atoms)}")


if __name__ == "__main__":
    args = sys.argv[1:]
    if args[:1] == ["--out"]:
        main(args[2:], Path(args[1]))
    else:
        main(args)
