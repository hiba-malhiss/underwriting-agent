"""Reading guidelines in 2 steps, so a missed rule shows up as a problem instead of silence.

Step 1: the LLM lists every requirement in the text, with its exact quote and the outcome the
text states. Code numbers them, checks each quote, and decides which need a rule.

Step 2: the LLM writes a rule for each requirement, or an acceptance for each "accept" line (code
builds its opposite rule, acceptances.py). Code gives each rule its requirement's quote, checks
each outcome, and checks that every requirement got an answer.

Nothing is saved here. The rules then go through the usual checks (extraction.py).
"""

from dataclasses import dataclass, field, replace
from typing import Literal

from pydantic import Field

from app.infrastructure.document_reader import DocumentText
from app.rules.domain.models import Outcome, Parameter, Rule, Rulebook, RuleLogic, Source, Strict
from app.rules.generation.acceptances import DraftAcceptance, build_decline_conditions
from app.rules.generation.extraction import (
    Proposal,
    check_suggestions,
    locate_quote,
    problems_to_fix,
)

# What the text says happens to the applicant. accept_with_terms: eligible with a waiting
# period, an exclusion or a loading
StatedOutcome = Literal["accept", "accept_with_terms", "refer", "decline", "require_document"]

# The outcome a rule must have for each stated outcome. "accept" has no entry: its rule is the
# opposite rule built by code. accept_with_terms is referred: rules have no outcome for terms yet
RULE_OUTCOME: dict[StatedOutcome, Outcome] = {
    "accept_with_terms": "refer",
    "refer": "refer",
    "decline": "decline",
    "require_document": "require_document",
}


# ---- Step 1: requirements ----


class Requirement(Strict):
    """One requirement as the LLM writes it."""

    quote: str = Field(min_length=1)
    summary: str  # the requirement in one full sentence, readable without the text
    outcome: StatedOutcome
    covered_by: str | None  # the current rule that already does exactly this, if any


class RequirementList(Strict):
    requirements: list[Requirement]


@dataclass(frozen=True)
class CheckedRequirement:
    """A requirement after code checked it: numbered, its quote located, its problems listed."""

    number: int
    summary: str
    outcome: StatedOutcome
    covered_by: str | None
    source: Source  # with the real page(s) when the quote was found
    problems: list[str] = field(default_factory=list)

    @property
    def needs_rule(self) -> bool:
        """No current rule covers it, so step 2 must answer it."""
        return self.covered_by is None


def validate_requirements(
    answer: RequirementList, text: DocumentText, document_name: str, current: Rulebook | None
) -> tuple[list[CheckedRequirement], list[str]]:
    """Number the requirements, locate each quote in the text, and check each covered_by names a
    current rule. Returns the checked requirements and every problem."""
    current_rule_names = {rule.name for rule in current.rules} if current else set()
    checked_requirements = []
    for number, requirement in enumerate(answer.requirements, start=1):
        source, problems = locate_quote(requirement.quote, text, document_name)
        covered_by = requirement.covered_by
        if covered_by is not None and covered_by not in current_rule_names:
            problems.append(f"covered_by: there is no current rule '{covered_by}'")
        checked_requirements.append(
            CheckedRequirement(
                number=number,
                summary=requirement.summary,
                outcome=requirement.outcome,
                covered_by=covered_by,
                source=source,
                problems=problems,
            )
        )

    all_problems = []
    for requirement in checked_requirements:
        for problem in requirement.problems:
            all_problems.append(f"requirement {requirement.number}: {problem}")
    return checked_requirements, all_problems


# ---- Step 2: rules ----


class DraftRule(RuleLogic):
    """One rule as the LLM writes it, with the requirement it encodes."""

    requirement: int


class DraftRulebook(Strict):
    """The LLM's whole step 2 answer."""

    parameters: list[Parameter]  # first: the rules may only use known parameters
    rules: list[DraftRule]  # for every requirement except "accept"
    acceptances: list[DraftAcceptance]  # for every "accept" requirement


def build_and_validate_rules(
    draft: DraftRulebook,
    requirements: list[CheckedRequirement],
    current: Rulebook | None,
    text: DocumentText,
    document_name: str,
    based_on_version: int | None,
) -> tuple[Proposal, list[str]]:
    """Turn the LLM's answer into a Proposal for the reviewer, and list every problem to fix."""
    # 1. Build the rules: the LLM's own, and the opposite rules of the accept lines
    normal_rules, problems_by_rule, rules_without_requirement = build_normal_rules(
        draft, requirements
    )
    opposite_rules, accepted_without_rule, acceptance_problems = build_opposite_rules(
        draft, requirements
    )
    all_rules = Rulebook(
        parameters=normal_rules.parameters, rules=normal_rules.rules + opposite_rules
    )
    for rule_name, wrong_outcome in validate_rule_outcomes(draft, requirements).items():
        problems_by_rule.setdefault(rule_name, []).extend(wrong_outcome)

    # 2. The usual checks (quotes, the rulebook's shape, duplicates of current rules); each rule
    # is created with all its problems, so the reviewer sees them too
    proposal = check_suggestions(
        all_rules, current, text, document_name, based_on_version, problems_by_rule
    )

    # 3. Requirements the LLM didn't answer (not the accept lines it chose to leave without a
    # rule: those have a reason)
    unanswered = find_unanswered_requirements(draft, requirements)
    proposal = replace(
        proposal,
        not_handled=[describe_requirement(requirement) for requirement in unanswered],
        requirement_without_rules=accepted_without_rule,
    )

    # 4. Every problem, for the repair loop: those on the rules, and those with no rule to show
    # them on
    problems = problems_to_fix(proposal)
    problems += rules_without_requirement
    problems += acceptance_problems
    for requirement in unanswered:
        problems.append(f"{describe_requirement(requirement)}: no rule written for it")
    return proposal, problems


