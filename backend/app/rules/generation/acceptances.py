"""Accept lines become their opposite rule: "accepted IF A" → "IF NOT A THEN decline".

An accept line used to get no rule, so a whole eligibility section could disappear without any
problem being reported. Now step 2 answers every accept line, in one of two ways:
- an opposite rule: the LLM writes the line AS THE TEXT SAYS IT (who it's about, when they're
  accepted) and code builds the decline rule with opposite_of, so the logic can't slip;
- no opposite rule, with a reason: when the rest is also accepted, or other lines give it its
  own outcome. Shown to the reviewer, never silent.
"""

from pydantic import Field

from app.rules.domain.models import NAME_PATTERN, ConditionGroup, Strict
from app.rules.domain.opposite_conditions import opposite_of


class OppositeRule(Strict):
    """An accept line as the text says it, and the name of the decline rule code builds."""

    name: str = Field(pattern=NAME_PATTERN)  # the decline rule's name
    description: str  # the decline rule in plain words
    about: ConditionGroup | None  # who the line is about; null: every applicant
    accepted_when: ConditionGroup  # when they're accepted


class DraftAcceptance(Strict):
    requirement: int  # the number of the accept requirement
    # One nullable object, not optional fields: in strict JSON every field is required, so the
    # LLM would invent conditions for a line that has no opposite rule (DECISIONS #1)
    opposite_rule: OppositeRule | None
    # why there's no opposite rule (shown to the reviewer); "" when there is one
    no_rule_reason: str


def build_decline_conditions(opposite_rule: OppositeRule) -> ConditionGroup:
    """IF about AND NOT accepted_when (or just NOT accepted_when, about every applicant)."""
    not_accepted = opposite_of(opposite_rule.accepted_when)
    if opposite_rule.about is None:
        return not_accepted
    return ConditionGroup(match="all", items=[opposite_rule.about, not_accepted])
