"""Wiring for the applicants module: the shared clients it needs, from the documents and rules
modules' getters (a part that isn't configured in .env answers 503 with what to set)."""

from typing import Annotated

from fastapi import Depends

from app.applicants.service import ApplicantService
from app.core.settings import settings
from app.documents.dependencies import get_stores
from app.documents.types import DocumentType
from app.infrastructure.document_reader import DocumentReader
from app.infrastructure.llm import LanguageModel
from app.infrastructure.storage.blob import BlobStore
from app.rules.dependencies import (
    get_document_reader,
    get_language_model,
    get_rulebook_repository,
)
from app.rules.persistence.repository import RulebookRepository


def get_applicant_service(
    stores: Annotated[dict[DocumentType, BlobStore], Depends(get_stores)],
    reader: Annotated[DocumentReader, Depends(get_document_reader)],
    model: Annotated[LanguageModel, Depends(get_language_model)],
    repository: Annotated[RulebookRepository, Depends(get_rulebook_repository)],
) -> ApplicantService:
    # The applicant's files are in the "applicant" documents' container
    return ApplicantService(
        stores[DocumentType.APPLICANT], reader, model, repository, settings.max_quote_lines
    )
