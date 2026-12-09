"""Figures for the report (matplotlib). Run: uv run python scripts/make_figures.py

Numbers are the ones in the report's text and tables:
  main study        results/outcomes.csv, results/initial_plans.jsonl
  Retail follow-up  scripts/analyze_v2.py
  Airline           scripts/analyze_v2.py --config configs/experiment_airline.yaml
"""

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

OUT = Path(__file__).resolve().parents[1] / "paper" / "figures"

# One colour per outcome in every figure; one per domain in the comparison.
SUCCESS, VIOLATION, OMISSION, OTHER = "#257de0", "#f47230", "#00b894", "#b5b5b5"
RETAIL, AIRLINE = "#6a4ce2", "#008a17"
INK, MUTED, GRID = "#191919", "#666666", "#e4e4e4"

plt.rcParams.update(
    {
        "font.family": "serif",
        "font.serif": ["Times New Roman", "Times", "STIXGeneral", "DejaVu Serif"],
        "mathtext.fontset": "stix",
        "font.size": 8,
        "axes.edgecolor": MUTED,
        "axes.linewidth": 0.6,
        "text.color": INK,
        "axes.labelcolor": INK,
        "xtick.color": MUTED,
        "ytick.color": INK,
        "pdf.fonttype": 42,
    }
)


def clean(ax):
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    ax.tick_params(axis="y", length=0)
    ax.tick_params(axis="x", length=2, width=0.6)
    ax.set_axisbelow(True)
    ax.xaxis.grid(True, color=GRID, linewidth=0.6)


def stacked(ax, rows, parts, min_label=5):
    """Horizontal bars of shares. rows: (label, counts); parts: (name, colour)."""
    for y, (_, counts) in enumerate(rows):
        total, left = sum(counts), 0.0
        for count, (_, colour) in zip(counts, parts, strict=True):
            share = 100 * count / total
            ax.barh(y, share, left=left, height=0.62, color=colour, edgecolor="white", linewidth=1)
            if share >= min_label:
                ax.text(
                    left + share / 2,
                    y,
                    f"{share:.0f}%",
                    ha="center",
                    va="center",
                    fontsize=7.5,
                    color="white" if colour == SUCCESS else INK,
                )
            left += share
    ax.set_yticks(range(len(rows)), [label for label, _ in rows])
    ax.invert_yaxis()
    ax.set_xlim(0, 100)
    ax.set_xticks([0, 25, 50, 75, 100], ["0", "25", "50", "75", "100%"])
    clean(ax)
    ax.xaxis.grid(False)
    handles = [plt.Rectangle((0, 0), 1, 1, color=c) for _, c in parts]
    ax.legend(
        handles,
        [n for n, _ in parts],
        loc="lower center",
        bbox_to_anchor=(0.5, 1.0),
        ncol=len(parts),
        frameon=False,
        handlelength=0.9,
        handletextpad=0.4,
        columnspacing=1.0,
        fontsize=7.5,
    )


def initial_plans():
    rows = [
        ("Retail, main study\n(600 plans)", (561, 36, 0, 3)),
        ("Retail, follow-up\n(876 plans)", (675, 80, 116, 5)),
        ("Airline\n(816 plans)", (511, 35, 270, 0)),
    ]
    parts = [
        ("Full success", SUCCESS),
        ("Breaks a rule", VIOLATION),
        ("Leaves a step out", OMISSION),
        ("Other", OTHER),
    ]
    fig, ax = plt.subplots(figsize=(3.3, 1.75))
    stacked(ax, rows, parts)
    ax.set_xlabel("Share of initial plans")
    fig.savefig(OUT / "fig1_initial_plans.pdf", bbox_inches="tight", pad_inches=0.02)