def build_normal_rules(
    draft: DraftRulebook, requirements: list[CheckedRequirement]
) -> tuple[Rulebook, dict[str, list[str]], list[str]]:
    """The LLM's rules, each with its requirement's quote. Returns the rules, the problems of
    the rules kept (by rule name: a rule written for an accept line is kept but flagged), and
    the problems of the rules left out (they point to no requirement)."""
    requirements_by_number = {requirement.number: requirement for requirement in requirements}
    rules, problems_by_rule, rules_without_requirement = [], {}, []
    for draft_rule in draft.rules:
        requirement = requirements_by_number.get(draft_rule.requirement)
        if requirement is None:
            rules_without_requirement.append(
                f"rule {draft_rule.name}: there is no requirement {draft_rule.requirement}"
            )
            continue
        if requirement.outcome == "accept":
            problems_by_rule.setdefault(draft_rule.name, []).append(
                f"requirement {draft_rule.requirement} is an accept line: answer it under "
                "acceptances (as the text says it), not as a rule"
            )
        rule_logic = draft_rule.model_dump(exclude={"requirement"})
        rules.append(Rule.model_validate({**rule_logic, "source": requirement.source.model_dump()}))
    return (
        Rulebook(parameters=draft.parameters, rules=rules),
        problems_by_rule,
        rules_without_requirement,
    )


def build_opposite_rules(
    draft: DraftRulebook, requirements: list[CheckedRequirement]
) -> tuple[list[Rule], list[str], list[str]]:
    """The decline rules code builds from the acceptances. Returns those rules, the accept lines
    the LLM chose to leave without a rule (with its reason), and the problems."""
    requirements_by_number = {requirement.number: requirement for requirement in requirements}
    rules, accepted_without_rule, problems = [], [], []
    for acceptance in draft.acceptances:
        requirement = requirements_by_number.get(acceptance.requirement)
        if requirement is None or requirement.outcome != "accept":
            what = "no requirement" if requirement is None else "not an accept requirement"
            problems.append(
                f"acceptance for requirement {acceptance.requirement}: there is {what} "
                f"{acceptance.requirement}; acceptances are only for accept requirements"
            )
            continue

        opposite_rule = acceptance.opposite_rule
        if opposite_rule is None:
            accepted_without_rule.append(
                f"{describe_requirement(requirement)} (no rule: {acceptance.no_rule_reason})"
            )
            continue

        rules.append(
            Rule(
                name=opposite_rule.name,
                description=opposite_rule.description,
                rule_type="automatic",
                conditions=build_decline_conditions(opposite_rule),
                outcome="decline",
                source=requirement.source,
            )
        )
    return rules, accepted_without_rule, problems


def validate_rule_outcomes(
    draft: DraftRulebook, requirements: list[CheckedRequirement]
) -> dict[str, list[str]]:
    """Rules whose outcome isn't the one their requirement states, by rule name."""
    requirements_by_number = {requirement.number: requirement for requirement in requirements}
    problems_by_rule = {}
    for draft_rule in draft.rules:
        requirement = requirements_by_number.get(draft_rule.requirement)
        if requirement is None or requirement.outcome == "accept":
            continue  # reported by build_normal_rules
        expected = RULE_OUTCOME[requirement.outcome]
        if draft_rule.outcome != expected:
            problems_by_rule.setdefault(draft_rule.name, []).append(
                f"its outcome is {draft_rule.outcome}, but requirement {requirement.number} "
                f"says {requirement.outcome} (so the outcome is {expected})"
            )
    return problems_by_rule


def find_unanswered_requirements(
    draft: DraftRulebook, requirements: list[CheckedRequirement]
) -> list[CheckedRequirement]:
    """Requirements that need a rule but got no answer: an accept line needs an acceptance (with
    or without a rule), any other line needs a rule."""
    with_rule = {draft_rule.requirement for draft_rule in draft.rules}
    with_acceptance = {acceptance.requirement for acceptance in draft.acceptances}
    unanswered = []
    for requirement in requirements:
        if not requirement.needs_rule:
            continue
        answers = with_acceptance if requirement.outcome == "accept" else with_rule
        if requirement.number not in answers:
            unanswered.append(requirement)
    return unanswered


def count_answered_requirements(draft: DraftRulebook) -> int:
    """How many requirements the answer has a rule or an acceptance for. A repair must never
    lower it (counting items would let a repair hide a deletion by moving another item)."""
    with_rule = {draft_rule.requirement for draft_rule in draft.rules}
    with_acceptance = {acceptance.requirement for acceptance in draft.acceptances}
    return len(with_rule | with_acceptance)


def describe_requirement(requirement: CheckedRequirement) -> str:
    """The requirement's number, page and summary, as the reviewer and the LLM read it."""
    page = f" (page {requirement.source.page})" if requirement.source.page else ""
    return f"requirement {requirement.number}{page}: {requirement.summary}"
