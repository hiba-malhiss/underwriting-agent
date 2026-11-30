"""Check rules and parameters suggested by the LLM.

Steps:
1. Parameters are checked against the current rulebook, the registry (parameter_checks.py);
   rules are deduplicated by what they do, not their name.
2. Verify each rule's quote against the document (parameters have no quote).
3. Validate the combined rulebook; flag new parameters that no rule uses.
4. Return suggestions and problems for human review (and, through problems_to_fix, for the
   model to fix).

Nothing is saved here.
"""

from dataclasses import dataclass, field
from typing import Literal

from app.infrastructure.document_reader import DocumentText
from app.rules.domain.models import (
    Condition,
    ConditionGroup,
    Parameter,
    Rule,
    Rulebook,
    Source,
)
from app.rules.domain.validation import find_problems
from app.rules.generation.parameter_checks import (
    NEW_ALLOWED_VALUES,
    check_parameters,
    merge_parameters,
    used_parameters,
)


@dataclass(frozen=True)
class SuggestedParameter:
    parameter: Parameter
    problems: list[str] = field(default_factory=list)


VerdictKind = Literal["correct", "incorrect", "uncertain"]


@dataclass(frozen=True)
class JudgeVerdict:
    """The judge's view of one rule (judge.py): its reasoning, then the verdict."""

    verdict: VerdictKind
    reasoning: str


@dataclass(frozen=True)
class SuggestedRule:
    rule: Rule
    problems: list[str] = field(default_factory=list)  # found by code
    judge_verdict: JudgeVerdict | None = None  # None: not judged


@dataclass(frozen=True)
class Proposal:
    based_on_version: int | None
    document: str
    parameters: list[SuggestedParameter]
    rules: list[SuggestedRule]
    already_exist: list[str]  # left out: the current rulebook already has them
    repair_rounds: int = 0  # how many times the model was asked to fix its answer
    not_handled: list[str] = field(default_factory=list)  # requirements no rule was written for
    # accept lines with no opposite rule, with the LLM's reason
    requirement_without_rules: list[str] = field(default_factory=list)
    # the judge's doubts about those lines (incorrect or uncertain)
    judge_notes: list[str] = field(default_factory=list)


def check_suggestions(
    suggested: Rulebook,
    current: Rulebook | None,
    text: DocumentText,
    document_name: str,
    based_on_version: int | None,
    problems_by_rule: dict[str, list[str]] | None = None,
) -> Proposal:
    """The suggestions checked against the current rulebook and the text. `problems_by_rule`:
    problems the caller already found, by rule name, shown on those rules too."""
    current = current or Rulebook(parameters=[], rules=[])
    problems_by_rule = problems_by_rule or {}

    # 1. Find new parameters (against the current rulebook) and new rules.
    params = check_parameters(suggested.parameters, current.parameters)

    rules, existing_rules, rule_errors = check_rules(
        suggested.rules,
        current.rules,
    )

    # 2. Verify rule quotes and get correct page numbers.
    located_rules = [locate_source(r, text, document_name) for r in rules]

    # 3. Validate old + new rules together.
    combined = Rulebook(
        parameters=merge_parameters(current.parameters, params.parameters),
        rules=current.rules + [r for r, _ in located_rules],
    )

    validation_errors = collect_validation_errors(
        combined,
        {**params.errors, **rule_errors},
    )
    unused_errors = flag_unused_parameters(params.parameters, combined)

    # 4. Prepare suggestions for human review.
    return Proposal(
        based_on_version=based_on_version,
        document=document_name,
        parameters=[
            SuggestedParameter(
                p,
                merge_errors(
                    params.errors.get(f"parameter {p.name}", []),
                    validation_errors.get(f"parameter {p.name}", []),
                    unused_errors.get(f"parameter {p.name}", []),
                ),
            )
            for p in params.parameters
        ],
        rules=[
            SuggestedRule(
                r,
                merge_errors(
                    quote_errors,
                    rule_errors.get(f"rule {r.name}", []),
                    validation_errors.get(f"rule {r.name}", []),
                    problems_by_rule.get(r.name, []),
                ),
            )
            for r, quote_errors in located_rules
        ],
        already_exist=params.already_exist + existing_rules,
    )


