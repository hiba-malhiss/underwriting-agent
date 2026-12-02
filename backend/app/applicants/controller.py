"""Applicants controller: the HTTP layer for checking an applicant (like a Spring @RestController).

    POST /applicants/{applicant_id}/check   {"documents": [{"name", "types"}]} → each rule's
        result, the values found (with their sources) and the missing documents. Nothing saved.

Only HTTP here; the steps are in service.py. Errors are raised, not caught: 400 for a document
that isn't the applicant's or an unknown type, 409 when there are no rules yet, 503 when a
service isn't configured.
"""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends

from app.applicants.dependencies import get_applicant_service
from app.applicants.schemas import CheckRequest, CheckResponse
from app.applicants.service import ApplicantService

router = APIRouter(prefix="/applicants", tags=["Applicants"])

Service = Annotated[ApplicantService, Depends(get_applicant_service)]


@router.post("/{applicant_id}/check", response_model=CheckResponse)
async def check_applicant(
    applicant_id: UUID, body: CheckRequest, service: Service
) -> CheckResponse:
    """Can take 10–30 seconds per document: each one is read and its values found by the LLM."""
    documents = [document.to_document() for document in body.documents]
    result = await service.check_applicant(applicant_id, documents)
    return CheckResponse.from_result(result)
