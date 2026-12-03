"""A numbered document text for tests, as the reader builds it from a document without
checkboxes: each non-empty line of each page is one numbered line."""

from app.infrastructure.document_text import DocumentText, PageSize, TextLine


def numbered_text(*pages: str) -> DocumentText:
    lines: list[TextLine] = []
    for page_number, page in enumerate(pages, start=1):
        for text in page.split("\n"):
            if text.strip():
                lines.append(TextLine(number=len(lines) + 1, text=text.strip(), page=page_number))
    return DocumentText(
        pages=[PageSize(number) for number in range(1, len(pages) + 1)], lines=lines
    )
