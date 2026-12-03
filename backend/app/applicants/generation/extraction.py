"""The LLM's answer for one document (the values it found, each with the lines that show it),
and its validation by code: the parameter exists, the value fits it, the lines exist (their
exact text is copied as the quote, with its page and the boxes of its form rows), and none of
those boxes is unclear (a box not linked to an option is never read). Nothing is dropped: a
value with problems is kept with them, and merging leaves it unused."""

from app.applicants.domain.values import SourceCheckbox, ValidatedValue, ValueSource
from app.infrastructure.document_text import DocumentText
from app.rules.domain.models import Parameter, Scalar, Strict
from app.rules.domain.validation import value_problem


class ExtractedValue(Strict):
    """One value the LLM found in a document."""

    parameter: str  # the parameter's name
    value: Scalar | list[str]
    # The lines that show it (the same number twice for one line): code copies them as the quote
    first_line: int
    last_line: int


class ExtractionResult(Strict):
    values: list[ExtractedValue]


def validate_extracted_values(
    result: ExtractionResult,
    text: DocumentText,
    document_name: str,
    parameters: list[Parameter],
    max_quote_lines: int,
) -> list[ValidatedValue]:
    """Each value the LLM found in this document, with its problems (none: it can be used)."""
    parameters_by_name = {parameter.name: parameter for parameter in parameters}
    validated = []
    for extracted in result.values:
        problems = []
        parameter = parameters_by_name.get(extracted.parameter)
        if parameter is None:
            problems.append(f"unknown parameter '{extracted.parameter}'")
        else:
            problem = value_problem(parameter, extracted.value)
            if problem:
                problems.append(problem)
        source, source_problems = build_value_source(
            text, document_name, extracted.first_line, extracted.last_line, max_quote_lines
        )
        problems += source_problems
        validated.append(
            ValidatedValue(
                parameter=extracted.parameter,
                value=extracted.value,
                source=source,
                problems=problems,
            )
        )
    return validated


def build_value_source(
    text: DocumentText, document_name: str, first_line: int, last_line: int, max_lines: int
) -> tuple[ValueSource, list[str]]:
    """The value's source made of those lines: their exact text, first page and checkboxes.
    Lines that don't exist, or too many of them, are a problem (the source then only says which
    lines); so is a box among them that isn't linked to an option (the underwriter checks it)."""
    evidence = text.get_evidence(first_line, last_line, max_lines)
    lines = f"lines {first_line}–{last_line}"
    if evidence is None:
        problem = f"{lines} aren't lines of the document, or are more than {max_lines} lines"
        return ValueSource(document=document_name, page=None, quote=lines), [problem]
    source = ValueSource(
        document=document_name,
        page=evidence.first_page,
        quote=evidence.quote,
        checkboxes=[
            SourceCheckbox(is_ticked=checkbox.is_ticked, option=checkbox.option)
            for checkbox in evidence.checkboxes
        ],
    )
    if any(checkbox.option is None for checkbox in evidence.checkboxes):
        return source, ["a box isn't clearly linked to an option: check the document"]
    return source, []
