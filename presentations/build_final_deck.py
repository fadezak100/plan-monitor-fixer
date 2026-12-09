"""Build the final presentation on the Waterloo template. Usage: build_deck.py template.pptx out.pptx

The template can be the current deck itself (its slides are dropped and rebuilt). Charts are
drawn with matplotlib and placed as pictures:

    uv run --no-project --with python-pptx --with lxml --with matplotlib \
        python presentations/build_final_deck.py in.pptx out.pptx
"""
import copy
import sys
import tempfile
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from lxml import etree
from matplotlib.patches import Patch
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.dml import MSO_THEME_COLOR as TC
from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.oxml.ns import qn
from pptx.util import Inches, Pt

SRC, OUT = sys.argv[1], sys.argv[2]
DECK = "Checking and Repairing Tool-Use Plans Against Business Rules"
HEAD, SERIF, BODY = "Barlow Condensed", "Noto Serif", "Verdana"
PALE, YELLOW, GRAY, LIGHT = "accent1", "accent3", "accent6", "lt2"
INK, MUTED, WHITE = "dk1", "dk2", "lt1"


def scheme(parent_fill, name):
    """Write <a:schemeClr val=name> into a solidFill, bypassing the master's colour map."""
    for el in list(parent_fill):
        parent_fill.remove(el)
    etree.SubElement(parent_fill, qn("a:schemeClr")).set("val", name)


def solid(fill_format, name):
    fill_format.solid()
    fill_format.fore_color.rgb = RGBColor(0, 0, 0)
    scheme(fill_format._xPr.find(qn("a:solidFill")), name)


def line_color(line, name):
    line.color.rgb = RGBColor(0, 0, 0)
    scheme(line._get_or_add_ln().find(qn("a:solidFill")), name)
# Chart colours. The deck's black and gold fail as a series pair (lightness band, chroma), so
# the two task forms use a validated blue and yellow, with the count on every bar (yellow is
# below 3:1 on white). Single-series charts use the blue alone. Plan outcomes (stacked bars)
# use a validated green, amber and red, with a legend and the count on each segment.
C_GOOD, C_WARN, C_CRIT = "#008a17", "#f2a600", "#ec4647"
C_INK, C_MUTED, C_GRID, C_AXIS = "#191919", "#666666", "#e7e7e7", "#c2c2c2"
C_OTHER = "#8a8a8a"
FIGDIR = Path(tempfile.mkdtemp(prefix="deck_figs_"))
plt.rcParams.update({
    "font.family": "Verdana", "font.size": 12, "text.color": C_INK,
    "axes.edgecolor": C_AXIS, "axes.labelcolor": C_MUTED, "axes.linewidth": 0.8,
    "xtick.color": C_MUTED, "ytick.color": C_MUTED, "xtick.labelsize": 11, "ytick.labelsize": 11,
    "legend.fontsize": 11.5, "legend.frameon": False,
})
STOPS = ["Problem", "Method", "First study", "Second study", "Takeaways"]

prs = Presentation(SRC)
FTR = copy.deepcopy(prs.slides[1].shapes[1]._element)
NUM = copy.deepcopy(prs.slides[1].shapes[2]._element)
ids = prs.slides._sldIdLst
for sld in list(ids):
    prs.part.drop_rel(sld.rId)
    ids.remove(sld)
LAYOUT = {l.name: l for l in prs.slide_layouts}


def run(p, text, font, size, bold=False, color=INK, italic=False):
    r = p.add_run()
    r.text = text
    f = r.font
    f.name, f.size, f.bold, f.italic = font, Pt(size), bold, italic
    f.color.rgb = RGBColor(0, 0, 0)
    rpr = r._r.get_or_add_rPr()
    scheme(rpr.find(qn("a:solidFill")), color)
    for tag in ("a:ea", "a:cs", "a:sym"):
        el = etree.SubElement(rpr, qn(tag))
        el.set("typeface", font)
    return r


def box(slide, x, y, w, h, paras, fill=None, align="ctr", anchor="ctr", shape=MSO_SHAPE.RECTANGLE,
        dashed=False):
    """paras: list of paragraphs; a paragraph is a list of (text, font, size, bold, color[, italic])."""
    sh = slide.shapes.add_shape(shape, Inches(x), Inches(y), Inches(w), Inches(h))
    style = sh._element.find(qn("p:style"))
    if style is not None:
        sh._element.remove(style)
    if fill is None:
        sh.fill.background()
    else:
        solid(sh.fill, fill)
    if dashed:
        line_color(sh.line, GRAY)
        sh.line.width = Pt(1.5)
        sh.line.dash_style = 4  # dash
    else:
        sh.line.fill.background()
    tf = sh.text_frame
    tf.word_wrap = True
    tf.vertical_anchor = {"ctr": MSO_ANCHOR.MIDDLE, "t": MSO_ANCHOR.TOP}[anchor]
    for i, runs in enumerate(paras):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.alignment = {"ctr": PP_ALIGN.CENTER, "l": PP_ALIGN.LEFT}[align]
        if runs and isinstance(runs[0], str):
            runs = [runs]
        for r in runs:
            run(p, *r)
    return sh


def H(text, size=24, color=INK):
    return (text, HEAD, size, True, color)


def S(text, size=15, color=MUTED):
    return (text, SERIF, size, False, color)


def B(text, size=17, bold=False, color=INK):
    return (text, BODY, size, bold, color)


def chip(slide, x, y, text, w=1.9, h=0.45):
    return box(slide, x, y, w, h, [B(text, 12)], fill=YELLOW)


def arrow(slide, x1, y1, x2, y2, color=GRAY, width=2.5):
    c = slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Inches(x1), Inches(y1), Inches(x2), Inches(y2))
    st = c._element.find(qn("p:style"))
    if st is not None:
        c._element.remove(st)
    line_color(c.line, color)
    c.line.width = Pt(width)
    ln = c.line._get_or_add_ln()
    tail = etree.SubElement(ln, qn("a:tailEnd"))
    tail.set("type", "triangle")
    return c


