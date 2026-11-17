"""Build the final presentation on the Waterloo template. Usage: build_deck.py template.pptx out.pptx"""
import copy
import sys

from lxml import etree
from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.dml.color import RGBColor
from pptx.enum.chart import XL_CHART_TYPE, XL_LABEL_POSITION, XL_LEGEND_POSITION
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
BLACK, GOLD, SILVER = RGBColor(0, 0, 0), RGBColor(0xFE, 0xD3, 0x4C), RGBColor(0xBF, 0xBF, 0xBF)
STOPS = ["Problem", "Method", "Setup", "Results", "Takeaways"]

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


def style_chart(chart, legend=True):
    chart.font.name = BODY
    chart.font.size = Pt(12)
    chart.has_title = False
    chart.has_legend = legend
    if legend:
        chart.legend.position = XL_LEGEND_POSITION.TOP
        chart.legend.include_in_layout = False
        chart.legend.font.size = Pt(12)
    va = chart.value_axis
    va.has_major_gridlines = True
    va.major_gridlines.format.line.color.rgb = RGBColor(0xDF, 0xDF, 0xDF)
    va.format.line.fill.background()
    va.tick_labels.font.size = Pt(11)
    chart.category_axis.format.line.color.rgb = RGBColor(0xA2, 0xA2, 0xA2)
    chart.category_axis.tick_labels.font.size = Pt(11)


def outcome_chart(slide, x, y, w, h, rows):
    """rows: (label, success, goal lost, rule broken) -> stacked horizontal bars."""
    data = CategoryChartData()
    data.categories = [r[0] for r in rows]
    names = ["Full success", "Rule-compliant, goal lost", "Still breaks a rule"]
    for k, name in enumerate(names):
        data.add_series(name, [r[k + 1] for r in rows])
    gf = slide.shapes.add_chart(XL_CHART_TYPE.BAR_STACKED, Inches(x), Inches(y), Inches(w), Inches(h), data)
    ch = gf.chart
    style_chart(ch)
    ch.category_axis.reverse_order = True
    ch.category_axis.tick_labels.font.size = Pt(13)
    ch.value_axis.maximum_scale = 36
    ch.value_axis.major_unit = 6
    ch.value_axis.tick_label_position  # keep default
    plot = ch.plots[0]
    plot.gap_width = 55
    plot.overlap = 100
    for k, (ser, color) in enumerate(zip(plot.series, (GOLD, BLACK, SILVER))):
        ser.format.fill.solid()
        ser.format.fill.fore_color.rgb = color
        ser.format.line.color.rgb = RGBColor(255, 255, 255)
        ser.format.line.width = Pt(2)
        for i, r in enumerate(rows):
            v = r[k + 1]
            if v:
                dl = ser.points[i].data_label
                tf = dl.text_frame
                tf.text = str(v)
                f = tf.paragraphs[0].runs[0].font
                f.size, f.bold, f.name = Pt(14), True, BODY
                f.color.rgb = RGBColor(255, 255, 255) if color == BLACK else BLACK
                dl.position = XL_LABEL_POSITION.CENTER
    return ch


# ------------------------------------------------------------------ 1 title
s = new("TITLE", notes=(
    "This is our CS884 final project. The question: when an LLM agent plans a sequence of tool calls, "
    "can a deterministic checker catch plans that break business rules, and what should the checker tell "
    "the model so it repairs the plan? The short version is in the subtitle: the checker helps, and more "
    "feedback does not."))
tf = s.shapes.title.text_frame
tf.text = "Checking and Repairing Tool-Use Plans Against Business Rules"
tf.paragraphs[0].runs[0].font.size = Pt(37)
p = tf.add_paragraph()
r = p.add_run()
r.text = "A checker helps, more feedback does not  ·  CS884 final project"
r.font.size = Pt(15)
r.font.bold = False
p.space_before = Pt(10)
for ph in s.placeholders:
    i = ph.placeholder_format.idx
    if i == 1:
        ph.text_frame.text = "Fadi Zaqout"
        for name in ("Mohammed Zakout", "Mazen El Sedfy"):
            ph.text_frame.add_paragraph().text = name
