"""The opposite of a rule's conditions, built by code: each operator, De Morgan, and that the
evaluator gives the opposite answer (a missing value stays missing)."""

import pytest

from app.rules.domain.evaluator import evaluate
from app.rules.domain.models import ConditionGroup, Rule, Rulebook
from app.rules.domain.opposite_conditions import opposite_of


def group(match: str, *items) -> ConditionGroup:
    return ConditionGroup.model_validate({"match": match, "items": list(items)})


def cond(parameter: str, operator: str, value=None) -> dict:
    return {"parameter": parameter, "operator": operator, "value": value}


@pytest.mark.parametrize(
    ("operator", "value", "opposite_operator"),
    [
        ("greater_than", 65, "less_or_equal"),
        ("greater_or_equal", 18, "less_than"),
        ("less_than", 18, "greater_or_equal"),
        ("less_or_equal", 64, "greater_than"),
        ("equals", True, "not_equals"),
        ("not_equals", "uae", "equals"),
        ("in", ["a", "b"], "not_in"),
        ("not_in", ["a"], "in"),
        ("contains", "asthma", "not_contains"),
        ("not_contains", "ecg", "contains"),
        ("is_missing", None, "is_present"),
        ("is_present", None, "is_missing"),
    ],
)
def test_each_operator_gets_its_opposite(operator, value, opposite_operator):
    opposite = opposite_of(group("all", cond("x", operator, value)))
    expected = {"match": "any", "items": [cond("x", opposite_operator, value)]}
    assert opposite.model_dump() == expected


def test_between_becomes_below_or_above():
    opposite = opposite_of(group("all", cond("age", "between", [18, 64])))
    assert opposite.model_dump() == {
        "match": "any",
        "items": [cond("age", "less_than", 18), cond("age", "greater_than", 64)],
    }


def test_contains_any_becomes_excludes_each():
    opposite = opposite_of(group("all", cond("c", "contains_any", ["a", "b"])))
    assert opposite.model_dump() == {
        "match": "any",
        "items": [
            {
                "match": "all",
                "items": [cond("c", "not_contains", "a"), cond("c", "not_contains", "b")],
            }
        ],
    }


def test_and_becomes_or_in_nested_groups():
    # NOT (A AND (B OR C)) = NOT A OR (NOT B AND NOT C)
    original = group(
        "all",
        cond("age", "greater_than", 60),
        {
            "match": "any",
            "items": [cond("bmi", "greater_than", 35), cond("smoker", "equals", True)],
        },
    )
    assert opposite_of(original).model_dump() == {
        "match": "any",
        "items": [
            cond("age", "less_or_equal", 60),
            {
                "match": "all",
                "items": [cond("bmi", "less_or_equal", 35), cond("smoker", "not_equals", True)],
            },
        ],
    }


def status(conditions: ConditionGroup, values: dict) -> str:
    rule = Rule(
        name="r",
        description="",
        rule_type="automatic",
        conditions=conditions,
        outcome="decline",
        source={"document": "d", "quote": "q"},
    )
    return evaluate(Rulebook(parameters=[], rules=[rule]), values)[0].status


ACCEPTED = group(
    "all",
    cond("age", "between", [18, 64]),
    {"match": "any", "items": [cond("resident", "equals", True), cond("c", "contains_any", ["x"])]},
)
OPPOSITE = {"passed": "not_passed", "not_passed": "passed", "missing_data": "missing_data"}


@pytest.mark.parametrize(
    "values",
    [
        {"age": 30, "resident": True, "c": []},
        {"age": 17, "resident": True, "c": []},
        {"age": 64, "resident": False, "c": ["x"]},
        {"age": 65, "resident": False, "c": []},
        {"age": 30, "c": []},  # resident missing: still unknown, never passed
        {"resident": True},  # age missing
    ],
)
def test_the_evaluator_gives_the_opposite_answer(values):
    assert status(opposite_of(ACCEPTED), values) == OPPOSITE[status(ACCEPTED, values)]