def new(layout, title=None, notes=""):
    s = prs.slides.add_slide(LAYOUT[layout])
    if title is not None:
        s.shapes.title.text = title
    if layout not in ("TITLE",):
        f = copy.deepcopy(FTR)
        f.find(".//" + qn("a:t")).text = DECK
        s.shapes._spTree.append(f)
        s.shapes._spTree.append(copy.deepcopy(NUM))
    if notes:
        s.notes_slide.notes_text_frame.text = notes
    return s


def mini_roadmap(slide, active, dark=False):
    line = slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Inches(2.42), Inches(5.62), Inches(11.42), Inches(5.62))
    _st = line._element.find(qn("p:style"))
    if _st is not None:
        line._element.remove(_st)
    line_color(line.line, GRAY)
    line.line.width = Pt(3)
    for i, name in enumerate(STOPS):
        x = 2.2 + i * 2.25
        on = i == active
        c = box(slide, x, 5.4, 0.44, 0.44, [(str(i + 1), HEAD, 14, True, INK if on else WHITE)],
                fill=YELLOW if on else GRAY, shape=MSO_SHAPE.OVAL)
        c.text_frame.margin_left = c.text_frame.margin_right = 0
        box(slide, x - 0.63, 5.88, 1.7, 0.34, [B(name, 10, bold=on, color=WHITE if dark else INK)], anchor="t")


def divider(index, title, sub, notes, dark=False):
    s = new("Section Divider 3" if dark else "Section Divider 1", title, notes)
    for ph in s.placeholders:
        if ph.placeholder_format.idx == 1:
            ph.text = sub
    mini_roadmap(s, index, dark)
    return s


def table(slide, x, y, widths, rows, highlight=(), size=15, row_h=0.55):
    gf = slide.shapes.add_table(len(rows), len(widths), Inches(x), Inches(y), Inches(sum(widths)),
                                Inches(row_h * len(rows)))
    tbl = gf.table
    tblPr = tbl._tbl.tblPr
    for attr in ("firstRow", "bandRow"):
        tblPr.set(attr, "0")
    sid = tblPr.find(qn("a:tableStyleId"))
    if sid is None:
        sid = etree.SubElement(tblPr, qn("a:tableStyleId"))
    sid.text = "{5940675A-B579-460E-94D1-54222C63F5DA}"  # No Style, Table Grid
    for j, w in enumerate(widths):
        tbl.columns[j].width = Inches(w)
    for i, row in enumerate(rows):
        tbl.rows[i].height = Inches(row_h)
        for j, text in enumerate(row):
            c = tbl.cell(i, j)
            c.vertical_anchor = MSO_ANCHOR.MIDDLE
            c.margin_left = c.margin_right = Inches(0.12)
            if i in highlight:
                solid(c.fill, PALE)
            else:
                c.fill.background()
            p = c.text_frame.paragraphs[0]
            run(p, text, BODY, size, bold=(i == 0 or (i in highlight and j == 0)))
            tcPr = c._tc.get_or_add_tcPr()
            for edge in ("a:lnL", "a:lnR", "a:lnT", "a:lnB"):
                ln = etree.SubElement(tcPr, qn(edge))
                ln.set("w", "9525")
                sf = etree.SubElement(ln, qn("a:solidFill"))
                etree.SubElement(sf, qn("a:schemeClr")).set("val", "lt2")
            # fill must come after borders in tcPr
            for el in list(tcPr):
                if el.tag in (qn("a:solidFill"), qn("a:noFill")):
                    tcPr.remove(el)
                    tcPr.append(el)
    return gf


def place(slide, fig, x, y, w, h, alt):
    """Save a matplotlib figure and put it on the slide as a picture with alt text."""
    path = FIGDIR / f"chart_{len(list(FIGDIR.iterdir())):02d}.png"
    fig.savefig(path, dpi=220, facecolor="white")
    plt.close(fig)
    pic = slide.shapes.add_picture(str(path), Inches(x), Inches(y), Inches(w), Inches(h))
    pic._element.nvPicPr.cNvPr.set("descr", alt)
    return pic


def bare(ax, keep):
    """Hairline grid behind the marks, only the baseline spine, no tick marks."""
    for side in ("top", "right", "left", "bottom"):
        ax.spines[side].set_visible(side == keep)
    ax.tick_params(length=0)
    ax.set_axisbelow(True)


V1_NAMES = ("Full success", "Rule-compliant, goal lost", "Still breaks a rule", "Other")
V2_NAMES = ("Full success", "Compliant, step left out", "Breaks a rule", "Other")
SERIES = ((C_GOOD, "#ffffff"), (C_WARN, "#0b0b0b"), (C_CRIT, "#ffffff"), (C_OTHER, "#ffffff"))


def outcome_chart(slide, x, y, w, h, rows, total=36, step=12, names=V1_NAMES):
    """rows: (label, success, goal lost, rule broken[, other]) -> stacked horizontal bars of plan counts."""
    fig, ax = plt.subplots(figsize=(w, h), layout="constrained")
    for i, row in enumerate(rows):
        left = 0
        for (color, ink), v in zip(SERIES, row[1:]):
            if v:
                ax.barh(i, v, left=left, height=0.5, color=color, edgecolor="white", linewidth=2)
                if v / total >= 0.03:  # narrower segments have no room for a number
                    ax.text(left + v / 2, i, str(v), ha="center", va="center", color=ink,
                            fontsize=12.5, fontweight="bold")
            left += v
    ax.set_yticks(range(len(rows)), [r[0] for r in rows], color=C_INK, fontsize=12.5)
    ax.set_ylim(len(rows) - 0.45, -0.55)
    ax.set_xlim(0, total)
    ax.set_xticks(range(0, total + 1, step))
    ax.set_xlabel(f"plans (of {total})")
    ax.grid(axis="x", color=C_GRID, linewidth=0.8)
    bare(ax, keep=None)
    shown = [(names[k], SERIES[k][0]) for k in range(4) if any(len(r) > 1 + k and r[1 + k] for r in rows)]
    ax.legend(handles=[Patch(color=c, label=n) for n, c in shown], ncol=4, loc="lower left",
              bbox_to_anchor=(-0.01, 1.0), handlelength=1.0, handleheight=1.0, columnspacing=1.2)
    alt = "Plans by outcome. " + "; ".join(
        r[0].replace(chr(10), " ") + ": " + ", ".join(f"{v} {names[k].lower()}" for k, v in enumerate(r[1:]) if v)
        for r in rows)
    return place(slide, fig, x, y, w, h, alt)