date = box(s, 0.5, 3.63, 1.29, 0.41, [B("Fall 2026", 10)], fill=YELLOW)

# ------------------------------------------------------------------ 2 roadmap
s = new("TITLE_ONLY", "Roadmap", (
    "Five stops. First the problem: plans that break rules which depend on order. Then the method: a "
    "formal model, a checker, and four kinds of feedback. Then the setup, including why we had to build "
    "our own tasks. Most of the time goes to the results. We end with limits and takeaways."))
ln = s.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Inches(1.25), Inches(3.55), Inches(11.7), Inches(3.55))
_st = ln._element.find(qn("p:style"))
if _st is not None:
    ln._element.remove(_st)
line_color(ln.line, GRAY)
ln.line.width = Pt(3)
for i, name in enumerate(STOPS):
    cx = 1.25 + i * 2.6125
    big = name == "Results"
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
divider(1, "Method", "A formal model, a checker, and four kinds of feedback",
        "Next, the method: the plan-check-repair loop, the formal model behind the checker, and the four feedback conditions.")

# ------------------------------------------------------------------ 6 pipeline
s = new("TITLE_ONLY", "Plan, check, repair", (
    "The setting is plan-then-execute. The model gets everything at once: the request, the customer's "
    "data, and the actions the customer confirmed. It outputs the whole ordered list of write calls. The "
    "checker simulates that plan on a formal model. If no rule is broken, the plan runs in the tau2 "
    "environment and is scored. If a rule is broken, we generate feedback, append it to the same "
    "conversation, and ask for a corrected plan, at most twice."))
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
box(s, 7.16, 4.1, 2.7, 1.2, [[H("Feedback", 24)], [S("one of four conditions", 13)]], fill=PALE)
arrow(s, 7.11, 4.7, 6.52, 4.7)
box(s, 3.77, 4.1, 2.7, 1.2, [[H("Repair", 24)], [S("same conversation, ≤ 2 rounds", 13)]], fill=PALE)
arrow(s, 5.12, 4.05, 5.12, 3.25)
box(s, 5.2, 3.42, 1.5, 0.4, [B("new plan", 11)], align="l")
box(s, 0.38, 5.65, 12.57, 0.65, [H("Nothing runs until the checker accepts the whole plan", 24)], fill=LIGHT)

# ------------------------------------------------------------------ 7 rules
s = new("TITLE_ONLY", "The checker: seven tools, five rules", (
    "The checker is a transition system. State is the orders, payment methods, the authenticated user "
    "and what the customer confirmed. The seven Retail write tools are actions with preconditions and "
    "effects. The five rules come from the Retail policy. Four of them look at one call. R2 is different: "
    "it depends on what earlier steps did, so it constrains order and batching. Simulating a plan gives, "
    "per step, the violations, the state it read and wrote, and the changes. The goal is checked at the "
    "end and never shown to the model."))
table(s, 0.38, 1.65, [1.1, 8.47, 3.0], [
    ["Rule", "Content", "Depends on"],
    ["R1", "Cancel or modify only pending orders; return or exchange only delivered ones", "one call"],
    ["R2", "Items can be modified or exchanged once per order; then the order is locked", "earlier steps"],
    ["R3", "A replacement is an available item of the same product, different option", "one call"],
    ["R4", "Payment methods belong to the user; a gift card must cover its charge", "one call"],
    ["R5", "Act only on the user's own orders and only on confirmed actions", "one call"],
], highlight=(2,), size=14, row_h=0.56)
box(s, 0.38, 5.3, 12.57, 1.0, [[H("simulate(plan): violations, state read and written, state changes, per step", 26)],
                              [S("the task's goal is checked at the end and is never shown to the model", 15)]], fill=LIGHT)

