"""The prompt for finding an applicant's values in one document: what the LLM is asked."""

from app.infrastructure.document_reader import DocumentText
from app.rules.domain.models import Parameter

EXTRACTION_PROMPT = """You read one document an applicant gave for a health-insurance application,
and find the values of the listed facts that the document states.

You get the document's text (with [page N] markers) and the facts: each with its name, type,
allowed values, unit and description.

For each fact the document states, give:
- "parameter": the fact's exact name;
- "value": in the fact's type: a number (in the fact's unit) for number facts; true or false for
  yes/no facts; one of the allowed values for "one of" facts; a list of allowed values for "list
  of" facts; text for text facts; a date as YYYY-MM-DD for date facts;
- "quote": ONE continuous passage copied WORD FOR WORD from the text that shows the value; never
  include [page N] markers.
Leave out every fact the document doesn't state. Never guess, assume or calculate a value."""


def build_extraction_prompt(text: DocumentText, parameters: list[Parameter]) -> str:
    """The facts to look for and the document's text."""
    facts = []
    for parameter in parameters:
        details = [parameter.value_type]
        if parameter.allowed_values:
            details.append("allowed: " + " | ".join(parameter.allowed_values))
        if parameter.unit:
            details.append(parameter.unit)
        facts.append(f"- {parameter.name} ({', '.join(details)}): {parameter.description}")
    return "FACTS TO FIND:\n" + "\n".join(facts) + f"\n\nDOCUMENT TEXT:\n{text.with_page_markers()}"
