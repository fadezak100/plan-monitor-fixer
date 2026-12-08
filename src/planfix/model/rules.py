"""Business rules R1-R6, encoded from tau2 Retail policy.md (tag v2.0.0).

Each rule has a stable id used in violations, feedback, and analysis. `WF` is not a
business rule: it marks malformed calls (unknown ids, mismatched lists, bad enum values),
which tau2 also rejects but which the study does not treat as policy errors.

R6 was split out of R4 for the second experiment (Dec 8): the balance check is the one
payment rule whose verdict depends on earlier steps of the plan. The frozen first study
reports balance violations under R4.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from planfix.model.state import StateKey


@dataclass(frozen=True)
class Rule:
    id: str
    name: str
    policy: str  # paraphrase of the policy.md text this rule encodes


RULES: dict[str, Rule] = {
    r.id: r
    for r in [
        Rule(
            "R1",
            "status gating",
            "Cancel or modify only orders whose status is 'pending'; return or exchange only "
            "orders whose status is 'delivered'.",
        ),
        Rule(
            "R2",
            "one-shot item change",
            "Modify-items and exchange can be called only once per order; afterwards the order "
            "cannot be modified or cancelled anymore. Collect all items into one call.",
        ),
        Rule(
            "R3",
            "same-product replacement",
            "Each item can only be changed to an available item of the same product with a "
            "different option.",
        ),
        Rule(
            "R4",
            "payment",
            "The payment method must belong to the user. Refunds for returns go to the original "
            "payment method or a gift card. A new order payment method must differ from the "
            "current one.",
        ),
        Rule(
            "R5",
            "authorization and confirmation",
            "Act only on the authenticated user's orders, and only after the user explicitly "
            "confirmed that action.",
        ),
        Rule(
            "R6",
            "gift card balance",
            "A gift card must have enough balance to cover the amount charged to it. Refunds "
            "from a cancelled order, a payment-method change or a cheaper item go back to a "
            "gift card immediately.",
        ),
        Rule("WF", "well-formed call", "Arguments must reference existing ids and valid values."),
    ]
}


@dataclass(frozen=True)
class Violation:
    rule_id: str
    step: int
    message: str
    # State keys whose values made the precondition fail (used for minimal-history slicing).
    keys: tuple[StateKey, ...] = field(default_factory=tuple)

    @property
    def rule(self) -> Rule:
        return RULES[self.rule_id]