def share_chart(slide, x, y, w, h, rows):
    """rows: (label, plans, success, left out, rule broken, other) -> bars of shares, one per group."""
    names = ("Full success", "Leaves a step out", "Breaks a rule", "Other")
    fig, ax = plt.subplots(figsize=(w, h), layout="constrained")
    for i, row in enumerate(rows):
        left = 0
        for (color, ink), v in zip(SERIES, row[2:]):
            share = 100 * v / row[1]
            if v:
                ax.barh(i, share, left=left, height=0.5, color=color, edgecolor="white", linewidth=2)
                if share >= 5:
                    ax.text(left + share / 2, i, f"{share:.0f}%", ha="center", va="center", color=ink,
                            fontsize=12.5, fontweight="bold")
            left += share
    ax.set_yticks(range(len(rows)), [f"{r[0]}\n({r[1]} plans)" for r in rows], color=C_INK, fontsize=12)
    ax.set_ylim(len(rows) - 0.45, -0.55)
    ax.set_xlim(0, 100)
    ax.set_xticks(range(0, 101, 25), [f"{t}%" for t in range(0, 101, 25)])
    ax.set_xlabel("share of initial plans in the group")
    ax.grid(axis="x", color=C_GRID, linewidth=0.8)
    bare(ax, keep=None)
    shown = [(names[k], SERIES[k][0]) for k in range(4) if any(r[2 + k] for r in rows)]
    ax.legend(handles=[Patch(color=c, label=n) for n, c in shown], ncol=4, loc="lower left",
              bbox_to_anchor=(-0.01, 1.0), handlelength=1.0, handleheight=1.0, columnspacing=1.2)
    alt = "Initial plans by outcome and task group. " + "; ".join(
        f"{r[0].replace(chr(10), ' ')} ({r[1]} plans): " + ", ".join(
            f"{v} {names[k].lower()}" for k, v in enumerate(r[2:]) if v) for r in rows)
    return place(slide, fig, x, y, w, h, alt)


# ------------------------------------------------------------------ 1 title
s = new("TITLE", notes=(
    "This is our CS846 final project. The question: when an LLM agent plans a sequence of tool calls, "
    "can a deterministic checker catch plans that break business rules, and what should the checker tell "
    "the model so it repairs the plan? The short version is in the subtitle: the right feedback depends "
    "on the kind of error."))
tf = s.shapes.title.text_frame
tf.text = "Checking and Repairing Tool-Use Plans Against Business Rules"
tf.paragraphs[0].runs[0].font.size = Pt(37)
p = tf.add_paragraph()
r = p.add_run()
r.text = "For a broken rule, say less; for a missing step, show the state  ·  CS846 final project"
r.font.size = Pt(15)
r.font.bold = False
p.space_before = Pt(10)
for ph in s.placeholders:
    i = ph.placeholder_format.idx
    if i == 1:
        ph.text_frame.text = "Fadi Zaqout"
        for name in ("Mohammad Zakout", "Mazen El Sedfy"):
            ph.text_frame.add_paragraph().text = name
date = box(s, 0.5, 3.63, 1.29, 0.41, [B("Fall 2026", 10)], fill=YELLOW)

# ------------------------------------------------------------------ 2 roadmap
s = new("TITLE_ONLY", "Roadmap", (
    "Five stops. First the problem: plans that break rules which depend on order. Then the method: a "
    "formal model, a checker, and the feedback conditions. Then the first study, briefly: short plans, "
    "one result, and its limits. Most of the time goes to the second study, on longer plans with more "
    "kinds of error. We end with limits and takeaways."))
ln = s.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Inches(1.25), Inches(3.55), Inches(11.7), Inches(3.55))
_st = ln._element.find(qn("p:style"))
if _st is not None:
    ln._element.remove(_st)
line_color(ln.line, GRAY)
ln.line.width = Pt(3)
for i, name in enumerate(STOPS):
    cx = 1.25 + i * 2.6125
    big = name == "Second study"
    d = 1.15 if big else 0.8
    c = box(s, cx - d / 2, 3.55 - d / 2, d, d, [(str(i + 1), HEAD, 30 if big else 24, True, INK if big else WHITE)],
            fill=YELLOW if big else INK, shape=MSO_SHAPE.OVAL)
    c.text_frame.margin_left = c.text_frame.margin_right = 0
    box(s, cx - 1.0, 4.32, 2.0, 0.9, [H(name, 22)], anchor="t")

# ------------------------------------------------------------------ 3 problem
s = new("TITLE_ONLY", "Plans can break rules that depend on order", (
    "In the tau2-bench Retail policy, an order's items can be modified once, and afterwards the order "
    "cannot be modified at all. So if a customer wants a different item and a different address, the "
    "address change has to come first. Customers do not speak in that order. Here the customer asks for "
    "the item change, then the address. A plan in that order is rejected at step 2, because the order is "
    "locked. The same two calls in the other order are fine. The model can recite the rule and still "
    "follow the order the customer spoke in."))
