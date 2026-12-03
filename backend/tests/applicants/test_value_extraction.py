"""Finding the applicant's values in one document: the prompt the LLM gets, and the validation
of its answer by code (the LLM is replaced by a fixed answer)."""

from app.applicants.domain.values import SourceCheckbox
from app.applicants.generation.extraction import ExtractionResult, validate_extracted_values
from app.applicants.generation.prompts import build_extraction_prompt
from app.infrastructure.document_text import Checkbox, CheckboxRow, DocumentText
from tests.applicants.test_applicant_values import BMI, PLAN
from tests.infrastructure.sample_text import numbered_text

PAGE_1 = "Medical report. Body mass index: 37.2.\n"
PAGE_2 = "Plan applied for: family."
TEXT = numbered_text(PAGE_1, PAGE_2)


def result(*values: tuple) -> ExtractionResult:
    return ExtractionResult.model_validate(
        {
            "values": [
                {"parameter": p, "value": v, "first_line": first, "last_line": last}
                for p, v, first, last in values
            ]
        }
    )


def test_the_prompt_lists_the_facts_and_the_numbered_text():
    prompt = build_extraction_prompt(TEXT, [BMI, PLAN])
    assert "- bmi (number): The bmi" in prompt
    assert "- plan (enum, allowed: essential | family): The plan" in prompt
    assert "[page 2]\n[2] Plan applied for: family." in prompt


def test_each_value_is_validated_and_its_lines_are_copied_as_the_quote_with_their_page():
    validated = validate_extracted_values(
        result(
            ("bmi", 37.2, 1, 1),
            ("plan", "family", 2, 2),
            ("plan", "gold", 2, 2),  # not an allowed value
            ("bmi", 40, 3, 3),  # there is no line 3
            ("bmi", 37.2, 1, 2),  # more lines than allowed
            ("height", 170, 1, 1),  # no such parameter
        ),
        TEXT,
        "file.pdf",
        [BMI, PLAN],
        max_quote_lines=1,
    )
    assert validated[0].source.quote == "Medical report. Body mass index: 37.2."
    assert [(v.parameter, v.source.page, v.problems) for v in validated] == [
        ("bmi", 1, []),
        ("plan", 2, []),
        ("plan", 2, ["'plan': gold not in the allowed values"]),
        ("bmi", None, ["lines 3–3 aren't lines of the document, or are more than 1 lines"]),
        ("bmi", None, ["lines 1–2 aren't lines of the document, or are more than 1 lines"]),
        ("height", 1, ["unknown parameter 'height'"]),
    ]


def test_a_value_from_a_row_with_an_unclear_box_is_flagged_with_the_boxes_apart_from_the_quote():
    ticked_plan = Checkbox(is_ticked=True, option="family")
    unclear = Checkbox(is_ticked=True, option=None)
    rows = [
        CheckboxRow(1, 1, [unclear], "[x] (box not linked to an option) Body mass index: 37.2."),
        CheckboxRow(2, 2, [ticked_plan], "Plan applied for: [x] family."),
    ]
    text = DocumentText(TEXT.pages, TEXT.lines, rows)
    bmi, plan = validate_extracted_values(
        result(("bmi", 37.2, 1, 1), ("plan", "family", 2, 2)), text, "file.pdf", [BMI, PLAN], 20
    )
    assert bmi.problems == ["a box isn't clearly linked to an option: check the document"]
    assert plan.problems == []
    assert (plan.source.quote, plan.source.checkboxes) == (
        "Plan applied for: family.",
        [SourceCheckbox(is_ticked=True, option="family")],
    )
