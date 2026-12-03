"""The prompt for finding an applicant's values in one document: what the LLM is asked."""

from app.infrastructure.document_text import DocumentText
from app.rules.domain.models import Parameter

EXTRACTION_PROMPT = """You read one document an applicant gave for a health-insurance application,
and find the values of the listed facts that the document states.

You get the document's text, each line numbered ("[12] …", with [page N] markers), and the
facts: each with its name, type, allowed values, unit and description.

A form row with checkboxes is one entry over several lines ("[3–5] …"): "[x]" is a ticked box
and "[ ]" an empty one, each placed next to the option it stands for; in a table, the option is
in brackets after the box. A box marked "(box not linked to an option)" can't be read for sure:
don't take a value from it. To point to a row, give its first and last number.

For each fact the document states, give:
- "parameter": the fact's exact name;
- "value": in the fact's type: a number (in the fact's unit) for number facts; true or false for
  yes/no facts; one of the allowed values for "one of" facts; a list of allowed values for "list
  of" facts; text for text facts; a date as YYYY-MM-DD for date facts;
- "first_line", "last_line": the numbers of the first and last line that show the value (the
  same number twice when one line shows it). Their text is copied as the value's quote, and
  the boxes of a row as its checkboxes.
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
    numbered = text.format_numbered_text()
    return (
        "FACTS TO FIND:\n" + "\n".join(facts) + f"\n\nDOCUMENT TEXT (numbered lines):\n{numbered}"
    )