box(s, 0.38, 1.7, 12.57, 0.75, [[H("Customer:  ", 22), S("“Switch the camera to the other variant, and ship the order to my office instead.”", 17, INK)]], fill=LIGHT)
for y, label, a, b, verdict, vsub, ok in (
    (2.8, "Mention order", "1 · modify items", "2 · modify address", "Rejected", "the order is locked after an item change", False),
    (4.0, "Valid order", "1 · modify address", "2 · modify items", "Accepted", "same two calls, other order", True),
):
    chip(s, 0.38, y + 0.17, label)
    box(s, 2.6, y, 2.9, 0.8, [H(a, 22)], fill=LIGHT)
    arrow(s, 5.55, y + 0.4, 6.15, y + 0.4)
    box(s, 6.2, y, 2.9, 0.8, [H(b, 22)], fill=PALE if ok else LIGHT, dashed=not ok)
    box(s, 9.3, y - 0.05, 3.65, 0.9, [[H(verdict, 22)], [S(vsub, 14)]], align="l")
box(s, 0.38, 5.2, 12.57, 1.05, [[H("The model knows the rule, yet follows the order the customer spoke in", 24)],
                               [S("Retail policy: items can be modified once; afterwards the order cannot be modified", 15)]], fill=PALE)

# ------------------------------------------------------------------ 4 questions
s = new("TITLE_ONLY", "Three questions", (
    "A checker can simulate a plan before it runs and reject it. Then what do we tell the model? We had "
    "three questions. One: does a checker with feedback repair plans better than asking the model to "
    "review its own plan? Two: does it help to select the failure history, showing only the earlier steps "
    "that caused the violation? That was our proposal, minimal history. Three: does repairing one error "
    "introduce another?"))
for i, (head, sub) in enumerate((
    ("Does a checker with feedback repair better than self-review?", "three checker conditions against self-critique"),
    ("Does selected failure history beat a bare verdict or a full trace?", "minimal history (ours) against binary and full trace"),
    ("Does repairing one error introduce another?", "new rule violations, and requests lost during repair"),
)):
    y = 1.85 + i * 1.4
    box(s, 0.38, y + 0.17, 0.6, 0.6, [H(str(i + 1), 24)], fill=YELLOW)
    box(s, 1.2, y, 11.75, 0.95, [[H(head, 26)], [S(sub, 16)]], align="l")

# ------------------------------------------------------------------ 5 method divider
divider(1, "Method", "A formal model, a checker, and what it tells the model",
        "Next, the method: the plan-check-repair loop, the formal model behind the checker, and the feedback conditions.")

# ------------------------------------------------------------------ 6 pipeline
s = new("TITLE_ONLY", "Plan, check, repair", (
    "The setting is plan-then-execute. The model gets everything at once: the request, the customer's "
    "data, and the actions the customer confirmed. It outputs the whole ordered list of write calls. The "
    "checker simulates that plan on a formal model. If no rule is broken, the plan runs in the tau2 "
    "environment and is scored. If a rule is broken, we generate feedback, append it to the same "
    "conversation, and ask for a corrected plan, at most twice in the first study and three times in "
    "the second."))
box(s, 0.38, 2.0, 2.7, 1.2, [[H("Task", 24)], [S("request · data · confirmations", 13)]], fill=LIGHT)
arrow(s, 3.13, 2.6, 3.72, 2.6)
box(s, 3.77, 2.0, 2.7, 1.2, [[H("Planner LLM", 24)], [S("full plan of write calls", 13)]], fill=LIGHT)
arrow(s, 6.52, 2.6, 7.11, 2.6)
box(s, 7.16, 2.0, 2.7, 1.2, [[H("Checker", 24)], [S("simulates the plan", 13)]], fill=YELLOW)
arrow(s, 9.91, 2.6, 10.5, 2.6)
box(s, 10.55, 2.0, 2.4, 1.2, [[H("Run in tau2", 24)], [S("execute and score", 13)]], fill=LIGHT)
box(s, 9.55, 1.55, 1.4, 0.4, [B("no violation", 11)])
arrow(s, 8.51, 3.25, 8.51, 4.05)
box(s, 8.6, 3.42, 1.4, 0.4, [B("violation", 11)], align="l")
box(s, 7.16, 4.1, 2.7, 1.2, [[H("Feedback", 24)], [S("one of the conditions", 13)]], fill=PALE)
arrow(s, 7.11, 4.7, 6.52, 4.7)
box(s, 3.77, 4.1, 2.7, 1.2, [[H("Repair", 24)], [S("same conversation, 2 or 3 rounds", 13)]], fill=PALE)
arrow(s, 5.12, 4.05, 5.12, 3.25)
box(s, 5.2, 3.42, 1.5, 0.4, [B("new plan", 11)], align="l")
box(s, 0.38, 5.65, 12.57, 0.65, [H("Nothing runs until the checker accepts the whole plan", 24)], fill=LIGHT)

# ------------------------------------------------------------------ 7 rules
s = new("TITLE_ONLY", "The checker: seven tools, six rules", (
    "The checker is a transition system. State is the orders, payment methods, the authenticated user "
    "and what the customer confirmed. The seven Retail write tools are actions with preconditions and "
    "effects. The six rules come from the Retail policy. Four of them look at one call. R2 and R6 are "
    "different: they depend on what earlier steps did. R2 locks an order after an item change. R6 is "
    "the gift card balance, which earlier refunds and charges change. In the first study the balance "
    "was part of R4; we split it out for the second. Simulating a plan gives, per step, the "
    "violations, the state it read and wrote, and the changes. The goal is checked at the end and "
    "never shown to the model."))
table(s, 0.38, 1.6, [1.1, 8.47, 3.0], [
    ["Rule", "Content", "Depends on"],
    ["R1", "Cancel or modify only pending orders; return or exchange only delivered ones", "one call"],
    ["R2", "Items can be modified or exchanged once per order; then the order is locked", "earlier steps"],
    ["R3", "A replacement is an available item of the same product, different option", "one call"],
    ["R4", "Payment methods belong to the user", "one call"],
    ["R5", "Act only on the user's own orders and only on confirmed actions", "one call"],
    ["R6", "A gift card must cover its charge", "earlier steps"],
], highlight=(2, 6), size=13, row_h=0.5)
box(s, 0.38, 5.3, 12.57, 1.0, [[H("simulate(plan): violations, state read and written, state changes, per step", 26)],
                              [S("the task's goal is checked at the end and is never shown to the model", 15)]], fill=LIGHT)

