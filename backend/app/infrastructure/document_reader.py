"""Reads documents (PDFs, scans) into text with Azure Document Intelligence (Layout model).

The text comes back as ONE continuous string in reading order, not page by page, so a paragraph
that starts at the bottom of one page and ends on the next stays whole. Where each page starts
and ends inside that string is kept too, and Document Intelligence's own lines, each with its
place in the text (spans) and on its PDF page (polygon): see infrastructure/document_text.py.

The identity needs the 'Cognitive Services User' role on the resource. Document Intelligence runs
on the Foundry (AI Services) resource, so its endpoint is the same.
"""

from azure.ai.documentintelligence.aio import DocumentIntelligenceClient
from azure.ai.documentintelligence.models import AnalyzeDocumentRequest
from azure.core.credentials_async import AsyncTokenCredential
from azure.core.exceptions import AzureError, HttpResponseError

from app.core.errors import BadGatewayError
from app.infrastructure.document_text import DocumentText, PageSpan, TextLine

# How Layout writes the checkboxes it sees, and how we show them: a ticked box matters (e.g.
# "Do you smoke? [x] Yes [ ] No"), so it's kept in a form the LLM reads easily
_CHECKBOX_MARKS = {":selected:": "[x]", ":unselected:": "[ ]"}


class DocumentReadError(BadGatewayError):
    """Document Intelligence couldn't read the file. Answered with 502, or with a message that
    says what to fix."""

    def public_message(self) -> str:
        return str(self)


class DocumentReader:
    """One shared client for the app's lifetime (opened at startup, closed at shutdown)."""

    def __init__(self, client: DocumentIntelligenceClient):
        self._client = client

    @classmethod
    def connect(cls, endpoint: str, credential: AsyncTokenCredential) -> "DocumentReader":
        return cls(DocumentIntelligenceClient(endpoint, credential))

    async def read(self, data: bytes) -> DocumentText:
        try:
            poller = await self._client.begin_analyze_document(
                "prebuilt-layout",
                AnalyzeDocumentRequest(bytes_source=data),
                # Count characters like Python does, so page offsets match the string
                string_index_type="unicodeCodePoint",
            )
            result = await poller.result()
        except HttpResponseError as error:
            if error.status_code in (401, 403):
                raise DocumentReadError(
                    "Not allowed to use Document Intelligence. Give your identity the "
                    "'Cognitive Services User' role on the AI resource (Access control (IAM))."
                ) from error
            raise DocumentReadError(f"Couldn't read the document: {error.message}") from error
        except AzureError as error:
            raise DocumentReadError("Document Intelligence couldn't be reached") from error

        pages = [
            PageSpan(
                number=page.page_number,
                start=page.spans[0].offset,
                end=page.spans[-1].offset + page.spans[-1].length,
                width=page.width,
                height=page.height,
                unit=page.unit,
            )
            for page in result.pages or []
            if page.spans
        ]
        return DocumentText(
            content=_readable_checkboxes(result.content or ""),
            pages=pages,
            lines=_build_numbered_lines(result.pages or []),
        )

    async def close(self) -> None:
        await self._client.close()


def _build_numbered_lines(pages) -> list[TextLine]:
    """Document Intelligence's lines, page by page in reading order, numbered from 1. A line's
    place in the text runs from its first span to its last (so a checkbox mark inside the line is
    part of it)."""
    lines = []
    for page in pages:
        for line in page.lines or []:
            if not line.spans:
                continue
            start = min(span.offset for span in line.spans)
            end = max(span.offset + span.length for span in line.spans)
            lines.append(
                TextLine(
                    number=len(lines) + 1,
                    start=start,
                    end=end,
                    page=page.page_number,
                    polygon=list(line.polygon or []),
                )
            )
    return lines


def _readable_checkboxes(content: str) -> str:
    """ ":selected:" → "[x]" and ":unselected:" → "[ ]", padded with spaces to the same length,
    so every page's offsets stay correct."""
    for mark, shown in _CHECKBOX_MARKS.items():
        # ljust() بتضيف مسافات على يمين النص حتى يصير بنفس الطول الأصلي.
        # مثلاً:
        #   ":selected:"  # 10 characters
        #   "[x]"         # 3 characters → "[x]" + 7 spaces = 10 characters
        content = content.replace(mark, shown.ljust(len(mark)))
    return content
