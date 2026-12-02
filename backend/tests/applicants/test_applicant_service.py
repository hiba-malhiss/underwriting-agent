"""Checking an applicant end to end, with fakes for the files, the reader, the LLM and the
rulebook: document types → values found per document → merged → rules run → missing documents."""

import asyncio
from datetime import UTC, datetime
from uuid import uuid4

import pytest

from app.applicants.generation.extraction import ExtractionResult
from app.applicants.service import (
    ApplicantDocument,
    ApplicantService,
    CheckRejectedError,
    NoRulesError,
)
from app.infrastructure.document_text import DocumentText, PageSpan
from app.rules.domain.models import Rulebook
from app.rules.persistence.repository import RulebookVersion
from tests.infrastructure.test_document_text import with_lines

APPLICANT = uuid4()
REPORT = f"{APPLICANT}/report.pdf"
FORM = f"{APPLICANT}/form.pdf"


def rule(name: str, outcome: str, *conditions: tuple) -> dict:
    return {
        "name": name,
        "description": name,
        "rule_type": "automatic",
        "conditions": {
            "match": "all",
            "items": [{"parameter": p, "operator": o, "value": v} for p, o, v in conditions],
        },
        "outcome": outcome,
        "source": {"document": "guidelines.pdf", "quote": "q"},
    }


RULEBOOK = Rulebook.model_validate(
    {
        "parameters": [
            {
                "name": "documents_provided",
                "kind": "document",
                "value_type": "list",
                "description": "The documents given",
                "allowed_values": ["medical_report", "ecg"],
            },
            {"name": "age", "kind": "application", "value_type": "number", "description": "Age"},
            {"name": "bmi", "kind": "medical", "value_type": "number", "description": "BMI"},
        ],
        "rules": [
            rule("high_bmi", "decline", ("bmi", "greater_than", 40)),
            rule(
                "ecg_60_to_64",
                "require_document",
                ("age", "between", [60, 64]),
                ("documents_provided", "not_contains", "ecg"),
            ),
        ],
    }
)

# Each file's text, and the values the (fake) LLM finds in it, each with the line that shows it
TEXTS = {
    REPORT: "Medical report.\nAge: 62\nBody mass index: 37",
    FORM: "Application form.\nAge: 62",
}
FOUND = {
    REPORT: [("age", 62, 2), ("bmi", 37, 3)],
    FORM: [("age", 62, 2)],
}


class FakeFiles:
    async def download(self, name):
        return name.encode()


class FakeReader:
    async def read(self, data):
        content = TEXTS[data.decode()]
        return with_lines(DocumentText(content, [PageSpan(1, 0, len(content))]))


class FakeModel:
    """Answers with the values of the document whose text is in the prompt."""

    def __init__(self, found=FOUND):
        self.found = found

    async def structured(self, system, messages, output):
        # Each text's first line is its title, shown in the prompt as line 1
        document = next(
            name
            for name, text in TEXTS.items()
            if f"[1] {text.splitlines()[0]}" in messages[0].content
        )
        values = [
            {"parameter": p, "value": v, "first_line": line, "last_line": line}
            for p, v, line in self.found[document]
        ]
        return ExtractionResult.model_validate({"values": values})


class FakeRepository:
    def __init__(self, rulebook: Rulebook | None = RULEBOOK):
        self.rulebook = rulebook

    async def get_current(self):
        if self.rulebook is None:
            return None
        return RulebookVersion(4, datetime.now(UTC), None, self.rulebook)


def check(documents, model=None, repository=None):
    service = ApplicantService(
        FakeFiles(), FakeReader(), model or FakeModel(), repository or FakeRepository(), 20
    )
    return asyncio.run(service.check_applicant(APPLICANT, documents))


def statuses(result) -> dict[str, str]:
    return {rule_result.rule_name: rule_result.status for rule_result in result.results}


def test_values_are_found_merged_and_the_rules_run():
    result = check([ApplicantDocument(REPORT, ["medical_report"]), ApplicantDocument(FORM, [])])
    assert result.rulebook_version == 4
    assert result.document_values == {"documents_provided": ["medical_report"]}
    age = next(value for value in result.values if value.parameter == "age")
    assert (age.value, len(age.sources)) == (62, 2)  # the same age in both files
    assert statuses(result) == {"high_bmi": "passed", "ecg_60_to_64": "not_passed"}
    assert result.missing_documents == ["ecg"]


def test_a_file_holding_the_report_and_the_ecg_counts_as_both():
    result = check([ApplicantDocument(REPORT, ["medical_report", "ecg"])])
    assert statuses(result)["ecg_60_to_64"] == "passed"
    assert result.missing_documents == []


def test_conflicting_values_are_not_used_so_the_rule_lacks_data():
    found = {**FOUND, FORM: [("age", 58, 2)]}  # a different age from the report's
    result = check(
        [ApplicantDocument(REPORT, ["medical_report"]), ApplicantDocument(FORM, [])],
        model=FakeModel(found),
    )
    age = next(value for value in result.values if value.parameter == "age")
    assert age.value is None
    assert age.problems[0].startswith("conflict between documents")
    assert statuses(result)["ecg_60_to_64"] == "missing_data"


def test_no_rules_yet_is_refused():
    with pytest.raises(NoRulesError):
        check([ApplicantDocument(REPORT, [])], repository=FakeRepository(None))


def test_another_applicants_file_or_an_unknown_type_is_refused():
    with pytest.raises(CheckRejectedError, match="not this applicant's"):
        check([ApplicantDocument(f"{uuid4()}/other.pdf", [])])
    with pytest.raises(CheckRejectedError, match="Unknown document types: passport"):
        check([ApplicantDocument(REPORT, ["passport"])])
