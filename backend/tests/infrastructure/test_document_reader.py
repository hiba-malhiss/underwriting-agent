"""Read text: finding a quote and its page(s), including a paragraph split across two pages."""

import asyncio
from types import SimpleNamespace

from app.infrastructure.document_reader import (
    DocumentReader,
    DocumentText,
    PageSpan,
    TextLine,
    _readable_checkboxes,
)

PAGE_1 = "1. Age limits\nApplicants over 65 years of age are\n"
PAGE_2 = "not eligible for new coverage.\n2. Smoking\nSmokers are referred for review."
DOCUMENT = DocumentText(
    content=PAGE_1 + PAGE_2,
    pages=[
        PageSpan(1, 0, len(PAGE_1)),
        PageSpan(2, len(PAGE_1), len(PAGE_1) + len(PAGE_2)),
    ],
)


def test_a_quote_on_one_page():
    assert DOCUMENT.locate("Smokers are referred for review.") == (2, 2)


# The sentence starts on page 1 and ends on page 2: it still matches, with both pages
def test_a_quote_split_across_two_pages():
    quote = "Applicants over 65 years of age are not eligible for new coverage."
    assert DOCUMENT.locate(quote) == (1, 2)


# The LLM's spacing and quote marks can differ from the PDF's; the words must still match
def test_spaces_line_breaks_and_curly_quotes_do_not_matter():
    assert DOCUMENT.locate("Applicants   over 65\nyears of age") == (1, 1)
    curly = DocumentText("Applicant’s age", [PageSpan(1, 0, 15)])
    assert curly.locate("Applicant's age") == (1, 1)


# A made-up quote (or one with a changed number) is not found
def test_a_quote_that_is_not_in_the_text():
    assert DOCUMENT.locate("Applicants over 70 years of age are not eligible") is None
    assert DOCUMENT.locate("") is None


def test_page_markers_show_where_each_page_starts():
    marked = DOCUMENT.with_page_markers()
    assert marked.startswith("[page 1]\n1. Age limits")
    assert "\n[page 2]\nnot eligible for new coverage." in marked


# A ticked box matters ("Do you smoke? [x] Yes"): it's kept readable, and page offsets don't move
def test_checkboxes_stay_readable_without_moving_offsets():
    content = "Do you smoke? :selected: Yes :unselected: No"
    readable = _readable_checkboxes(content)
    assert readable.split() == ["Do", "you", "smoke?", "[x]", "Yes", "[", "]", "No"]
    assert len(readable) == len(content)
    assert readable.index("Yes") == content.index("Yes")
    assert DocumentText(readable, [PageSpan(1, 0, len(readable))]).locate("[x] Yes") == (1, 1)


# Layout reads bullet points as ticked boxes, so "[x]" can sit inside a sentence: still matches
def test_checkbox_marks_inside_a_sentence_do_not_break_a_quote():
    text = "with proof [x]        of enrolment.\nNext point"
    document = DocumentText(text, [PageSpan(1, 0, len(text))])
    assert document.locate("with proof of enrolment.") == (1, 1)


# Part of a sentence, ended with a "." by the LLM, still matches; changed words still don't
def test_punctuation_at_the_edges_of_a_quote_does_not_matter():
    text = "A spouse requires a marriage certificate and children require a birth certificate."
    document = DocumentText(text, [PageSpan(1, 0, len(text))])
    assert document.locate("A spouse requires a marriage certificate.") == (1, 1)
    assert document.locate("A spouse needs a marriage certificate.") is None


# Two bullets quoted together: Layout reads the bullet between them as a stray "." (or "•")
def test_bullets_between_quoted_lines_do_not_break_a_quote():
    text = "age.\n. Principal: 18 to 64 years.\n. Spouse: 18 to 64 years.\n• Child: up to 21."
    document = DocumentText(text, [PageSpan(1, 0, len(text))])
    quote = "Principal: 18 to 64 years. Spouse: 18 to 64 years. Child: up to 21."
    assert document.locate(quote) == (1, 1)


# A dot that isn't alone still counts: numbers and sentence ends must match exactly
def test_dots_inside_numbers_still_count():
    text = "HbA1c above 7.5% is referred."
    document = DocumentText(text, [PageSpan(1, 0, len(text))])
    assert document.locate("HbA1c above 7.5%") == (1, 1)
    assert document.locate("HbA1c above 75%") is None


# ---- Numbered lines: the LLM points to lines, code copies them as the quote ----


def with_lines(text: DocumentText) -> DocumentText:
    """The test text with its lines, as Document Intelligence would give them: one per line of
    the content (here simply its line breaks), on the page where it starts."""
    lines, offset = [], 0
    for part in text.content.split("\n"):
        if part.strip():
            page = text.page_at(offset)
            lines.append(TextLine(len(lines) + 1, offset, offset + len(part), page))
        offset += len(part) + 1
    return DocumentText(content=text.content, pages=text.pages, lines=lines)


NUMBERED = with_lines(DOCUMENT)


def test_the_llm_reads_build_numbered_lines_with_page_markers():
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
    content = _readable_checkboxes("Do you smoke? :selected: No\n")
    text = with_lines(DocumentText(content=content, pages=[PageSpan(1, 0, len(content))]))
    assert text.get_evidence(1, 1, max_lines=20).quote == "Do you smoke? [x] No"


# ---- The reader keeps Document Intelligence's own lines, with their place on the page ----


class FakeClient:
    """Document Intelligence replaced by a fixed Layout result: two pages, each line with its
    spans and polygon."""

    def __init__(self, result):
        self.result = result

    async def begin_analyze_document(self, *args, **kwargs):
        result = self.result

        class Poller:
            async def result(self):
                return result

        return Poller()


def span(offset: int, length: int):
    return SimpleNamespace(offset=offset, length=length)


def test_the_reader_numbers_document_intelligences_lines_across_pages():
    content = "Plan: family\nAge: 62\nBMI 36.5"
    page_1 = SimpleNamespace(
        page_number=1,
        width=8.5,
        height=11,
        unit="inch",
        spans=[span(0, 21)],
        lines=[
            SimpleNamespace(
                content="Plan: family", spans=[span(0, 12)], polygon=[1, 1, 3, 1, 3, 1.2, 1, 1.2]
            ),
            SimpleNamespace(
                content="Age: 62", spans=[span(13, 7)], polygon=[1, 2, 2, 2, 2, 2.2, 1, 2.2]
            ),
        ],
    )
    page_2 = SimpleNamespace(
        page_number=2,
        width=8.5,
        height=11,
        unit="inch",
        spans=[span(21, 8)],
        lines=[
            SimpleNamespace(
                content="BMI 36.5", spans=[span(21, 8)], polygon=[1, 1, 2, 1, 2, 1.2, 1, 1.2]
            )
        ],
    )
    result = SimpleNamespace(content=content, pages=[page_1, page_2])

    text = asyncio.run(DocumentReader(FakeClient(result)).read(b"%PDF"))

    assert [(line.number, line.page) for line in text.lines] == [(1, 1), (2, 1), (3, 2)]
    assert text.lines[1].polygon == [1, 2, 2, 2, 2, 2.2, 1, 2.2]
    assert (text.pages[0].width, text.pages[0].height, text.pages[0].unit) == (8.5, 11, "inch")
    assert text.get_evidence(2, 3, max_lines=20).quote == "Age: 62 BMI 36.5"
