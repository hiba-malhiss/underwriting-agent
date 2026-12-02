"""Reading a document with Document Intelligence (replaced by a fixed result): checkboxes kept
readable without moving offsets, and the service's own lines numbered with their page and place."""

import asyncio
from types import SimpleNamespace

from app.infrastructure.document_reader import DocumentReader, _readable_checkboxes


# A ticked box matters ("Do you smoke? [x] Yes"): it's kept readable, and page offsets don't move
def test_checkboxes_stay_readable_without_moving_offsets():
    content = "Do you smoke? :selected: Yes :unselected: No"
    readable = _readable_checkboxes(content)
    assert readable.split() == ["Do", "you", "smoke?", "[x]", "Yes", "[", "]", "No"]
    assert len(readable) == len(content)
    assert readable.index("Yes") == content.index("Yes")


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
