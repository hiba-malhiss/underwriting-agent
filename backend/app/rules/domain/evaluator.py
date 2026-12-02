"""Runs an approved rulebook on one applicant's values. Plain code: no LLM, same input → same
result, and every result explains why.

Each rule is a check the applicant passes or not. Every result explains why in plain words,
giving only the conditions that decided it. Its status is one of:
- passed:         the rule's conditions are false, so nothing happens
- not_passed:     an automatic rule's conditions are true, so its outcome happens (e.g. decline)
- missing_data:   a value it needs wasn't found; never treated as passed
- needs_judgment: a judgment rule's conditions are true, so an underwriter decides

The conditions are checked first for EVERY rule, so a judgment rule only reaches an underwriter
for the applicants it's about (e.g. those with heart disease), not for everyone.

Missing values use three-valued logic (true / false / unknown):
- match "all" (AND): any false → false; else any unknown → unknown; else true
- match "any" (OR):  any true → true; else any unknown → unknown; else false
So a missing value only matters when it could change the answer.

Run only rulebooks that passed validation.find_problems: this module trusts the shapes.
"""

from dataclasses import dataclass, field
from typing import Any, Literal

from app.rules.domain.models import Condition, ConditionGroup, Outcome, Rule, Rulebook

Status = Literal["passed", "not_passed", "missing_data", "needs_judgment"]
UNKNOWN = None  # the third truth value, next to True and False

# Each operator as a plain sentence, for when the condition holds and when it doesn't.
# {name}: the parameter in words; {actual}: the applicant's value; {expected}: the rule's value
SENTENCES: dict[str, tuple[str, str]] = {
    "greater_than": (
        "{name} {actual} is more than {expected}",
        "{name} {actual} is not more than {expected}",
    ),
    "greater_or_equal": (
        "{name} {actual} is at least {expected}",
        "{name} {actual} is less than {expected}",
    ),
    "less_than": (
        "{name} {actual} is less than {expected}",
        "{name} {actual} is not less than {expected}",
    ),
    "less_or_equal": (
        "{name} {actual} is at most {expected}",
        "{name} {actual} is more than {expected}",
    ),
    "between": (
        "{name} {actual} is between {expected}",
        "{name} {actual} is not between {expected}",
    ),
    "equals": ("{name} is {expected}", "{name} is {actual}, not {expected}"),
    "not_equals": ("{name} is {actual}, not {expected}", "{name} is {expected}"),
    "in": ("{name} is {actual}, one of {expected}", "{name} is {actual}, none of {expected}"),
    "not_in": ("{name} is {actual}, none of {expected}", "{name} is {actual}, one of {expected}"),
    "contains": ("{name} includes {expected}", "{name} doesn't include {expected}"),
    "not_contains": ("{name} doesn't include {expected}", "{name} includes {expected}"),
    "contains_any": ("{name} includes one of {expected}", "{name} includes none of {expected}"),
}


@dataclass(frozen=True)
class RuleResult:
    rule_name: str
    status: Status
    outcome: Outcome
    explanation: str  # in plain words, e.g. "age is 70 (more than 65)"
    missing_parameters: list[str] = field(default_factory=list)  # needed but not given


def evaluate(rulebook: Rulebook, values: dict[str, Any]) -> list[RuleResult]:
    """`values`: parameter name → the applicant's value. A missing name (or None) is unknown."""
    return [_evaluate_rule(rule, values) for rule in rulebook.rules]


def _evaluate_rule(rule: Rule, values: dict[str, Any]) -> RuleResult:
    missing: list[str] = []
    truth, reasons = _group(rule.conditions, values, missing)
    explanation = "; ".join(reasons)
    if truth is True and rule.rule_type == "judgment":
        return RuleResult(
            rule.name, "needs_judgment", rule.outcome, f"Underwriter review: {explanation}"
        )
    if truth is True:
        return RuleResult(rule.name, "not_passed", rule.outcome, explanation)
    if truth is False:
        return RuleResult(rule.name, "passed", rule.outcome, explanation)
    missing = sorted(set(missing))
    shown = ", ".join(_name(parameter) for parameter in missing)
    return RuleResult(rule.name, "missing_data", rule.outcome, f"Missing: {shown}", missing)


def _group(group: ConditionGroup, values: dict[str, Any], missing: list[str]):
    """The group's truth, and the reasons that decided it: the conditions that were met when ANY
    of them is enough, the ones not met when ALL of them are needed, otherwise all of them."""
    checked = [
        _group(item, values, missing)
        if isinstance(item, ConditionGroup)
        else _condition(item, values, missing)
        for item in group.items
    ]
    truths = [truth for truth, _ in checked]
    if group.match == "all":
        if False in truths:
            return False, _reasons(checked, only=False)
        return (UNKNOWN, []) if UNKNOWN in truths else (True, _reasons(checked))
    if True in truths:
        return True, _reasons(checked, only=True)
    return (UNKNOWN, []) if UNKNOWN in truths else (False, _reasons(checked))


def _reasons(checked: list[tuple[Any, list[str]]], only: bool | None = None) -> list[str]:
    """The reasons of the checked items, or only of those whose truth is `only`."""
    return [
        reason for truth, reasons in checked if only is None or truth is only for reason in reasons
    ]


def _condition(condition: Condition, values: dict[str, Any], missing: list[str]):
    """The condition's truth, and its reason as a plain sentence."""
    value = values.get(condition.parameter)
    name = _name(condition.parameter)
    if condition.operator in ("is_missing", "is_present"):
        # Here a missing value IS the answer, never "missing data"
        result = (value is None) == (condition.operator == "is_missing")
        return result, [f"{name} is {'not given' if value is None else 'given'}"]
    if value is None:
        missing.append(condition.parameter)
        return UNKNOWN, []
    try:
        result = _compare(value, condition.operator, condition.value)
    except TypeError:
        # A value of the wrong type (e.g. text where a number is expected) can't be judged
        missing.append(condition.parameter)
        return UNKNOWN, []
    holds, fails = SENTENCES[condition.operator]
    sentence = holds if result else fails
    return result, [sentence.format(name=name, actual=_words(value), expected=_expected(condition))]


def _compare(actual: Any, operator: str, expected: Any) -> bool:
    match operator:
        case "greater_than":
            return actual > expected
        case "greater_or_equal":
            return actual >= expected
        case "less_than":
            return actual < expected
        case "less_or_equal":
            return actual <= expected
        case "equals":
            return actual == expected
        case "not_equals":
            return actual != expected
        case "in":
            return actual in expected
        case "not_in":
            return actual not in expected
        case "contains":
            return expected in _as_list(actual)
        case "not_contains":
            return expected not in _as_list(actual)
        case "contains_any":
            return any(item in _as_list(actual) for item in expected)
        case "between":
            low, high = expected
            return low <= actual <= high
    raise ValueError(f"Unknown operator {operator}")


def _as_list(value: Any) -> list:
    if not isinstance(value, list):
        raise TypeError("expected a list")
    return value


def _name(parameter: str) -> str:
    """A parameter's name in words: "documents_provided" → "documents provided"."""
    return parameter.replace("_", " ")


def _words(value: Any) -> str:
    """A value in words: yes / no, codes without underscores, lists joined."""
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, list):
        return ", ".join(_words(item) for item in value) or "none"
    if isinstance(value, str):
        return value.replace("_", " ")
    return str(value)


def _expected(condition: Condition) -> str:
    """The rule's value in words: "50 and 59" for between, a list joined, else the value."""
    if condition.operator == "between":
        low, high = condition.value
        return f"{_words(low)} and {_words(high)}"
    return _words(condition.value)
