"""Applicants service: check one applicant against the current rules (like a Spring @Service).

check_applicant: the current rulebook → the document parameters from the types the user gave
each file (code) → each document read and its values found by the LLM, in parallel, each value
validated (generation/extraction.py) → the documents' values merged (domain/values.py) → the
rules run on them (rules/domain/evaluator.py) → the result, with the missing documents.

Nothing about the applicant is saved: the result is computed, shown, and gone (v1).
Plain Python on purpose: no FastAPI. Its parts are passed in, so tests give it fakes.
"""

import asyncio
from dataclasses import dataclass
from uuid import UUID

from app.applicants.domain.values import (
    ApplicantValue,
    ValidatedValue,
    find_missing_documents,
    get_document_types,
    get_extractable_parameters,
    merge_extracted_values,
    resolve_document_parameters,
)
from app.applicants.generation.extraction import ExtractionResult, validate_extracted_values
from app.applicants.generation.prompts import EXTRACTION_PROMPT, build_extraction_prompt
from app.core.errors import BadRequestError, ConflictError
from app.infrastructure.document_reader import DocumentReader
from app.infrastructure.llm import LanguageModel, Message
from app.infrastructure.storage.blob import BlobStore
from app.rules.domain.evaluator import RuleResult, evaluate
from app.rules.domain.models import Parameter, Rule
from app.rules.persistence.repository import RulebookRepository


class NoRulesError(ConflictError):
    """There's no approved rulebook to check against yet. Answered with 409."""


class CheckRejectedError(BadRequestError):
    """A document that isn't this applicant's, or a document type the rulebook doesn't know.
    Answered with 400."""


@dataclass(frozen=True)
class ApplicantDocument:
    name: str  # the file's stored name, "<applicant_id>/<random>-<filename>"
    types: list[str]  # the document types the user gave it (several for a combined file)


@dataclass(frozen=True)
class CheckResult:
    rulebook_version: int
    document_values: dict[str, list[str]]  # the document parameters, from the types given
    values: list[ApplicantValue]  # the other parameters, found in the documents
    results: list[RuleResult]  # one per rule
    rules: list[Rule]  # the rules checked, to show each result next to its rule
    missing_documents: list[str]


class ApplicantService:
    def __init__(
        self,
        applicant_files: BlobStore,
        reader: DocumentReader,
        model: LanguageModel,
        repository: RulebookRepository,
        max_quote_lines: int,
    ):
        self._applicant_files = applicant_files
        self._reader = reader
        self._model = model
        self._repository = repository
        self._max_quote_lines = max_quote_lines  # the most lines one value may quote

    async def check_applicant(
        self, applicant_id: UUID, documents: list[ApplicantDocument]
    ) -> CheckResult:
        # 1. The current rules, and the documents checked against them
        current = await self._repository.get_current()
        if current is None:
            raise NoRulesError("There are no approved rules yet: save rules from guidelines first")
        parameters = current.rulebook.parameters
        _ensure_valid_documents(applicant_id, documents, get_document_types(parameters))

        # 2. Which documents were given: from the types the user gave each file (code)
        types_by_file = {document.name: document.types for document in documents}
        document_values = resolve_document_parameters(types_by_file, parameters)

        # 3. The other values: found by the LLM in each document, at the same time, validated
        extractable = get_extractable_parameters(parameters)
        found_per_document = await asyncio.gather(
            *(
                self._extract_document_parameters(document.name, extractable)
                for document in documents
            )
        )
        values = merge_extracted_values([v for found in found_per_document for v in found])

        # 4. Run the rules: only usable values (a value with problems or a conflict is missing)
        usable = {value.parameter: value.value for value in values if value.value is not None}
        results = evaluate(current.rulebook, {**usable, **document_values})

        return CheckResult(
            rulebook_version=current.version,
            document_values=document_values,
            values=values,
            results=results,
            rules=current.rulebook.rules,
            missing_documents=find_missing_documents(current.rulebook, results, document_values),
        )

    async def _extract_document_parameters(
        self, document_name: str, parameters: list[Parameter]
    ) -> list[ValidatedValue]:
        """One document: read it, ask the LLM for the values it states, validate them."""
        data = await self._applicant_files.download(document_name)
        text = await self._reader.read(data)
        prompt = build_extraction_prompt(text, parameters)
        result = await self._model.structured(
            EXTRACTION_PROMPT, [Message("user", prompt)], ExtractionResult
        )
        return validate_extracted_values(
            result, text, document_name, parameters, self._max_quote_lines
        )


def _ensure_valid_documents(
    applicant_id: UUID, documents: list[ApplicantDocument], document_types: list[str]
) -> None:
    """Every document is this applicant's, and every type given is one the rulebook knows."""
    if not documents:
        raise CheckRejectedError("Give at least one document to check")
    for document in documents:
        if not document.name.startswith(f"{applicant_id}/"):
            raise CheckRejectedError(f"{document.name} is not this applicant's document")
        unknown = [t for t in document.types if t not in document_types]
        if unknown:
            raise CheckRejectedError(f"Unknown document types: {', '.join(unknown)}")