# ------------------------------------------------------------------ 8 feedback
s = new("TITLE_ONLY", "Four feedback conditions", (
    "These are the four things we can say after a failed plan. Binary: only that the plan breaks the "
    "policy. Full trace: the failing step, the violated rule, and every step with its state changes. "
    "Minimal history, our proposal: the failing step, the rule, and only the earlier steps that caused "
    "the failure, found by a backward slice over the state the failed precondition read. Self-critique: "
    "no checker; the model is asked to review its own plan. All four start from the same failed plan "
    "and the same conversation. A test checks that feedback never contains the hidden goal."))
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
box(s, 0.38, 5.25, 12.57, 1.0, [[H("Same failed plan, same conversation, at most two rounds", 26)],
                               [S("feedback never contains the hidden goal (enforced by a test)", 15)]], fill=LIGHT)

# ------------------------------------------------------------------ 9 setup divider
divider(2, "Setup", "Tasks, protocol, and validating the checker",
        "Now the setup. The main story here is that we had to change the task set, because the model would not fail.")

# ------------------------------------------------------------------ 10 tasks
s = new("TITLE_ONLY", "No errors on tau2 tasks, so we built trap tasks", (
    "Our plan was to adapt tau2 Retail tasks. We adapted 25. In pilot probes, Opus 5.5 at medium effort "
    "broke no rule in 75 plans, and Haiku 5.5 at low effort broke none in 25. With nothing to repair, "
    "there is no study. So we wrote a generator. It builds task families from the tau2 database where "
    "only one ordering or batching of the calls is valid, and the customer mentions the actions in a "
    "different order. Each family has a plain form, one short message, and a long form, where the same "
    "requests are scattered through a long chat. Every task is validated before it is written."))
box(s, 0.38, 1.75, 3.6, 1.6, [[H("0 / 75", 44)], [S("Opus 5.5, medium effort, adapted tau2 tasks", 14)]], fill=LIGHT)
box(s, 0.38, 3.55, 3.6, 1.6, [[H("0 / 25", 44)], [S("Haiku 5.5, low effort, same tasks", 14)]], fill=LIGHT)
arrow(s, 4.1, 3.45, 4.9, 3.45, width=3.5)
box(s, 5.05, 1.75, 7.9, 1.6, [[H("200 generated trap tasks", 34)],
                             [S("100 families, each in a plain and a long form", 16)]], fill=PALE)
box(s, 5.05, 3.55, 7.9, 1.6, [[H("One valid order; the customer says it in another", 24)],
                             [S("7 patterns: address or payment after items, split item changes, split exchanges, and combinations over one or two orders", 14)]], fill=LIGHT)
chip(s, 0.38, 5.55, "Validated", w=1.6)
box(s, 2.15, 5.4, 10.8, 0.75, [B("the valid plan passes the checker and tau2 and reaches the goal; the mention-order plan breaks a rule", 15)], align="l")

# ------------------------------------------------------------------ 11 protocol
s = new("TITLE_ONLY", "Protocol: frozen before any run", (
    "One model, Haiku 5.5 at low effort, chosen because stronger settings gave no failures. Prompts, "
    "configuration and tasks were frozen under a git tag before any study run. Each of the 200 tasks was "
    "planned three times. Every plan that broke a rule was repaired under all four conditions. A final "
    "plan is a full success if the checker finds no violation, the hidden goal holds, and tau2 agrees. "
    "Comparisons are paired on the failed plan, with bootstrap intervals clustered by task family. "
    "We validated the checker against tau2 on bounded plans: 58,702 plans on the study tasks, no "
    "mismatch outside the documented differences."))
rows = (
    ("Model", "claude-haiku-5-5 at low effort"),
    ("Freeze", "prompts, configuration and tasks tagged before any study run"),
    ("Plans", "200 tasks × 3 runs = 600 initial plans"),
    ("Repairs", "every failed plan × 4 conditions"),
    ("Success", "no violation, the goal holds, and tau2 agrees"),
    ("Statistics", "paired on the failed plan; bootstrap intervals clustered by task family"),
)
for i, (k, v) in enumerate(rows):
    y = 1.7 + i * 0.6
    chip(s, 0.38, y, k)
    box(s, 2.5, y, 10.45, 0.45, [B(v, 16)], align="l")