# ------------------------------------------------------------------ 8 feedback
s = new("TITLE_ONLY", "Four feedback conditions", (
    "These are the four things we can say after a failed plan. Binary: only that the plan breaks the "
    "policy. Full trace: the failing step, the violated rule, and every step with its state changes. "
    "Minimal history, our proposal: the failing step, the rule, and only the earlier steps that caused "
    "the failure, found by a backward slice over the state the failed precondition read. Self-critique: "
    "no checker; the model is asked to review its own plan. All four start from the same failed plan "
    "and the same conversation. A test checks that feedback never contains the hidden goal. The second "
    "study adds two more ingredients, which we introduce there."))
cards = (
    ("Binary", "“The plan breaks the store policy.”", "verdict only", LIGHT),
    ("Full trace", "Failing step, violated rule, every step with its state changes", "everything", LIGHT),
    ("Minimal history (ours)", "Failing step, violated rule, only the earlier steps that caused it", "backward slice", PALE),
    ("Self-critique", "“Review your plan against the policy.”", "no checker", LIGHT),
)
for i, (name, text, sub, fill) in enumerate(cards):
    x = 0.38 + i * 3.19
    chip(s, x, 1.75, name, w=3.0)
    box(s, x, 2.3, 3.0, 2.6, [[H(text, 22)], [S(sub, 15)]], fill=fill)
box(s, 0.38, 5.25, 12.57, 1.0, [[H("Same failed plan, same conversation", 26)],
                               [S("feedback never contains the hidden goal (enforced by a test)", 15)]], fill=LIGHT)

# ------------------------------------------------------------------ 9 first study divider
divider(2, "First study", "Short plans, one kind of trap, a frozen protocol",
        "The first study, briefly: the tasks, the one result, and why it was not enough.")

# ------------------------------------------------------------------ 10 benchmark and tasks
s = new("TITLE_ONLY", "tau2-bench Retail, and why we built trap tasks", (
    "Our benchmark is tau2-bench from Sierra Research, the Retail domain, pinned at v2.0.0: an agent "
    "serves customers of an online store through tools, under a written policy. We keep its database, "
    "policy text and seven write tools; the model outputs one whole plan and tau2 executes and scores "
    "it. Our plan was to adapt tau2's own tasks. In pilot probes Opus 5.5 at medium effort broke no "
    "rule in 75 plans, and Haiku 5.5 at low effort none in 25. With nothing to repair there is no "
    "study, so we wrote a generator: task families where only one ordering or batching of the calls is "
    "valid, and the customer mentions the actions in another order. Each family has a plain form, one "
    "short message, and a long form, the same requests scattered through a long chat. Prompts, "
    "configuration and tasks were frozen under a git tag before any run. Each task was planned three "
    "times, and every failed plan was repaired under all four conditions. The checker agrees with tau2 "
    "on 58,702 bounded plans."))
box(s, 0.38, 1.65, 12.57, 0.9, [[H("tau2-bench Retail: a customer-service agent for an online store", 26)],
                               [S("500 users · 1,000 orders · 7 write tools · one written policy, the source of our rules", 14)]], fill=PALE)
box(s, 0.38, 2.75, 3.6, 1.15, [[H("0 / 75", 36)], [S("Opus 5.5, medium effort, adapted tau2 tasks", 13)]], fill=LIGHT)
box(s, 0.38, 4.05, 3.6, 1.15, [[H("0 / 25", 36)], [S("Haiku 5.5, low effort, same tasks", 13)]], fill=LIGHT)
arrow(s, 4.1, 3.97, 4.9, 3.97, width=3.5)
box(s, 5.05, 2.75, 7.9, 1.15, [[H("200 generated trap tasks", 30)],
                              [S("100 families, each in a plain and a long form", 15)]], fill=LIGHT)
box(s, 5.05, 4.05, 7.9, 1.15, [[H("One valid order; the customer says it in another", 24)],
                              [S("the valid plan passes the checker and tau2; the mention-order plan breaks a rule", 14)]], fill=LIGHT)
chip(s, 0.38, 5.55, "Protocol", w=1.6)
box(s, 2.15, 5.4, 10.8, 0.75, [B("frozen before any run · Haiku 5.5, low effort · 600 initial plans · every failed plan × 4 conditions · checker against tau2: 58,702 plans, 0 mismatches", 13)], align="l")

# ------------------------------------------------------------------ 11 first study result
s = new("TITLE_ONLY", "First study: binary feedback always wins", (
    "The whole first study on one slide. 36 of 600 initial plans broke a rule, 6%, from 27 of 100 "
    "families. All 36 are the same mistake: an address or payment change after the item change, rule "
    "R2. tau2 itself accepts 34 of them, because its code does not enforce the lock. The chart shows "
    "what each condition did with those 36 plans. Green is a full success, red still breaks the rule, "
    "amber is rule-compliant but the goal is lost. All three checker conditions gave a rule-compliant "
    "plan in one round; self-critique fixed 15 of 36. Binary gave 36 full successes. Full trace lost "
    "the goal 3 times, and minimal history, our proposal, 8 times. Binary is 22 points ahead of "
    "minimal history, and the 95% interval, about 10 to 35 points, excludes zero. No repair introduced "
    "a new rule violation. In a follow-up we added a completeness check, which names a confirmed "
    "action that is missing from the plan; it restored 9 of 14 dropped steps."))
outcome_chart(s, 0.3, 1.55, 8.5, 3.75, [("Binary", 36, 0, 0), ("Full trace", 33, 3, 0),
                                        ("Minimal history (ours)", 28, 8, 0), ("Self-critique", 15, 0, 21)])
box(s, 8.95, 1.7, 4.0, 1.1, [[H("36 of 600 plans break a rule", 24)],
                            [S("all the same way: R2, the order lock", 14)]], fill=PALE)
box(s, 8.95, 2.95, 4.0, 1.1, [[H("Goal lost: 0, 3, 8", 28)],
                             [S("binary, full trace, minimal history", 14)]], fill=LIGHT)
