"""The rules API's request and response bodies. The rulebook shapes themselves (Parameter, Rule)
come from models.py, so the API, the LLM and the database all use the same format."""

from datetime import datetime
from typing import Self

from pydantic import BaseModel

from app.rules.domain.models import Parameter, Rule
from app.rules.generation.extraction import JudgeVerdict, Proposal, VerdictKind
from app.rules.persistence.repository import RulebookVersion, RuleReview


class ProposeRequest(BaseModel):
    document: str  # the guideline file's stored name (from the documents list)


class SuggestedParameterResponse(BaseModel):
    parameter: Parameter
    problems: list[str]


class SuggestedRuleResponse(BaseModel):
    rule: Rule
    problems: list[str]  # found by code
    judge_verdict: JudgeVerdict | None  # None: not judged


class ProposalResponse(BaseModel):
    based_on_version: int | None
    document: str
    parameters: list[SuggestedParameterResponse]
    rules: list[SuggestedRuleResponse]
    already_exist: list[str]  # suggestions left out: the current rulebook already has them
    repair_rounds: int
    not_handled: list[str]  # requirements in the document that no rule was written for
    requirement_without_rules: list[str]  # accept lines with no opposite rule, with the reason
    judge_notes: list[str]  # the judge's doubts about those lines

    @classmethod
    def from_proposal(cls, proposal: Proposal) -> Self:
        return cls(
            based_on_version=proposal.based_on_version,
            document=proposal.document,
            parameters=[
                SuggestedParameterResponse(parameter=s.parameter, problems=s.problems)
                for s in proposal.parameters
            ],
            rules=[
                SuggestedRuleResponse(
                    rule=suggested.rule,
                    problems=suggested.problems,
                    judge_verdict=suggested.judge_verdict,
                )
                for suggested in proposal.rules
            ],
            already_exist=proposal.already_exist,
            repair_rounds=proposal.repair_rounds,
            not_handled=proposal.not_handled,
            requirement_without_rules=proposal.requirement_without_rules,
            judge_notes=proposal.judge_notes,
        )


class RuleReviewRequest(BaseModel):
    """The reviewer's decision on one suggested rule, with the judge's verdict on it."""

    rule: Rule
    judge_verdict: VerdictKind | None
    judge_reasoning: str | None
    approved: bool

    def to_review(self) -> RuleReview:
        return RuleReview(
            rule=self.rule,
            judge_verdict=self.judge_verdict,
            judge_reasoning=self.judge_reasoning,
            approved=self.approved,
        )


class SaveVersionRequest(BaseModel):
    """The additions a human approved, and the version the proposal was based on."""

    based_on_version: int | None
    parameters: list[Parameter]
    rules: list[Rule]
    note: str | None = None
    reviews: list[RuleReviewRequest] = []  # every suggested rule, approved or not


class ReviewSummaryResponse(BaseModel):
    judged: int  # reviewed rules the judge called correct or incorrect
    agreed: int  # of those, the ones the reviewer decided the same way


class RulebookVersionResponse(BaseModel):
    version: int
    approved_at: datetime
    note: str | None
    parameters: list[Parameter]
    rules: list[Rule]

    @classmethod
    def from_version(cls, version: RulebookVersion) -> Self:
        return cls(
            version=version.version,
            approved_at=version.approved_at,
            note=version.note,
            parameters=version.rulebook.parameters,
            rules=version.rulebook.rules,
        )