box(s, 0.38, 5.45, 12.57, 0.85, [[H("Checker against tau2: 58,702 bounded plans, 0 mismatches", 28)]], fill=PALE)

# ------------------------------------------------------------------ 12 results divider
divider(3, "Results", "Initial plans, repair, and one ablation",
        "Now the results: how often the first plan fails, what each feedback condition does with the failed plans, and a follow-up on why.", dark=True)

# ------------------------------------------------------------------ 13 initial plans
s = new("TITLE_ONLY", "6% of initial plans break a rule, all the same way", (
    "All 600 calls returned a well-formed plan. 36 broke a rule, from 27 of the 100 families. The chart "
    "shows the share by pattern and form. Almost all failures are on two patterns that end with an "
    "address change after the item change. And in fact all 36 failures are that one mistake: an address "
    "or payment change after the item modification. No plan split a batch. Two surprises. The long form "
    "failed less than the plain form, 2% against 10%. And tau2 itself accepts 34 of these 36 plans, "
    "because it does not enforce the lock. The policy says error; only the checker catches it."))
data = CategoryChartData()
pats = [("items, then address", 19, 60, 4, 60), ("two orders interleaved", 7, 45, 2, 45),
        ("item, address, item", 2, 45, 0, 45), ("items, address, payment", 0, 30, 1, 30),
        ("items, then payment", 1, 45, 0, 45), ("two item changes", 0, 45, 0, 45),
        ("two exchanges", 0, 30, 0, 30)]
data.categories = [p[0] for p in pats]
data.add_series("Plain form", [round(100 * p[1] / p[2], 1) for p in pats])
data.add_series("Long form", [round(100 * p[3] / p[4], 1) for p in pats])
gf = s.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED, Inches(0.3), Inches(1.6), Inches(8.5), Inches(4.75), data)
ch = gf.chart
style_chart(ch)
ch.value_axis.maximum_scale = 40
ch.value_axis.major_unit = 10
ch.value_axis.tick_labels.number_format = '0"%"'
ch.value_axis.tick_labels.number_format_is_linked = False
ch.category_axis.tick_labels.font.size = Pt(11)
plot = ch.plots[0]
plot.gap_width = 60
plot.overlap = -10
for k, (ser, color) in enumerate(zip(plot.series, (BLACK, GOLD))):
    ser.format.fill.solid()
    ser.format.fill.fore_color.rgb = color
    for i, p in enumerate(pats):
        dl = ser.points[i].data_label
        dl.text_frame.text = f"{p[1 + 2 * k]}/{p[2 + 2 * k]}"
        f = dl.text_frame.paragraphs[0].runs[0].font
        f.size, f.name = Pt(11), BODY
        dl.position = XL_LABEL_POSITION.OUTSIDE_END
box(s, 8.95, 1.75, 4.0, 1.45, [[H("36 of 600 plans", 34)], [S("6% · from 27 of 100 families", 15)]], fill=PALE)
box(s, 8.95, 3.35, 4.0, 1.35, [[H("One error type", 26)], [S("address or payment change after the item change", 14)]], fill=LIGHT)
box(s, 8.95, 4.85, 4.0, 1.35, [[H("tau2 accepts 34 of 36", 26)], [S("only the checker enforces the policy's lock", 14)]], fill=LIGHT)

# ------------------------------------------------------------------ 14 repair outcomes
s = new("TITLE_ONLY", "Only binary feedback kept every request", (
    "Here is what each condition did with the 36 failed plans. Yellow is a full success. Gray is a plan "
    "that still breaks the rule. Black is the interesting one: the plan is rule-compliant, but the goal "
    "is lost. All three checker conditions produced a rule-compliant plan in one round. Self-critique "
    "fixed 15 of 36 after two rounds, at twice the input tokens. But look at the black segments. Binary "
    "feedback gave 36 full successes. Full trace lost the goal 3 times. Minimal history, our proposal, "
    "lost it 8 times. The more the feedback said, the more requests were dropped."))