box(s, 8.95, 4.2, 4.0, 1.1, [[H("Completeness check: 9 of 14", 24)],
                            [S("dropped steps restored (follow-up)", 14)]], fill=LIGHT)
box(s, 0.38, 5.4, 12.57, 0.9, [[H("The more the feedback said, the more requests were dropped", 26)],
                              [S("binary is 22 points ahead of minimal history in full success (95% interval +10.5 to +35.0)", 15)]], fill=LIGHT)

# ------------------------------------------------------------------ 12 case study
s = new("TITLE_ONLY", "Why: the step is deleted, not moved", (
    "One task shows the mechanism. The customer wants a different camera variant and then wants the "
    "order shipped to the office. The initial plan modifies the items, then the address, and the "
    "checker rejects step 2. With binary feedback, the model re-plans: address first, then items. Full "
    "success. With minimal history, the model keeps the item change and deletes the address change. "
    "That plan breaks no rule, so the checker accepts it and the loop stops. All 11 goal-lost repairs "
    "in the first study have this shape. An ablation showed that the deletions come with the "
    "violation message and history, which say the step is no longer allowed."))
cols = (
    ("Initial plan", ("1 · modify items", LIGHT, False), ("2 · modify address", None, True),
     "Rejected by the checker", "R2: the order is locked", LIGHT),
    ("After binary feedback", ("1 · modify address", LIGHT, False), ("2 · modify items", LIGHT, False),
     "Full success", "the model reordered the plan", PALE),
    ("After minimal history", ("1 · modify items", LIGHT, False), ("address change deleted", None, True),
     "Compliant, goal lost", "the checker accepts it; the loop stops", LIGHT),
)
for i, (name, a, b, verdict, vsub, vfill) in enumerate(cols):
    x = 0.38 + i * 4.29
    chip(s, x, 1.7, name, w=3.99)
    box(s, x, 2.3, 3.99, 0.75, [H(a[0], 22)], fill=a[1], dashed=a[2])
    box(s, x, 3.2, 3.99, 0.75, [H(b[0], 22, MUTED if b[2] and i == 2 else INK)], fill=b[1], dashed=b[2])
    box(s, x, 4.2, 3.99, 1.15, [[H(verdict, 24)], [S(vsub, 14)]], fill=vfill)
box(s, 0.38, 5.6, 12.57, 0.7, [[H("Request:  ", 20), S("switch the camera variant, then ship the order to my office", 16, INK)]], fill=LIGHT)

# ------------------------------------------------------------------ 13 limits of the first study
s = new("TITLE_ONLY", "Limits of the first study, and what we changed", (
    "That result has four limits, and each one shaped the second study. One: every failure was the "
    "same error, R2. So we added two more kinds of trap and a sixth rule. Two: the plans were one to "
    "three calls with one trap per task, so the three checker conditions say almost the same thing. "
    "The new plans are two to eight calls over several orders, with traps combined. Three: 36 failed "
    "plans is a small sample. The new set gives 196 plans to repair. Four: the loop only reacted to "
    "rule violations, and a dropped step was invisible to it. Now a plan that leaves out a confirmed "
    "action also goes into repair, and we compare eight feedback conditions over three rounds."))
lims = (
    ("One error type", "all 36 failures break R2", "three kinds of trap, six rules"),
    ("Short plans, one trap each", "1 to 3 calls on one or two orders", "2 to 8 calls over several orders, traps combined"),
    ("36 failed plans", "from 27 families", "196 plans to repair: 80 violations, 116 omissions"),
    ("Dropped steps are invisible", "the loop reacts only to rule violations", "omissions are repaired too; 8 conditions, 3 rounds"),
)
for i, (head, sub, change) in enumerate(lims):
    y = 1.7 + i * 1.15
    box(s, 0.38, y, 5.6, 1.0, [[H(head, 24)], [S(sub, 14)]], fill=LIGHT)
    arrow(s, 6.08, y + 0.5, 6.68, y + 0.5)
    box(s, 6.78, y, 6.17, 1.0, [H(change, 22)], fill=PALE)

# ------------------------------------------------------------------ 14 second study divider
divider(3, "Second study", "Longer plans, three kinds of trap, omissions repaired too",
        "The second study: harder tasks, what the model does on them, and what feedback repairs each kind of failure.", dark=True)

# ------------------------------------------------------------------ 15 design
s = new("TITLE_ONLY", "Longer plans with three kinds of trap", (
    "Each task is now built from blocks on different orders of one customer, with the requests "
    "interleaved. Three kinds of trap. The order trap from the first study. A refund-then-charge trap: "
    "the customer wants an item change paid by gift card, and the card only has enough money after "
    "another order is cancelled and refunded to it. That is rule R6, and it depends on earlier steps. "
    "In half of these tasks the customer says the refund covers the charge; in the other half they do "
    "not. Third, an impossible request: the customer confirms an action the policy never allows, for "
    "example cancelling a delivered order, and the right plan leaves it out. That gives 146 families, "
    "292 tasks, with reference plans of two to eight calls. On the feedback side we add two things to "
    "the four conditions. The completeness check names a confirmed action that is missing from the "
    "plan. The simulated state shows what the plan as it stands does to the database. That makes "
    "eight conditions, with three rounds, and omissions are repaired as well as violations. The "
    "checker agrees with tau2 on 4,380 sampled plans. Unlike the first study this one was not frozen: "
    "we changed the tasks and added the eighth condition after two pilots, so read it as exploratory."))
traps = (
    ("Order trap", "address or payment change after an item change", "R2 · as in the first study", LIGHT),
    ("Refund, then charge", "a gift-card charge is covered only after another order's refund", "R6 · half the customers say so", PALE),
    ("Impossible request", "a confirmed action the policy never allows; the right plan leaves it out", "R1", LIGHT),
)
for i, (name, text, sub, fill) in enumerate(traps):
    x = 0.38 + i * 4.29
    chip(s, x, 1.65, name, w=3.99)
    box(s, x, 2.2, 3.99, 1.55, [[H(text, 21)], [S(sub, 14)]], fill=fill)
