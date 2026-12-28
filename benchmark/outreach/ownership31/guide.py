"""Generate the experiment map for the r32 offline package."""

from pathlib import Path
from reportlab.pdfgen.canvas import Canvas
from reportlab.lib.colors import HexColor

c = Canvas(str(Path(__file__).with_name("guide.pdf")), pagesize=(612, 792), invariant=1)
c.setTitle("DataMechBench | Choose a comparison")
ink = "#183249"
green = "#006956"


def label(x, y, s, size=10, font="Helvetica", color=ink):
    if c.stringWidth(s, font, size) > 580 - x:
        raise ValueError(s)
    c.setFillColor(HexColor(color))
    c.setFont(font, size)
    c.drawString(x, y, s)


def band(y, h, color):
    c.setFillColor(HexColor(color))
    c.rect(32, y, 548, h, fill=1, stroke=0)


label(
    34,
    751,
    "DATAMECHBENCH     /     RESEARCH GUIDE                                             TRANSFER R32     /     01",
    10,
    "Helvetica-Bold",
    green,
)
label(34, 712, "Which rule should I change?", 28, "Times-Bold")
label(
    34,
    687,
    "Start with demo/index.html. Choose one seller and see which customers pay more than the model is worth.",
)
band(578, 85, "#E4F1ED")
for x, title, a, b, d in [
    (44, "1   Score", "Validation hits", "Banzhaf or Shapley", "Score per offer"),
    (181, "2   Purchase", "Scores and slots", "Rank, break ties, pay", "Receipts by owner"),
    (315, "3   Deliver", "Winning offers", "Count each row once", "Validation and test hits"),
    (450, "4   License", "Validation bids", "McAfee auction", "Loss per customer"),
]:
    label(x, 642, title, 11, "Helvetica-Bold", green)
    for j, t in enumerate([a, b, d]):
        label(x, 624 - 15 * j, t, 9.3)
    if x < 450:
        label(x + 117, 618, ">", 12, "Helvetica-Bold", green)
label(
    34,
    554,
    "Swap a rule within a row. A new row can change the population, information or outcome.",
    11,
    "Helvetica-Bold",
)
for x, s in [
    (43, "Question"),
    (186, "Cases and permitted inputs"),
    (392, "Readout and entry point"),
]:
    label(x, 525, s, 10, "Helvetica-Bold", green)
for j, (q, info, outcome, detail, script) in enumerate(
    [
        (
            "Does splitting pay?",
            "18 tasks, 8 sellers, validation scores",
            "Expected payment by owner",
            "3 nearest neighbors, 3 equal payments",
            "overlap_trial.py",
        ),
        (
            "Who else is affected?",
            "Same games, change slot count or pay",
            "Payment vector and gain size",
            "No new training or customer outcomes",
            "payout_design.py",
        ),
        (
            "Does access matter?",
            "Same tasks, reserve a public sample",
            "Hits, sales, losses by customer",
            "1 or 3 neighbors, or ridge regression",
            "chain/chain.py",
        ),
        (
            "Do specialists differ?",
            "Same tasks, feature order and sizes",
            "Gains with downstream harm",
            "3 neighbors, 480 or 960 examples",
            "ownership/run.py",
        ),
        (
            "Do old scores help?",
            "12 UCI regressions, 6 sellers, ridge",
            "Gains from selected attempts",
            "Earlier scores and new examples",
            "disclosure_trial.py",
        ),
        (
            "What should I buy?",
            "13 classifications, 8 sellers, sizes, asks",
            "Delivered rows and test accuracy",
            "Logistic regression and random forest",
            "example_buyer.py",
        ),
        (
            "Who gains from trade?",
            "12 other regressions, 6 resellers",
            "Losses for returning buyers",
            "Ridge and forest, matched license sales",
            "license_fallback.py",
        ),
    ]
):
    y = 499 - 44 * j
    if j % 2 == 0:
        band(y - 22, 40, "#F0F4F5")
    label(43, y, q, 10, "Helvetica-Bold")
    label(186, y, info, 9.4)
    label(186, y - 14, detail, 9.2)
    label(392, y, outcome, 9.5)
    label(392, y - 14, script, 9, "Courier", green)
label(34, 184, "How to add a buyer", 16, "Times-Bold")
for j, s in enumerate(
    [
        "In example_buyer.py, buy(sizes, asks, budget) returns a mapping from seller IDs to payments.",
        "Reserve the budget before seeing test outcomes. Keep the offers fixed and vary the bonus rule.",
        "Validate the receipts, check which sellers deliver, then score the delivered records on the same test split.",
        "The 17 mechanism families use the core evaluator. The studies above have separate replay scripts.",
        "Each classification task contributes one source. Repeated seeds and seller choices share that source.",
    ]
):
    label(34, 163 - 15 * j, s, 10)
band(40, 39, "#E4F1ED")
label(
    43,
    63,
    "Paths without a directory start at code/benchmark/scripts. See code/benchmark/docs/market_audits.md",
    10,
)
label(
    43,
    49,
    "for the exact commands, estimated quantities and data requirements. The HTML demo runs offline.",
    10,
)
c.save()
