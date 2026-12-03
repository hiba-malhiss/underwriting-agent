"""Reading a document with Document Intelligence (replaced by a fixed Layout result): its own
lines numbered with their page and place, each with its words, and the checkboxes of a form row
or a table cell kept apart from the text, linked to their option."""

import asyncio
from types import SimpleNamespace

import pytest

from app.infrastructure.document_reader import DocumentReader


class FakeClient:
    """Document Intelligence replaced by a fixed Layout result."""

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


def rectangle(left: float, top: float, width: float, height: float = 0.2) -> list[float]:
    return [left, top, left + width, top, left + width, top + height, left, top + height]


class FakePage:
    """Builds a page as Layout gives it: the text in `content` order (shared by all pages), and
    each line's and box's span in the text and place on the page (each character 0.1 wide)."""

    def __init__(self, number: int, content: list[str]):
        self.number, self.content = number, content
        self.start = len("".join(content))
        self.words, self.lines, self.marks = [], [], []

    def add_line(self, text: str, left: float, top: float):
        offset = len("".join(self.content))
        self.content.append(text + "\n")
        words, position = [], left
        for word in text.split():
            words.append(
                SimpleNamespace(
                    content=word,
                    span=span(offset, len(word)),
                    polygon=rectangle(position, top, 0.1 * len(word)),
                )
            )
            offset += len(word) + 1
            position += 0.1 * len(word) + 0.1
        self.words += words
        self.lines.append(
            SimpleNamespace(
                content=text,
                spans=[span(words[0].span.offset, len(text))],
                polygon=rectangle(left, top, position - 0.1 - left),
            )
        )

    def add_box(self, is_ticked: bool, left: float, top: float) -> int:
        offset = len("".join(self.content))
        mark = ":selected:" if is_ticked else ":unselected:"
        self.content.append(mark + "\n")
        self.marks.append(
            SimpleNamespace(
                state="selected" if is_ticked else "unselected",
                span=span(offset, len(mark)),
                polygon=rectangle(left, top, 0.2),
            )
        )
        return offset

    def build(self):
        return SimpleNamespace(
            page_number=self.number,
            width=8.5,
            height=11,
            unit="inch",
            spans=[span(self.start, len("".join(self.content)) - self.start)],
            lines=self.lines,
            words=self.words,
            selection_marks=self.marks,
        )


def cell(row: int, column: int, content: str, offset: int = 0, kind: str = "content"):
    return SimpleNamespace(
        row_index=row,
        column_index=column,
        kind=kind,
        content=content,
        spans=[span(offset, len(content))],
    )


def read_sample_form():
    """Page 1: a line, and the row "Do you smoke? [x] Yes [ ] No" (3 lines, 2 boxes). Page 2: a
    table row "Asthma | [ ] | [x]" under the headers "Yes" and "No"."""
    content: list[str] = []
    page_1 = FakePage(1, content)
    page_1.add_line("Plan: family", 1, 1)
    page_1.add_line("Do you smoke?", 1, 2)
    page_1.add_box(True, 2.4, 2)
    page_1.add_line("Yes", 2.7, 2)
    page_1.add_box(False, 3.1, 2)
    page_1.add_line("No", 3.4, 2)
    page_2 = FakePage(2, content)
    page_2.add_line("Asthma", 1, 1)
    asthma_yes = page_2.add_box(False, 2.5, 1)
    asthma_no = page_2.add_box(True, 3.1, 1)
    table = SimpleNamespace(
        cells=[
            cell(0, 1, "Yes", kind="columnHeader"),
            cell(0, 2, "No", kind="columnHeader"),
            cell(1, 0, "Asthma"),
            cell(1, 1, ":unselected:", asthma_yes),
            cell(1, 2, ":selected:", asthma_no),
        ]
    )
    result = SimpleNamespace(
        content="".join(content), pages=[page_1.build(), page_2.build()], tables=[table]
    )
    return asyncio.run(DocumentReader(FakeClient(result)).read(b"%PDF"))


def test_the_reader_numbers_document_intelligences_lines_across_pages():
    text = read_sample_form()
    assert [(line.number, line.text, line.page) for line in text.lines] == [
        (1, "Plan: family", 1),
        (2, "Do you smoke?", 1),
        (3, "Yes", 1),
        (4, "No", 1),
        (5, "Asthma", 2),
    ]
    assert text.lines[1].polygon == pytest.approx(rectangle(1, 2, 1.3))
    assert (text.pages[0].width, text.pages[0].height, text.pages[0].unit) == (8.5, 11, "inch")


def test_the_llm_reads_a_form_row_as_one_entry_with_its_boxes_in_place():
    assert read_sample_form().format_numbered_text() == (
        "[page 1]\n"
        "[1] Plan: family\n"
        "[2–4] Do you smoke? [x] Yes [ ] No\n"
        "[page 2]\n"
        "[5] Asthma [ ] (Yes) [x] (No)"
    )


def test_the_quote_is_the_original_text_and_the_boxes_come_apart_from_it():
    text = read_sample_form()
    part_of_a_row = text.get_evidence(3, 3, max_lines=20)  # all the row's boxes still come
    assert part_of_a_row.quote == "Yes"
    assert [(box.is_ticked, box.option) for box in part_of_a_row.checkboxes] == [
        (True, "Yes"),
        (False, "No"),
    ]
    table_row = text.get_evidence(5, 5, max_lines=20)
    assert table_row.quote == "Asthma"
    assert [(box.is_ticked, box.option) for box in table_row.checkboxes] == [
        (False, "Asthma: Yes"),
        (True, "Asthma: No"),
    ]
    assert text.get_evidence(1, 1, max_lines=20).checkboxes == []
