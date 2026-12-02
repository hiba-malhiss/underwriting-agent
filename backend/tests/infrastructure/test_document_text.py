"""A document's text: its numbered lines, the LLM's view with line numbers, and evidence by line
range (the exact text and its pages)."""

from app.infrastructure.document_text import DocumentText, PageSpan, TextLine

PAGE_1 = "1. Age limits\nApplicants over 65 years of age are\n"
PAGE_2 = "not eligible for new coverage.\n2. Smoking\nSmokers are referred for review."
DOCUMENT = DocumentText(
    content=PAGE_1 + PAGE_2,
    pages=[
        PageSpan(1, 0, len(PAGE_1)),
        PageSpan(2, len(PAGE_1), len(PAGE_1) + len(PAGE_2)),
    ],
)


def with_lines(text: DocumentText) -> DocumentText:
    """The test text with its lines, as Document Intelligence would give them: one per line of
    the content (here simply its line breaks), on the page where it starts."""
    lines, offset = [], 0
    for part in text.content.split("\n"):
        if part.strip():
            page = next(page.number for page in text.pages if page.start <= offset < page.end)
            lines.append(TextLine(len(lines) + 1, offset, offset + len(part), page))
        offset += len(part) + 1
    return DocumentText(content=text.content, pages=text.pages, lines=lines)


NUMBERED = with_lines(DOCUMENT)


def test_the_llm_reads_numbered_lines_with_page_markers():
    assert NUMBERED.format_numbered_text() == (
        "[page 1]\n"
        "[1] 1. Age limits\n"
        "[2] Applicants over 65 years of age are\n"
        "[page 2]\n"
        "[3] not eligible for new coverage.\n"
        "[4] 2. Smoking\n"
        "[5] Smokers are referred for review."
    )


def test_quoted_lines_are_the_exact_text_as_one_passage_with_their_pages():
    quoted = NUMBERED.get_evidence(2, 3, max_lines=20)
    assert quoted.quote == "Applicants over 65 years of age are not eligible for new coverage."
    assert (quoted.first_page, quoted.last_page) == (1, 2)  # across the page break


def test_one_line_is_quoted_by_giving_it_as_first_and_last():
    quoted = NUMBERED.get_evidence(5, 5, max_lines=20)
    assert (quoted.quote, quoted.first_page, quoted.last_page) == (
        "Smokers are referred for review.",
        2,
        2,
    )


def test_lines_that_dont_exist_or_too_many_lines_are_refused():
    assert NUMBERED.get_evidence(0, 1, max_lines=20) is None
    assert NUMBERED.get_evidence(4, 9, max_lines=20) is None  # there are 5 lines
    assert NUMBERED.get_evidence(3, 2, max_lines=20) is None  # first after last
    assert NUMBERED.get_evidence(1, 5, max_lines=4) is None  # more than the limit
    assert NUMBERED.get_evidence(1, 4, max_lines=4) is not None


def test_checkbox_padding_doesnt_show_in_a_quote():
    content = "Do you smoke? [x]        No\n"  # as the reader shows a ticked box (padded)
    text = with_lines(DocumentText(content=content, pages=[PageSpan(1, 0, len(content))]))
    assert text.get_evidence(1, 1, max_lines=20).quote == "Do you smoke? [x] No"
