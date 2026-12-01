"""Finding the applicant's values in one document: the prompt the LLM gets, and the validation
of its answer by code (the LLM is replaced by a fixed answer)."""

from app.applicants.generation.extraction import ExtractionResult, validate_extracted_values
from app.applicants.generation.prompts import build_extraction_prompt
from app.infrastructure.document_reader import DocumentText, PageSpan
from tests.applicants.test_applicant_values import BMI, PLAN

PAGE_1 = "Medical report. Body mass index: 37.2.\n"
PAGE_2 = "Plan applied for: family."
TEXT = DocumentText(
    PAGE_1 + PAGE_2,
    [PageSpan(1, 0, len(PAGE_1)), PageSpan(2, len(PAGE_1), len(PAGE_1) + len(PAGE_2))],
)


def result(*values: tuple) -> ExtractionResult:
    return ExtractionResult.model_validate(
        {"values": [{"parameter": p, "value": v, "quote": q} for p, v, q in values]}
    )


def test_the_prompt_lists_the_facts_and_the_text_with_page_markers():
    prompt = build_extraction_prompt(TEXT, [BMI, PLAN])
    assert "- bmi (number): The bmi" in prompt
    assert "- plan (enum, allowed: essential | family): The plan" in prompt
    assert "[page 2]\nPlan applied for: family." in prompt


def test_each_value_is_validated_and_gets_its_page_from_the_quote():
    validated = validate_extracted_values(
        result(
            ("bmi", 37.2, "Body mass index: 37.2"),
            ("plan", "family", "Plan applied for: family"),
            ("plan", "gold", "Plan applied for: family"),  # not an allowed value
            ("bmi", 40, "Body mass index: 40"),  # quote not in the text
            ("height", 170, "Medical report"),  # no such parameter
        ),
        TEXT,
        "file.pdf",
        [BMI, PLAN],
    )
    assert [(v.parameter, v.source.page, v.problems) for v in validated] == [
        ("bmi", 1, []),
        ("plan", 2, []),
        ("plan", 2, ["'plan': gold not in the allowed values"]),
        ("bmi", None, ["quote not found in the document"]),
        ("height", 1, ["unknown parameter 'height'"]),
    ]