def main_study_repair():
    rows = [
        ("Binary", (36, 0, 0)),
        ("Full trace", (33, 0, 3)),
        ("Minimal history", (28, 0, 8)),
        ("Self-critique", (15, 21, 0)),
    ]
    parts = [
        ("Full success", SUCCESS),
        ("Still breaks a rule", VIOLATION),
        ("Dropped a step", OMISSION),
    ]
    fig, ax = plt.subplots(figsize=(3.3, 1.75))
    stacked(ax, rows, parts)
    ax.set_xlabel("Share of the 36 failed plans after repair")
    fig.savefig(OUT / "fig2_main_repair.pdf", bbox_inches="tight", pad_inches=0.02)


# Full success after repair: (share, low, high) per condition, Retail follow-up then Airline.
CONDITIONS = [
    "Binary",
    "Full trace",
    "Minimal history",
    "Self-critique",
    "Binary + check",
    "Full trace + check",
    "Min. history + check",
    "Check + state",
]
VIOLATIONS = {
    "Retail": [(95, 89, 100), (76, 65, 86), (62, 51, 73), (41, 30, 54),
               (95, 89, 100), (89, 82, 95), (80, 70, 89), (96, 92, 100)],
    "Airline": [(80, 65, 92), (83, 69, 94), (83, 69, 94), (54, 38, 70),
                (100, 100, 100), (94, 85, 100), (94, 85, 100), (97, 91, 100)],
}  # fmt: skip
OMISSIONS = {
    "Retail": [(0, 0, 0), (0, 0, 0), (0, 0, 0), (6, 1, 13),
               (14, 6, 24), (15, 7, 25), (16, 7, 27), (85, 72, 98)],
    "Airline": [(0, 0, 0), (0, 0, 0), (0, 0, 0), (4, 2, 7),
                (36, 28, 44), (32, 26, 39), (39, 32, 46), (44, 35, 54)],
}  # fmt: skip


def grouped(ax, data, title, no_feedback=0):
    h = 0.36
    for k, (domain, colour) in enumerate((("Retail", RETAIL), ("Airline", AIRLINE))):
        for i, (v, lo, hi) in enumerate(data[domain]):
            y = i + (k - 0.5) * (h + 0.04)
            if i < no_feedback:
                continue
            ax.barh(y, v, height=h, color=colour)
            ax.plot([lo, hi], [y, y], color=INK, linewidth=0.7, solid_capstyle="butt")
            ax.text(max(hi, v) + 2, y, f"{v}", va="center", ha="left", fontsize=7, color=INK)
    if no_feedback:
        ax.text(
            2,
            (no_feedback - 1) / 2,
            "no feedback on an omission:\n0% by construction",
            va="center",
            ha="left",
            fontsize=7,
            color=MUTED,
            style="italic",
        )
    ax.axhline(3.5, color=GRID, linewidth=0.8)
    ax.set_yticks(range(len(CONDITIONS)), CONDITIONS)
    ax.set_ylim(len(CONDITIONS) - 0.4, -0.6)
    ax.set_xlim(0, 112)
    ax.set_xticks([0, 25, 50, 75, 100], ["0", "25", "50", "75", "100%"])
    ax.set_title(title, fontsize=8.5, loc="left", pad=4)
    ax.set_xlabel("Full success after repair")
    clean(ax)


def domains():
    fig, (a, b) = plt.subplots(1, 2, figsize=(7.0, 2.9), sharey=True)
    grouped(a, VIOLATIONS, "Plans that broke a rule (Retail 80, Airline 35)")
    grouped(b, OMISSIONS, "Plans that left a step out (Retail 116, Airline 270)", no_feedback=3)
    handles = [plt.Rectangle((0, 0), 1, 1, color=c) for c in (RETAIL, AIRLINE)]
    fig.legend(
        handles,
        ["Retail (follow-up)", "Airline"],
        loc="upper center",
        bbox_to_anchor=(0.55, 1.04),
        ncol=2,
        frameon=False,
        handlelength=0.9,
        handletextpad=0.4,
        fontsize=8,
    )
    fig.subplots_adjust(wspace=0.06)
    fig.savefig(OUT / "fig3_domains.pdf", bbox_inches="tight", pad_inches=0.02)


if __name__ == "__main__":
    initial_plans()
    main_study_repair()
    domains()
    print("wrote 3 figures to", OUT)
