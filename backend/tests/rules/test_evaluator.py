"""Running rules: each status, nested groups, and that missing values never pass silently."""

import pytest

from app.rules.domain.evaluator import evaluate
from app.rules.domain.models import Rulebook
from tests.rules.sample import sample_rulebook


def results(values: dict) -> dict:
    return {r.rule_name: r for r in evaluate(sample_rulebook(), values)}


def test_a_healthy_applicant_passes_every_rule():
    r = results({"age": 40, "bmi": 24.5, "smoker": False, "conditions": []})
    assert {code: x.status for code, x in r.items()} == {
        "max_age": "passed",
        "smoker_review": "passed",
        "diabetes_review": "passed",
        "heart_review": "passed",  # a judgment rule only applies to the applicants it's about
    }
    assert r["max_age"].explanation == "age 40 is not more than 65"


# A judgment rule: its conditions say who it's about, an underwriter decides for them
def test_a_judgment_rule_goes_to_an_underwriter_only_when_its_conditions_are_true():
    heart = {"age": 40, "bmi": 24, "smoker": False, "conditions": ["heart_disease"]}
    r = results(heart)["heart_review"]
    assert (r.status, r.outcome) == ("needs_judgment", "refer")
    assert r.explanation == "Underwriter review: conditions includes heart disease"

    assert results({**heart, "conditions": []})["heart_review"].status == "passed"
    assert results({**heart, "conditions": None})["heart_review"].status == "missing_data"


def test_a_rule_not_passed_gives_its_outcome_and_explanation():
    r = results({"age": 70, "bmi": 24, "smoker": True, "conditions": []})
    assert (r["max_age"].status, r["max_age"].outcome) == ("not_passed", "decline")
    assert r["max_age"].explanation == "age 70 is more than 65"
    assert (r["smoker_review"].status, r["smoker_review"].outcome) == (
        "not_passed",
        "refer",
    )


# A missing value is missing_data, never a pass
def test_missing_value_is_missing_data_not_passed():
    r = results({"bmi": 24, "smoker": False, "conditions": []})  # no age
    assert r["max_age"].status == "missing_data"
    assert r["max_age"].missing_parameters == ["age"]
    assert r["max_age"].explanation == "Missing: age"


# Three-valued logic: a missing value only matters when it could change the answer
@pytest.mark.parametrize(
    ("values", "status"),
    [
        # diabetes AND (bmi > 30 OR smoker)
        ({"conditions": ["diabetes_type_2"], "bmi": 33, "smoker": False}, "not_passed"),
        ({"conditions": ["diabetes_type_2"], "smoker": True}, "not_passed"),  # OR already true
        ({"conditions": ["asthma"]}, "passed"),  # AND already false: bmi doesn't matter
        ({"conditions": ["diabetes_type_2"], "smoker": False}, "missing_data"),  # needs bmi
        ({"bmi": 40, "smoker": True}, "missing_data"),  # needs conditions
    ],
)
def test_nested_groups_with_missing_values(values, status):
    assert results(values)["diabetes_review"].status == status


def test_a_value_of_the_wrong_type_is_missing_data():
    r = results({"age": "seventy"})
    assert r["max_age"].status == "missing_data"
    assert r["max_age"].missing_parameters == ["age"]


# ---- Explanations: only the conditions that decided the result, in plain words ----


def documents_rule():
    """IF the documents don't include any one of: emirates id front, emirates id back, passport
    copy THEN ask for a document."""
    return Rulebook.model_validate(
        {
            "parameters": [],
            "rules": [
                {
                    "name": "documents",
                    "description": "Every applicant gives these documents",
                    "rule_type": "automatic",
                    "conditions": {
                        "match": "any",
                        "items": [
                            {
                                "parameter": "documents_provided",
                                "operator": "not_contains",
                                "value": document,
                            }
                            for document in (
                                "emirates_id_front",
                                "emirates_id_back",
                                "passport_copy",
                            )
                        ],
                    },
                    "outcome": "require_document",
                    "source": {"document": "g.pdf", "quote": "q"},
                }
            ],
        }
    )


def test_an_any_rule_that_applies_gives_only_the_conditions_that_were_met():
    [result] = evaluate(documents_rule(), {"documents_provided": ["emirates_id_front"]})
    assert result.status == "not_passed"
    assert result.explanation == (
        "documents provided doesn't include emirates id back; "
        "documents provided doesn't include passport copy"
    )


def test_an_any_rule_that_passes_gives_all_its_conditions():
    provided = ["emirates_id_front", "emirates_id_back", "passport_copy"]
    [result] = evaluate(documents_rule(), {"documents_provided": provided})
    assert result.status == "passed"
    assert result.explanation == (
        "documents provided includes emirates id front; "
        "documents provided includes emirates id back; "
        "documents provided includes passport copy"
    )


def test_an_all_rule_that_passes_gives_only_the_condition_not_met():
    # diabetes AND (bmi > 30 OR smoker): no diabetes is the only reason it passes
    r = results({"age": 40, "bmi": 33, "smoker": True, "conditions": []})
    assert r["diabetes_review"].status == "passed"
    assert r["diabetes_review"].explanation == "conditions doesn't include diabetes type 2"


def test_missing_parameters_are_named_in_words():
    r = results({"age": 40, "smoker": False, "conditions": ["diabetes_type_2"]})  # no bmi
    assert r["diabetes_review"].explanation == "Missing: bmi"