outcome_chart(s, 0.3, 1.55, 8.5, 3.95, [("Binary", 36, 0, 0), ("Full trace", 33, 3, 0),
                                        ("Minimal history (ours)", 28, 8, 0), ("Self-critique", 15, 0, 21)])
box(s, 8.95, 1.75, 4.0, 1.65, [[H("Checker: 100% rule-compliant in one round", 24)],
                              [S("self-critique: 42% after two rounds", 14)]], fill=PALE)
box(s, 8.95, 3.55, 4.0, 1.65, [[H("Goal lost: 0, 3, 8", 30)],
                              [S("binary, full trace, minimal history", 14)]], fill=LIGHT)
box(s, 0.38, 5.6, 12.57, 0.7, [H("The more the feedback said, the more requests were dropped", 26)], fill=LIGHT)

# ------------------------------------------------------------------ 15 paired differences
s = new("TITLE_ONLY", "Binary beats minimal history by 22 points", (
    "These are paired differences in full success on the same 36 failed plans, with 95% intervals from "
    "resampling task families. Binary is 22 points above minimal history, and that interval excludes "
    "zero. Binary against full trace, and full trace against minimal history, point the same way but "
    "their intervals touch zero. Every checker condition is far above self-critique. So for question "
    "one the answer is yes, the checker helps. For question two the answer is no: selected history did "
    "not help, and here it hurt. We also counted new rule violations introduced by repair: there were none."))
table(s, 0.38, 1.7, [5.6, 2.6, 4.37], [
    ["Full success: first minus second", "Difference", "95% interval"],
    ["Binary vs minimal history", "+22.2 points", "+10.5 to +35.0"],
    ["Binary vs full trace", "+8.3 points", "0.0 to +18.2"],
    ["Full trace vs minimal history", "+13.9 points", "0.0 to +27.0"],
    ["Minimal history vs self-critique", "+36.1 points", "+13.9 to +57.1"],
    ["Full trace vs self-critique", "+50.0 points", "+29.7 to +68.6"],
    ["Binary vs self-critique", "+58.3 points", "+42.9 to +73.0"],
], highlight=(1,), size=15, row_h=0.52)
box(s, 0.38, 5.55, 12.57, 0.75, [[H("No repair introduced a new rule violation", 26)]], fill=LIGHT)

# ------------------------------------------------------------------ 16 case study
s = new("TITLE_ONLY", "Case study: the step is deleted, not moved", (
    "One task shows the mechanism. The customer wants a different camera variant and then wants the "
    "order shipped to the office. The initial plan modifies the items, then the address, and the "
    "checker rejects step 2. With binary feedback, the model re-plans: address first, then items. Full "
    "success. With minimal history, the model keeps the item change and deletes the address change. "
    "That plan breaks no rule, so the checker accepts it and the loop stops. We cannot tell the model "
    "the goal is unmet without leaking the goal. All 11 goal-lost repairs in the frozen runs have this shape."))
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

# ------------------------------------------------------------------ 17 ablation
s = new("TITLE_ONLY", "Which part of the feedback causes the deletions?", (
    "This part is exploratory: we ran it after seeing the frozen results. We added two variants that "
    "sit between binary and minimal history. Naming only the failing step: 36 of 36, no deletions. So "
    "pointing at the step is not the problem. Adding the violation message and the causal history, but "
    "without the policy text: 15 deletions, the worst result. Adding the policy text back, which is the "
    "frozen minimal history: 8 deletions. Our first guess was that the policy sentence caused the "
    "deletions. That was wrong; the policy text helps. The deletions come with the violation message "
    "and history, which say the step is no longer allowed."))