for i, (k, v) in enumerate((
    ("Tasks", "146 families × plain and long = 292 tasks · reference plans of 2 to 8 calls · requests for several orders interleaved"),
    ("Feedback", "the four conditions, plus a completeness check (names the missing action), plus the simulated state of the plan"),
    ("Protocol", "8 conditions · 3 rounds · 876 initial plans · checker against tau2: 4,380 plans, 0 mismatches · not frozen: exploratory"),
)):
    y = 4.0 + i * 0.78
    chip(s, 0.38, y + 0.1, k, w=1.6)
    box(s, 2.15, y, 10.8, 0.65, [B(v, 13)], align="l")

# ------------------------------------------------------------------ 16 initial plans
s = new("TITLE_ONLY", "9% of plans break a rule, 13% leave a step out", (
    "876 initial plans. 77% are a full success. 9%, 80 plans, break a rule: 73 of those are R2 again, "
    "5 are the status rule and 2 are mixed. The new failure is the amber one: 13%, 116 plans, break no "
    "rule but leave out an action the customer confirmed. All of them are on refund-then-charge tasks. "
    "No plan ever breaks the balance rule: the model does not put the charge before the refund, it "
    "drops the charge. Whether the customer states the dependency decides the outcome. When they do "
    "not say the refund covers the charge, 88 of 90 plans leave the charge out and none succeed. When "
    "they do say it, 78% succeed, 92% in the plain form and 64% in the long chat. The impossible "
    "request was not a problem: the model left it out as it should."))
share_chart(s, 0.3, 1.55, 8.5, 4.75, [
    ("Order traps only", 450, 385, 0, 60, 5),
    ("With an impossible request", 180, 168, 0, 12, 0),
    ("Refund then charge,\nstated by the customer", 156, 122, 28, 6, 0),
    ("Refund then charge,\nnot stated", 90, 0, 88, 2, 0),
])
box(s, 8.95, 1.7, 4.0, 1.4, [[H("675 of 876 succeed", 30)], [S("77% · plans of up to 8 calls", 14)]], fill=PALE)
box(s, 8.95, 3.25, 4.0, 1.4, [[H("80 break a rule", 26)], [S("73 are R2 again; none breaks the balance rule", 14)]], fill=LIGHT)
box(s, 8.95, 4.8, 4.0, 1.4, [[H("116 leave a step out", 26)], [S("the charge is dropped, not misordered; unstated: 0 of 90 succeed", 14)]], fill=LIGHT)

# ------------------------------------------------------------------ 17 violations
s = new("TITLE_ONLY", "Broken rules: binary wins again", (
    "First the 80 plans that broke a rule. The top four rows repeat the first study on more than "
    "twice as many plans, and the ranking is the same. Binary: 95% full success. Full trace: 76%. "
    "Minimal history: 62%. Self-critique: 41%. Binary is 32.5 points ahead of minimal history, with a "
    "95% interval of 21 to 44, and 19 points ahead of full trace, interval 9.5 to 29. The amber "
    "segments are again deleted steps: 18 plans for full trace, 29 for minimal history. The lower "
    "four rows add the completeness check. It recovers part of the loss: full trace goes from 76 to "
    "89%, minimal history from 62 to 80%. It does not change binary. The last row also shows the "
    "simulated state, and reaches 96%."))
outcome_chart(s, 0.3, 1.55, 8.5, 4.75, [
    ("Binary", 76, 3, 0, 1), ("Full trace", 61, 18, 0, 1), ("Minimal history", 50, 29, 0, 1),
    ("Self-critique", 33, 0, 46, 1), ("Binary + check", 76, 2, 1, 1), ("Full trace + check", 71, 8, 0, 1),
    ("Minimal history + check", 64, 15, 0, 1), ("Full trace + check + state", 77, 2, 0, 1),
], total=80, step=20, names=V2_NAMES)
box(s, 8.95, 1.7, 4.0, 1.4, [[H("95%, 76%, 62%", 30)], [S("binary, full trace, minimal history · same ranking as the first study", 14)]], fill=PALE)
box(s, 8.95, 3.25, 4.0, 1.4, [[H("Binary +32.5 points", 26)], [S("over minimal history (95% interval +21.3 to +44.2)", 14)]], fill=LIGHT)
box(s, 8.95, 4.8, 4.0, 1.4, [[H("Detail still deletes steps", 26)], [S("18 and 29 plans; the completeness check recovers part: 89% and 80%", 14)]], fill=LIGHT)

# ------------------------------------------------------------------ 18 omission case
s = new("TITLE_ONLY", "The new failure: a step is left out", (
    "Here is one omission. The customer wants a jacket in order B switched to another variant, with "
    "the price difference on the gift card, and wants order A cancelled. The gift card starts at zero. "
    "Cancelling A refunds 267 dollars to the card, which then covers the charge. The initial plan "
    "cancels A and leaves the item change out. No rule is broken, so the rule checker says nothing. "
    "With the completeness check, the model is told that the item change on order B is missing. It "
    "returns the same plan, three rounds in a row. With the simulated state added, the feedback also "
    "shows what the plan does: after the cancel, the gift card balance goes from 0 to 267.58. The "
    "model adds the item change after the cancel in one round. Full success. The model did not forget "
    "the request. It believed the charge could not be paid, and only the state changed its mind."))
