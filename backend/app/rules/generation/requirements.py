"""Reading guidelines in 2 steps, so a missed rule shows up as a problem instead of silence.

Step 1: the LLM lists every requirement in the text, with the lines that state it and the
outcome the text states. Code numbers them, copies those lines as the quote (so it's the exact
text, with its pages), and decides which need a rule.

Step 2: the LLM writes a rule for each requirement, or an acceptance for each "accept" line (code
builds its opposite rule, acceptances.py). Code gives each rule its requirement's quote, checks
each outcome, and checks that every requirement got an answer.

Nothing is saved here. The rules then go through the usual checks (extraction.py).
"""

from dataclasses import dataclass, field, replace
from typing import Literal

from app.infrastructure.document_text import DocumentText
from app.rules.domain.models import Outcome, Parameter, Rule, Rulebook, RuleLogic, Source, Strict
from app.rules.generation.acceptances import DraftAcceptance, build_decline_conditions
from app.rules.generation.extraction import (
    Proposal,
    check_suggestions,
    problems_to_fix,
)
from app.rules.generation.parameter_checks import NEW_ALLOWED_VALUES, used_parameters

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

    # The lines that state it (the same number twice for one line): code copies them as the quote
    first_line: int
    last_line: int
    summary: str  # the requirement in one full sentence, readable without the text
    outcome: StatedOutcome
    covered_by: str | None  # the current rule that already does exactly this, if any


class RequirementList(Strict):
    requirements: list[Requirement]


@dataclass(frozen=True)
class CheckedRequirement:
    """A requirement after code checked it: numbered, its lines copied, its problems listed."""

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
    answer: RequirementList,
    text: DocumentText,
    document_name: str,
    current: Rulebook | None,
    max_quote_lines: int,
) -> tuple[list[CheckedRequirement], list[str]]:
    """Number the requirements, copy each one's lines as its quote, and check each covered_by
    names a current rule. Returns the checked requirements and every problem."""
    current_rule_names = {rule.name for rule in current.rules} if current else set()
    checked_requirements = []
    for number, requirement in enumerate(answer.requirements, start=1):
        source, problems = build_source(
            text, document_name, requirement.first_line, requirement.last_line, max_quote_lines
        )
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


def build_source(
    text: DocumentText, document_name: str, first_line: int, last_line: int, max_lines: int
) -> tuple[Source, list[str]]:
    """The source made of those lines: their exact text and page(s). Lines that don't exist, or
    too many of them, are a problem (the source then only says which lines were given)."""
    evidence = text.get_evidence(first_line, last_line, max_lines)
    if evidence is None:
        lines = f"lines {first_line}–{last_line}"
        problem = (
            f"{lines} aren't lines of the text, or are more than {max_lines} lines: give the "
            "first and last line that state it"
        )
        return Source(document=document_name, quote=lines), [problem]
    last_page = evidence.last_page if evidence.last_page != evidence.first_page else None
    source = Source(
        document=document_name,
        page=evidence.first_page,
        last_page=last_page,
        quote=evidence.quote,
    )
    return source, []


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

    # 2. The usual checks (the rulebook's shape, duplicates of current rules); each rule
    # is created with all its problems, so the reviewer sees them too
    proposal = check_suggestions(
        all_rules, current, document_name, based_on_version, problems_by_rule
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


def answered_requirement_numbers(draft: DraftRulebook) -> set[int]:
    """The requirements the answer has a rule or an acceptance for. A repair must never lose one
    (comparing the numbers, not a count, so a repair can't hide a loss by adding another)."""
    answered = {draft_rule.requirement for draft_rule in draft.rules}
    answered |= {acceptance.requirement for acceptance in draft.acceptances}
    return answered


# ---- Selective repair: which requirements to send back ----


def find_requirements_to_repair(
    draft: DraftRulebook, proposal: Proposal, requirements: list[CheckedRequirement]
) -> list[CheckedRequirement]:
    """The requirements to send back to the model: unanswered ones, ones with a rule that has a
    problem, and ones with a rule using a parameter that has a problem. The others are frozen:
    their answers are kept as they are."""
    to_repair = {
        requirement.number for requirement in find_unanswered_requirements(draft, requirements)
    }
    broken_parameters = find_broken_parameters(proposal)
    requirement_of_rule = map_rules_to_requirements(draft)
    for suggested in proposal.rules:
        number = requirement_of_rule.get(suggested.rule.name)
        if number is None:
            continue
        uses_broken_parameter = bool(used_parameters([suggested.rule]) & broken_parameters)
        if suggested.problems or uses_broken_parameter:
            to_repair.add(number)
    return [requirement for requirement in requirements if requirement.number in to_repair]


def find_replaceable_parameters(
    draft: DraftRulebook, proposal: Proposal, target_numbers: set[int]
) -> set[str]:
    """Parameters a repair may redefine: they have a problem and no frozen rule uses them. A
    parameter a frozen rule uses is protected, so a repair can't break a valid rule."""
    requirement_of_rule = map_rules_to_requirements(draft)
    frozen_rules = [
        suggested.rule
        for suggested in proposal.rules
        if requirement_of_rule.get(suggested.rule.name) not in target_numbers
    ]
    return find_broken_parameters(proposal) - used_parameters(frozen_rules)


def find_broken_parameters(proposal: Proposal) -> set[str]:
    """New parameters with a problem to fix (a growing list of allowed values is only a note)."""
    return {
        suggested.parameter.name
        for suggested in proposal.parameters
        if any(not problem.startswith(NEW_ALLOWED_VALUES) for problem in suggested.problems)
    }


def map_rules_to_requirements(draft: DraftRulebook) -> dict[str, int]:
    """Rule name → the requirement it encodes (an opposite rule: its accept line)."""
    requirement_of_rule = {draft_rule.name: draft_rule.requirement for draft_rule in draft.rules}
    for acceptance in draft.acceptances:
        if acceptance.opposite_rule is not None:
            requirement_of_rule[acceptance.opposite_rule.name] = acceptance.requirement
    return requirement_of_rule


def describe_requirement(requirement: CheckedRequirement) -> str:
    """The requirement's number, page and summary, as the reviewer and the LLM read it."""
    page = f" (page {requirement.source.page})" if requirement.source.page else ""
    return f"requirement {requirement.number}{page}: {requirement.summary}"
