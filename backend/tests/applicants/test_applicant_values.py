"""The applicant's values in plain code: document types and document parameters from the types
given to each file, the parameters the LLM looks for, and merging the documents' values."""

from app.applicants.domain.values import (
    ValidatedValue,
    ValueSource,
    get_document_types,
    get_extractable_parameters,
    merge_extracted_values,
    resolve_document_parameters,
)
from app.rules.domain.models import Parameter


def parameter(name: str, value_type: str, kind: str = "medical", allowed=None) -> Parameter:
    return Parameter(
        name=name,
        kind=kind,
        value_type=value_type,
        description=f"The {name}",
        allowed_values=allowed,
    )


DOCUMENTS = parameter("documents_provided", "list", "document", ["medical_report", "ecg", "id"])
BMI = parameter("bmi", "number")
PLAN = parameter("plan", "enum", "application", ["essential", "family"])
PARAMETERS = [DOCUMENTS, BMI, PLAN]


# ---- Document types and document parameters ----


def test_the_document_types_are_the_document_parameters_allowed_values():
    assert get_document_types(PARAMETERS) == ["medical_report", "ecg", "id"]


def test_a_file_holding_two_documents_counts_as_both():
    types_by_file = {"combined.pdf": ["medical_report", "ecg"], "scan.png": ["id"]}
    assert resolve_document_parameters(types_by_file, PARAMETERS) == {
        "documents_provided": ["medical_report", "ecg", "id"]
    }


def test_no_types_given_means_no_documents_provided():
    assert resolve_document_parameters({}, PARAMETERS) == {"documents_provided": []}


def test_the_llm_looks_for_every_parameter_but_the_document_ones():
    assert get_extractable_parameters(PARAMETERS) == [BMI, PLAN]


# ---- Merging the documents' values ----


def validated(name: str, value, document: str, problems=()) -> ValidatedValue:
    return ValidatedValue(
        parameter=name,
        value=value,
        source=ValueSource(document=document, page=1, quote="q"),
        problems=list(problems),
    )


def test_the_same_value_in_two_documents_is_one_value_with_two_sources():
    [bmi] = merge_extracted_values([validated("bmi", 37, "a.pdf"), validated("bmi", 37.0, "b.pdf")])
    assert bmi.value == 37
    assert [source.document for source in bmi.sources] == ["a.pdf", "b.pdf"]
    assert bmi.problems == []


def test_different_values_are_a_conflict_and_not_used():
    [bmi] = merge_extracted_values([validated("bmi", 37, "a.pdf"), validated("bmi", 41, "b.pdf")])
    assert bmi.value is None
    assert bmi.problems == ["conflict between documents: 37 (a.pdf), 41 (b.pdf)"]


def test_a_value_with_problems_is_not_used_but_a_good_one_from_another_document_is():
    [plan] = merge_extracted_values(
        [
            validated("plan", "gold", "a.pdf", ["'plan': gold not in the allowed values"]),
            validated("plan", "family", "b.pdf"),
        ]
    )
    assert plan.value == "family"
    assert plan.problems == ["a.pdf: 'plan': gold not in the allowed values"]


def test_only_values_with_problems_means_not_used():
    [bmi] = merge_extracted_values(
        [
            validated(
                "bmi",
                37,
                "a.pdf",
                ["lines 3–3 aren't lines of the document, or are more than 20 lines"],
            )
        ]
    )
    assert bmi.value is None
    assert bmi.problems == [
        "a.pdf: lines 3–3 aren't lines of the document, or are more than 20 lines"
    ]


def test_a_yes_no_document_parameter_is_left_missing_not_filled():
    # A rulebook saved before document parameters had to be lists can still have one: it must
    # stay missing, so its rules say "missing data" instead of passing on a made-up value
    yes_no = parameter("ecg_within_6_months", "boolean", "document")
    values = resolve_document_parameters({"report.pdf": ["ecg"]}, [DOCUMENTS, yes_no])
    assert values == {"documents_provided": ["ecg"]}