cols = (
    ("Initial plan", ("1 · cancel order A", LIGHT, False), ("item change on B left out", None, True),
     "No rule broken", "gift card balance at the start: $0", LIGHT),
    ("After the completeness check", ("1 · cancel order A", LIGHT, False), ("item change on B left out", None, True),
     "Same plan, three rounds", "told: “modify items on order B” is missing", LIGHT),
    ("After check + simulated state", ("1 · cancel order A", LIGHT, False), ("2 · modify items on B", PALE, False),
     "Full success", "shown: balance $0 → $267.58 after the cancel", PALE),
)
for i, (name, a, b, verdict, vsub, vfill) in enumerate(cols):
    x = 0.38 + i * 4.29
    chip(s, x, 1.7, name, w=3.99)
    box(s, x, 2.3, 3.99, 0.75, [H(a[0], 22)], fill=a[1], dashed=a[2])
    box(s, x, 3.2, 3.99, 0.75, [H(b[0], 22, MUTED if b[2] else INK)], fill=b[1], dashed=b[2])
    box(s, x, 4.2, 3.99, 1.15, [[H(verdict, 24)], [S(vsub, 14)]], fill=vfill)
box(s, 0.38, 5.6, 12.57, 0.7, [[H("Request:  ", 20), S("change the jacket in order B and put the difference on my gift card; also cancel order A", 16, INK)]], fill=LIGHT)

# ------------------------------------------------------------------ 19 omissions
s = new("TITLE_ONLY", "Left-out steps: only showing the state fixes them", (
    "Now all 116 plans that left a step out. Binary, full trace and minimal history are one row: the "
    "rule checker sees nothing wrong, so they give no feedback and fix nothing. That zero is by "
    "construction. Self-critique fixes 7. Naming the missing action, with any of the three checker "
    "conditions, fixes 14 to 16%; in 93 to 97 of the 116 repairs the model returns the same plan every "
    "round. Naming the action and showing the simulated state fixes 99 of 116, 85%, usually in one "
    "round. That is about 70 points more than the check alone, with a 95% interval of 56 to 84. By "
    "group: 28 of 28 when the customer stated the dependency, 71 of 88 when they did not. So the two "
    "failures need opposite feedback. For a broken rule, the bare verdict is best. For a left-out "
    "step, the model needs the state."))
outcome_chart(s, 0.3, 1.55, 8.5, 4.0, [
    ("Binary, full trace,\nminimal history", 0, 116, 0, 0), ("Self-critique", 7, 109, 0, 0),
    ("Binary + check", 16, 98, 2, 0), ("Full trace + check", 17, 98, 1, 0),
    ("Minimal history + check", 18, 94, 4, 0), ("Full trace + check + state", 99, 17, 0, 0),
], total=116, step=20, names=V2_NAMES)
box(s, 8.95, 1.7, 4.0, 1.15, [[H("Rule checker alone: 0", 26)], [S("no rule is broken, so there is no feedback", 14)]], fill=LIGHT)
box(s, 8.95, 3.0, 4.0, 1.15, [[H("Naming the step: 14 to 16%", 24)], [S("93 to 97 of 116 repeat the same plan", 14)]], fill=LIGHT)
box(s, 8.95, 4.3, 4.0, 1.15, [[H("Showing the state: 85%", 26)], [S("99 of 116 · +70 points (95% interval +56 to +84)", 14)]], fill=PALE)
box(s, 0.38, 5.6, 12.57, 0.7, [H("Broken rule: say less.  Left-out step: show the state.", 26)], fill=LIGHT)

# ------------------------------------------------------------------ 20 limitations
s = new("TITLE_ONLY", "Limitations", (
    "Four limits. One model at one effort level, Haiku 5.5 at low effort; a medium-effort run is "
    "incomplete. Second, the second study is exploratory: we changed the tasks and added the eighth "
    "condition after two pilots, so the omission result needs a frozen replication. Third, all 116 "
    "omissions come from one task pattern in 29 families, which is why that interval is wide, 72 to "
    "98%. Fourth, the tasks are generated and not reviewed by hand, the checker is validated against "
    "tau2 only, and plans stop at eight calls because of the database, so long plans are still open."))
lims = (
    ("One model, one effort level", "Haiku 5.5 at low effort; one repair per plan and condition"),
    ("The second study is exploratory", "tasks and the eighth condition changed after two pilots; not frozen"),
    ("Omissions come from one pattern", "116 plans from 29 refund-then-charge families; interval 72 to 98%"),
    ("Generated tasks, plans of up to 8 calls", "validated against tau2 only; what slicing buys on long plans is open"),
)
for i, (head, sub) in enumerate(lims):
    x = 0.38 + (i % 2) * 6.38
    y = 1.8 + (i // 2) * 2.25
    box(s, x, y, 6.19, 2.0, [[H(head, 28)], [S(sub, 15)]], fill=LIGHT)

# ------------------------------------------------------------------ 21 takeaways
s = new("TITLE_ONLY", "Takeaways", (
    "Four takeaways. One: a deterministic rule checker fixes what self-review misses, in both "
    "studies. Two: when the model broke a rule, the bare verdict was the best feedback, twice. More "
    "detail made the model delete the rejected step. Three: when the model left a step out, naming "
    "the step was not enough; showing the simulated state was. Four, the practical lesson: a repair "
    "loop needs two checks, the rules and the completeness of the plan, and what it says should "
    "depend on which one fired. The one condition that did both, full trace with the check and the "
    "state, reached 96% on violations and 85% on omissions. Thank you."))
for i, (head, sub) in enumerate((
    ("A rule checker fixes what self-review misses", "violations repaired with binary feedback: 100% and 95%  ·  self-critique: 42% and 41%"),
    ("For a broken rule, say less", "binary beat full trace and minimal history in both studies  ·  detail makes the model delete steps"),
    ("For a left-out step, show the state", "naming the missing action: 14 to 16%  ·  adding the simulated state: 85%"),
    ("Check rules and completeness; match the feedback to the error", "full trace + check + state: 96% on violations, 85% on omissions"),
)):
    y = 1.7 + i * 1.17
    box(s, 0.38, y + 0.15, 0.6, 0.6, [H(str(i + 1), 22)], fill=YELLOW)
    box(s, 1.2, y, 11.75, 0.95, [[H(head, 24)], [S(sub, 16)]], align="l")

# ------------------------------------------------------------------ 22 closing
new("Closing Slide", notes="Thank you. Questions?")

prs.save(OUT)
print("saved", OUT, len(prs.slides), "slides")
