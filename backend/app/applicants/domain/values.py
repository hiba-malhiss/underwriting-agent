"""The applicant's values, in plain code (no LLM, no database): which documents were provided,
which parameters the LLM looks for, and the merge of the values found in every document.

- Document parameters (kind "document", always a list of document types): filled from the
  types the user gives each file. A file can have several types (one PDF holding two
  documents). No LLM, no guessing.
- The other parameters are found by the LLM in each document (generation/extraction.py),
  validated, then merged here: the same value in two documents → two sources; different values
  → a conflict. A value with problems, or in conflict, is NOT used: the rules treat it as
  missing ("missing data", never a guess), and the page shows it flagged.
"""

from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any

from app.rules.domain.evaluator import RuleResult
from app.rules.domain.models import Parameter, Rulebook, iterate_conditions


@dataclass(frozen=True)
class SourceCheckbox:
    """A box in the value's lines: ticked or not, and the option it stands for (None when it
    isn't clearly linked to one)."""

    is_ticked: bool
    option: str | None


@dataclass(frozen=True)
class ValueSource:
    document: str  # the file's stored name
    page: int | None  # None when the lines don't exist
    quote: str  # the lines' exact text (Document Intelligence's words)
    # The boxes of the form rows among those lines, each linked to its option by its place on
    # the page: kept apart from the quote
    checkboxes: list[SourceCheckbox] = field(default_factory=list)


@dataclass(frozen=True)
class ValidatedValue:
    """A value found in one document, after code validated it."""

    parameter: str
    value: Any
    source: ValueSource
    problems: list[str] = field(default_factory=list)  # empty: the value can be used


@dataclass(frozen=True)
class ApplicantValue:
    """One parameter's value for the applicant, from all documents."""

    parameter: str
    value: Any  # None when it can't be used (problems or a conflict): the rules see it missing
    sources: list[ValueSource]
    problems: list[str] = field(default_factory=list)


def get_document_types(parameters: list[Parameter]) -> list[str]:
    """The document types a file can have: the allowed values of the document parameters."""
    return list(
        dict.fromkeys(
            document_type
            for parameter in parameters
            if parameter.kind == "document"
            for document_type in parameter.allowed_values or []
        )
    )


def resolve_document_parameters(
    types_by_file: dict[str, list[str]], parameters: list[Parameter]
) -> dict[str, list[str]]:
    """Each document parameter's value: the document types given to any file that it allows.
    Only list parameters are filled (the one valid shape); any other document parameter, e.g. a
    yes/no one in a rulebook saved before that check, is left missing, so its rules say
    "missing data" instead of passing on a made-up value."""
    provided = {document_type for types in types_by_file.values() for document_type in types}
    return {
        parameter.name: [value for value in parameter.allowed_values or [] if value in provided]
        for parameter in parameters
        if parameter.kind == "document" and parameter.value_type == "list"
    }


def get_extractable_parameters(parameters: list[Parameter]) -> list[Parameter]:
    """The parameters the LLM looks for in the documents: all but the document parameters."""
    return [parameter for parameter in parameters if parameter.kind != "document"]


def find_missing_documents(
    rulebook: Rulebook, results: list[RuleResult], document_values: dict[str, list[str]]
) -> list[str]:
    """The document types the applicant still has to give: those a not-passed "require
    document" rule tests for ("documents_provided not_contains <type>") and nobody gave."""
    rules_by_name = {rule.name: rule for rule in rulebook.rules}
    missing = []
    for result in results:
        rule = rules_by_name.get(result.rule_name)
        if result.status != "not_passed" or rule is None or rule.outcome != "require_document":
            continue
        for condition in iterate_conditions(rule.conditions) if rule.conditions else []:
            provided = document_values.get(condition.parameter)
            asked_for = condition.operator == "not_contains" and provided is not None
            if asked_for and condition.value not in provided:
                missing.append(condition.value)
    return list(dict.fromkeys(missing))


def merge_extracted_values(values: list[ValidatedValue]) -> list[ApplicantValue]:
    """One value per parameter: the same value in several documents → one value, several
    sources; different values → a conflict (not used); only values with problems → not used."""
    values_by_parameter: dict[str, list[ValidatedValue]] = defaultdict(list)
    for value in values:
        values_by_parameter[value.parameter].append(value)

    merged = []
    for parameter, found in values_by_parameter.items():
        usable = [value for value in found if not value.problems]
        problems = [
            f"{value.source.document}: {problem}" for value in found for problem in value.problems
        ]
        distinct = {_normalize_for_comparison(value.value) for value in usable}
        if len(distinct) == 1:
            sources = [value.source for value in usable]
            merged.append(
                ApplicantValue(
                    parameter=parameter, value=usable[0].value, sources=sources, problems=problems
                )
            )
            continue
        if len(distinct) > 1:
            shown = ", ".join(f"{value.value!r} ({value.source.document})" for value in usable)
            problems.insert(0, f"conflict between documents: {shown}")
        sources = [value.source for value in found]
        merged.append(
            ApplicantValue(parameter=parameter, value=None, sources=sources, problems=problems)
        )
    return merged


def _normalize_for_comparison(value: Any) -> Any:
    """A form in which equal values compare equal (35 and 35.0; lists in any order)."""
    if isinstance(value, list):
        return tuple(sorted(value))
    if isinstance(value, int | float) and not isinstance(value, bool):
        return float(value)
    return value
