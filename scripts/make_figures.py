"""Paper figures from the saved runs (no API calls). Writes PDF and PNG to paper/figures/.

    uv run python scripts/make_figures.py

fig1_initial_errors   share of initial plans that break a rule, by trap pattern and form
fig2_repair_outcomes  what each feedback condition did with the 36 failed plans
"""

import json
from collections import Counter, defaultdict
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "paper" / "figures"
BLUE, ORANGE, GRAY = "#2a78d6", "#eb6834", "#b9b8b2"  # validated pair + neutral
INK, MUTED, GRID = "#0b0b0b", "#52514e", "#e4e3de"

PATTERNS = {  # generator pattern -> label, ordered by error rate in the caption's reading
    "addr_items": "items,\nthen address",
    "two_orders": "two orders\ninterleaved",
    "addr_batch": "item, address,\nthen item",
    "addr_pay_items": "items, address,\nthen payment",
    "pay_items": "items,\nthen payment",
    "batch_items": "two item\nchanges",
    "batch_exchange": "two\nexchanges",
}
CONDITIONS = [  # (key, label, exploratory)
    ("binary", "Binary", False),
    ("full_trace", "Full trace", False),
    ("minimal_history", "Minimal history (ours)", False),
    ("self_critique", "Self-critique (no checker)", False),
    ("step_only", "Failing step only", True),
    ("minimal_no_policy", "Minimal history, no policy text", True),
]


def load(path: Path) -> list[dict]:
    return [json.loads(x) for x in path.read_text().splitlines()] if path.exists() else []


def style(ax) -> None:
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    ax.spines["bottom"].set_color(MUTED)
    ax.tick_params(colors=MUTED, length=0, labelsize=8)


def save(fig, name: str) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for ext in ("pdf", "png"):
        fig.savefig(OUT / f"{name}.{ext}", dpi=200, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    print(f"wrote paper/figures/{name}.pdf and .png")


def fig_initial(plans: list[dict]) -> None:
    n, bad = defaultdict(int), defaultdict(int)
    for p in plans:
        if "error" in p:
            continue
        n[(p["pattern"], p["form"])] += 1
        bad[(p["pattern"], p["form"])] += not p["rule_compliant"]
    fig, ax = plt.subplots(figsize=(7.2, 3.0))
    width = 0.36
    for j, (form, color) in enumerate((("plain", BLUE), ("long", ORANGE))):
        for i, pat in enumerate(PATTERNS):
            k = (pat, form)
            x = i + (j - 0.5) * (width + 0.03)
            rate = 100 * bad[k] / n[k]
            ax.bar(x, rate, width, color=color, label=form if i == 0 else None)
            ax.text(
                x, rate + 0.8, f"{bad[k]}/{n[k]}", ha="center", va="bottom", fontsize=7, color=INK
            )
    ax.set_xticks(range(len(PATTERNS)), PATTERNS.values(), fontsize=6.5)
    ax.set_ylabel("initial plans breaking a rule (%)", fontsize=8, color=MUTED)
    ax.set_ylim(0, 40)
    ax.yaxis.grid(True, color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)
    style(ax)
    ax.tick_params(axis="x", labelsize=6.5)
    ax.legend(title="request form", frameon=False, fontsize=8, title_fontsize=8, loc="upper right")
    save(fig, "fig1_initial_errors")


def fig_repairs(results: list[dict]) -> None:
    counts = defaultdict(Counter)
    for r in results:
        kind = "success" if r["success"] else "goal lost" if r["rule_compliant"] else "rule broken"
        counts[r["condition"]][kind] += 1
    shown = [c for c in CONDITIONS if counts[c[0]]]
    parts = [
        ("success", "full success", BLUE),
        ("goal lost", "rule-compliant, goal lost", ORANGE),
        ("rule broken", "still breaks a rule", GRAY),
    ]
    fig, ax = plt.subplots(figsize=(7.2, 0.5 * len(shown) + 1.1))
    ys, y = [], 0.0
    for _key, _label, exploratory in shown:
        y -= 1.0 + (0.5 if exploratory and (not ys or ys[-1][1] is False) else 0)
        ys.append((y, exploratory))
    for (key, _label, _), (y, _) in zip(shown, ys):
        left = 0
        for kind, name, color in parts:
            v = counts[key][kind]
            if not v:
                continue
            ax.barh(y, v, 0.62, left=left, color=color, edgecolor="white", linewidth=2, label=name)
            ax.text(
                left + v / 2,
                y,
                str(v),
                ha="center",
                va="center",
                fontsize=8,
                color="white" if color != GRAY else INK,
            )
            left += v
    total = sum(counts[shown[0][0]].values())
    ax.set_yticks([y for y, _ in ys], [label for _, label, _ in shown])
    ax.tick_params(axis="y", labelsize=8.5)
    ax.set_xlim(0, total)
    ax.set_xlabel(f"failed initial plans (n = {total})", fontsize=8, color=MUTED)
    style(ax)
    for tick in ax.get_yticklabels():
        tick.set_color(INK)
    first_expl = next((y for y, e in ys if e), None)
    if first_expl is not None:
        ax.text(
            0,
            first_expl + 0.62,
            "exploratory, run after the freeze",
            fontsize=7.5,
            color=MUTED,
            va="center",
        )
    handles, labels = ax.get_legend_handles_labels()
    uniq = dict(zip(labels, handles))
    order = [name for _, name, _ in parts if name in uniq]
    ax.legend(
        [uniq[k] for k in order],
        order,
        frameon=False,
        fontsize=8,
        ncol=3,
        loc="lower center",
        bbox_to_anchor=(0.5, 1.0),
    )
    save(fig, "fig2_repair_outcomes")


def main() -> None:
    fig_initial(load(ROOT / "runs" / "initial" / "plans.jsonl"))
    fig_repairs(
        load(ROOT / "runs" / "repair" / "results.jsonl")
        + load(ROOT / "runs" / "repair_exploratory" / "results.jsonl")
    )


if __name__ == "__main__":
    main()
