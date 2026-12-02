"""The applicants API's request and response bodies."""

from typing import Self

from pydantic import BaseModel

from app.applicants.domain.values import ApplicantValue
from app.applicants.service import ApplicantDocument, CheckResult
from app.rules.domain.evaluator import Status
from app.rules.domain.models import Rule


class ApplicantDocumentRequest(BaseModel):
    name: str  # the file's stored name (from the applicant's documents list)
    types: list[str] = []  # the document types it contains (several for a combined file)

    def to_document(self) -> ApplicantDocument:
        return ApplicantDocument(name=self.name, types=self.types)


class CheckRequest(BaseModel):
    documents: list[ApplicantDocumentRequest]  # the applicant's files to check, with their types


class RuleResultResponse(BaseModel):
    rule: Rule
    status: Status  # passed, not_passed, missing_data, needs_judgment
    explanation: str
    missing_parameters: list[str]


class CheckResponse(BaseModel):
    rulebook_version: int
    document_values: dict[str, list[str]]  # the document parameters, from the types given
    values: list[ApplicantValue]  # the other parameters, with their sources and problems
    results: list[RuleResultResponse]
    missing_documents: list[str]

    @classmethod
    def from_result(cls, result: CheckResult) -> Self:
        rules_by_name = {rule.name: rule for rule in result.rules}
        return cls(
            rulebook_version=result.rulebook_version,
            document_values=result.document_values,
            values=result.values,
            results=[
                RuleResultResponse(
                    rule=rules_by_name[rule_result.rule_name],
                    status=rule_result.status,
                    explanation=rule_result.explanation,
                    missing_parameters=rule_result.missing_parameters,
                )
                for rule_result in result.results
            ],
            missing_documents=result.missing_documents,
        )