chip(s, 0.38, 1.6, "Exploratory, run after the freeze", w=3.6, h=0.4)
outcome_chart(s, 0.3, 2.0, 8.5, 3.6, [("Binary", 36, 0, 0), ("+ failing step", 36, 0, 0),
                                      ("+ message and history", 21, 15, 0), ("+ policy text (ours)", 28, 8, 0)])
box(s, 8.95, 1.75, 4.0, 1.35, [[H("Naming the step: no deletions", 24)]], fill=LIGHT)
box(s, 8.95, 3.25, 4.0, 1.35, [[H("Message and history: deletions appear", 24)],
                              [S("“… is no longer allowed”", 14)]], fill=PALE)
box(s, 8.95, 4.75, 4.0, 1.35, [[H("Policy text reduces them", 24)], [S("58% without it, 78% with it", 14)]], fill=LIGHT)

# ------------------------------------------------------------------ 18 takeaways divider
divider(4, "Takeaways", "Limits of the study, and what we learned",
        "Last section: what this study cannot show, and what we take from it.")

# ------------------------------------------------------------------ 19 limitations
s = new("TITLE_ONLY", "Limitations", (
    "Four limits. First, all 36 failures are one error type on plans of two or three calls. On plans "
    "that short, minimal history and full trace differ by about one line, so we cannot say what slicing "
    "buys on long plans. Second, the sample is small: 36 failed plans from 27 families, one model at one "
    "effort level, one repair attempt per plan and condition. Third, the error is defined by the policy "
    "text; tau2's code accepts 34 of the 36 plans. Fourth, the tasks are generated and were not reviewed "
    "by hand, the checker was validated against tau2 only, and the ablation is exploratory."))
lims = (
    ("One error type, short plans", "2 or 3 calls; minimal history and full trace differ by about one line"),
    ("36 failed plans, one model", "27 families; Haiku 5.5 at low effort; one repair per plan and condition"),
    ("The policy says error, tau2 does not", "tau2 accepts 34 of the 36 failed initial plans"),
    ("Generated tasks, tau2-only validation", "templated tasks, no independent reference model, exploratory ablation"),
)
for i, (head, sub) in enumerate(lims):
    x = 0.38 + (i % 2) * 6.38
    y = 1.8 + (i // 2) * 2.25
    box(s, x, y, 6.19, 2.0, [[H(head, 28)], [S(sub, 15)]], fill=LIGHT)

# ------------------------------------------------------------------ 20 takeaways
s = new("TITLE_ONLY", "Takeaways", (
    "Four takeaways. One: a deterministic rule checker fixes what self-review misses. Two: on this task "
    "set more feedback did not help, and our minimal history did worst among the checker conditions. "
    "Three: the cost of repair was not a new violation but a dropped request, which a rule checker "
    "cannot see. Four, the practical lesson: a repair loop should also check that the repaired plan "
    "still serves the request, for example by comparing the tool and order pairs before and after, and "
    "feedback wording should be treated as an experimental variable. Whether slicing pays off on long "
    "plans is still open. Thank you."))
for i, (head, sub) in enumerate((
    ("A rule checker fixes what self-review misses", "100% rule-compliant in one round  ·  self-critique 42%"),
    ("More feedback did not help; minimal history did worst", "full success: binary 100%  ·  full trace 92%  ·  minimal history 78%"),
    ("Repair's hidden cost is a dropped request, not a new violation", "the model deletes the rejected step  ·  a rule checker cannot see it"),
    ("Check that the repaired plan still serves the request", "compare (tool, order) pairs before and after  ·  treat feedback wording as a variable"),
)):
    y = 1.7 + i * 1.17
    box(s, 0.38, y + 0.15, 0.6, 0.6, [H(str(i + 1), 22)], fill=YELLOW)
    box(s, 1.2, y, 11.75, 0.95, [[H(head, 24)], [S(sub, 16)]], align="l")

# ------------------------------------------------------------------ 21 closing
new("Closing Slide", notes="Thank you. Questions?")

prs.save(OUT)
print("saved", OUT, len(prs.slides), "slides")