def check_rules(
    suggested: list[Rule],
    current: list[Rule],
):
    """Compare rules by behavior, not their names."""

    seen = {rule_key(rule): f"current rule {rule.name}" for rule in current}

    existing_names = {r.name for r in current}

    new_rules = []
    already_exist = []
    errors = {}

    for rule in suggested:
        key = rule_key(rule)

        # Same conditions and outcome -> duplicate.
        if key in seen:
            already_exist.append(f"rule {rule.name} (same as {seen[key]})")
            continue

        seen[key] = f"suggested rule {rule.name}"

        # Same name but different rule -> flag.
        if rule.name in existing_names:
            errors.setdefault(f"rule {rule.name}", []).append(
                f"the name '{rule.name}' is already used by a different rule; rename it"
            )

        new_rules.append(rule)

    return new_rules, already_exist, errors


def rule_key(rule: Rule) -> tuple:
    """Build a key representing what the rule does: its type, outcome and conditions."""

    if not rule.conditions:  # invalid (validation reports it): fall back to the quote
        return (rule.rule_type, rule.outcome, normalize_quote(rule.source.quote))

    return (
        rule.rule_type,
        rule.outcome,
        condition_key(rule.conditions),
    )


def condition_key(node: Condition | ConditionGroup) -> tuple:
    """Normalize conditions so their order doesn't matter."""

    if isinstance(node, Condition):
        return (
            "condition",
            node.parameter,
            node.operator,
            value_key(node.value),
        )

    keys = sorted(
        (condition_key(item) for item in node.items),
        key=repr,
    )

    if len(keys) == 1:
        return keys[0]

    return (
        node.match,
        tuple(keys),
    )


def value_key(value):
    if isinstance(value, bool):
        return value

    if isinstance(value, (int, float)):
        return float(value)

    if isinstance(value, list):
        return tuple(sorted(value))

    return value


def normalize_quote(quote: str) -> str:
    return " ".join(quote.split()).lower().strip(" .")


def locate_source(
    item: Rule,
    text: DocumentText,
    document_name: str,
):
    """Verify a rule's quote and find its actual document page."""
    source, errors = locate_quote(item.source.quote, text, document_name)
    return item.model_copy(update={"source": source}), errors


def locate_quote(quote: str, text: DocumentText, document_name: str) -> tuple[Source, list[str]]:
    """The quote's source with its real page(s), or a problem if it isn't in the text."""
    pages = text.locate(quote)
    if pages is None:
        return Source(document=document_name, quote=quote), [
            "quote not found in the document (made up or paraphrased?)"
        ]
    first, last = pages
    return Source(
        document=document_name,
        page=first,
        last_page=last if last != first else None,
        quote=quote,
    ), []


def flag_unused_parameters(
    new_parameters: list[Parameter],
    rulebook: Rulebook,
) -> dict[str, list[str]]:
    """A new parameter that no rule uses is probably made up or left over."""
    used = used_parameters(rulebook.rules)
    return {
        f"parameter {p.name}": ["not used by any rule"]
        for p in new_parameters
        if p.name not in used
    }


def collect_validation_errors(
    rulebook: Rulebook,
    existing_errors: dict[str, list[str]],
):
    """Group validation errors by parameter/rule."""

    errors = {}

    for problem in find_problems(rulebook):
        # Avoid repeating a name conflict already explained.
        if problem.message == "is defined twice" and existing_errors.get(problem.where):
            continue

        errors.setdefault(problem.where, []).append(problem.message)

    return errors


def merge_errors(*groups: list[str]) -> list[str]:
    """Combine problems without duplicate messages."""

    all_errors = [error for group in groups for error in group]

    return list(dict.fromkeys(all_errors))


def problems_to_fix(proposal: Proposal) -> list[str]:
    """Every problem in a proposal, for the model to fix: all but the notes meant only for the
    reviewer (a list of allowed values that grows is fine, not a mistake)."""
    problems = [
        f"parameter {suggested.parameter.name}: {problem}"
        for suggested in proposal.parameters
        for problem in suggested.problems
        if not problem.startswith(NEW_ALLOWED_VALUES)
    ]
    problems += [
        f"rule {suggested.rule.name}: {problem}"
        for suggested in proposal.rules
        for problem in suggested.problems
    ]
    return problems
