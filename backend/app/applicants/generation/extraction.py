"""The LLM's answer for one document (the values it found), and its validation by code: the
parameter exists, the value fits it, and the quote is really in the text (which gives its page).
Nothing is dropped: a value with problems is kept with them, and merging leaves it unused."""

from app.applicants.domain.values import ValidatedValue, ValueSource
from app.infrastructure.document_reader import DocumentText
from app.rules.domain.models import Parameter, Scalar, Strict
from app.rules.domain.validation import value_problem


class ExtractedValue(Strict):
    """One value the LLM found in a document."""

    parameter: str  # the parameter's name
    value: Scalar | list[str]
    quote: str  # copied word for word from the document


class ExtractionResult(Strict):
    values: list[ExtractedValue]


def validate_extracted_values(
    result: ExtractionResult,
    text: DocumentText,
    document_name: str,
    parameters: list[Parameter],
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
        pages = text.locate(extracted.quote)
        if pages is None:
            problems.append("quote not found in the document")
        source = ValueSource(
            document=document_name, page=pages[0] if pages else None, quote=extracted.quote
        )
        validated.append(
            ValidatedValue(
                parameter=extracted.parameter,
                value=extracted.value,
                source=source,
                problems=problems,
            )
        )
    return validated
