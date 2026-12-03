"""Reads documents (PDFs, scans) with Azure Document Intelligence (Layout model), into the
numbered text the LLM reads (infrastructure/document_text.py).

The flow:
1. read(): the Layout call. It returns, per page, the lines, words and checkboxes (selection
   marks) with their place on the page (polygons), and the tables with their cells.
2. _build_document_text(): each page in reading order, with each checkbox linked to its option
   (infrastructure/page_layout.py); its lines are numbered across the whole document.

The identity needs the 'Cognitive Services User' role on the resource. Document Intelligence runs
on the Foundry (AI Services) resource, so its endpoint is the same.
"""

from azure.ai.documentintelligence.aio import DocumentIntelligenceClient
from azure.ai.documentintelligence.models import AnalyzeDocumentRequest, AnalyzeResult
from azure.core.credentials_async import AsyncTokenCredential
from azure.core.exceptions import AzureError, HttpResponseError

from app.core.errors import BadGatewayError
from app.infrastructure.document_text import CheckboxRow, DocumentText, PageSize, TextLine
from app.infrastructure.page_layout import PageCheckboxRow, PageLine, read_page_layout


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
                # Count characters like Python does, so the spans' offsets match its strings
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
        return _build_document_text(result)

    async def close(self) -> None:
        await self._client.close()


def _build_document_text(result: AnalyzeResult) -> DocumentText:
    """Every page in reading order, its lines numbered from 1 across the document. A checkbox
    row's lines get numbers one after another, and the row keeps them as a CheckboxRow."""
    pages: list[PageSize] = []
    lines: list[TextLine] = []
    checkbox_rows: list[CheckboxRow] = []
    for page in result.pages or []:
        pages.append(
            PageSize(number=page.page_number, width=page.width, height=page.height, unit=page.unit)
        )
        for page_item in read_page_layout(page, result.tables or []):
            if isinstance(page_item, PageCheckboxRow):
                first_line_number = len(lines) + 1
                for line in page_item.lines:
                    lines.append(_to_text_line(line, len(lines) + 1, page.page_number))
                checkbox_rows.append(
                    CheckboxRow(
                        first_line=first_line_number,
                        last_line=len(lines),
                        checkboxes=page_item.checkboxes,
                        text_for_llm=page_item.text_for_llm,
                    )
                )
            else:
                lines.append(_to_text_line(page_item, len(lines) + 1, page.page_number))
    return DocumentText(pages=pages, lines=lines, checkbox_rows=checkbox_rows)


def _to_text_line(line: PageLine, number: int, page_number: int) -> TextLine:
    return TextLine(number=number, text=line.text, page=page_number, polygon=line.polygon)
