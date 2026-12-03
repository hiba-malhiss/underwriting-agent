"""One page in reading order, with each checkbox linked to its option by its place on the page.
The pages are built from Document Intelligence's own SDK types, with made-up positions in
inches: each character 0.1 wide, a line and a checkbox 0.2 high."""

from azure.ai.documentintelligence.models import (
    DocumentLine,
    DocumentPage,
    DocumentSelectionMark,
    DocumentSpan,
    DocumentTable,
    DocumentTableCell,
    DocumentWord,
)

from app.infrastructure.page_layout import UNCLEAR_OPTION_NOTE, read_page_layout

HEIGHT = 0.2


def rectangle(left: float, top: float, width: float, height: float = HEIGHT) -> list[float]:
    return [left, top, left + width, top, left + width, top + height, left, top + height]


class PageBuilder:
    """Adds lines and checkboxes to a page, each with its own place in the text (its span)."""

    def __init__(self):
        self.lines: list[DocumentLine] = []
        self.words: list[DocumentWord] = []
        self.checkboxes: list[DocumentSelectionMark] = []
        self.next_offset = 0

    def add_line(self, text: str, left: float, top: float) -> str:
        """Lays its words out from `left`: rightwards, or leftwards for Arabic text (then `left`
        is the line's right edge)."""
        is_right_to_left = any("؀" <= character <= "ۿ" for character in text)
        start, position = self.next_offset, left
        word_polygons = []
        for word in text.split():
            width = 0.1 * len(word)
            word_left = position - width if is_right_to_left else position
            word_polygons.append(rectangle(word_left, top, width))
            self.words.append(
                DocumentWord(
                    content=word,
                    polygon=word_polygons[-1],
                    span=DocumentSpan(offset=self.next_offset, length=len(word)),
                    confidence=1.0,
                )
            )
            self.next_offset += len(word) + 1
            position = position - width - 0.1 if is_right_to_left else position + width + 0.1
        lowest = min(polygon[0] for polygon in word_polygons)
        highest = max(polygon[2] for polygon in word_polygons)
        self.lines.append(
            DocumentLine(
                content=text,
                polygon=rectangle(lowest, top, highest - lowest),
                spans=[DocumentSpan(offset=start, length=len(text))],
            )
        )
        return text

    def add_checkbox(self, is_ticked: bool, left: float, top: float) -> int:
        """Returns its offset in the text (where a table cell finds it)."""
        offset = self.next_offset
        self.next_offset += 12
        self.checkboxes.append(
            DocumentSelectionMark(
                state="selected" if is_ticked else "unselected",
                polygon=rectangle(left, top, HEIGHT),
                span=DocumentSpan(offset=offset, length=10),
                confidence=1.0,
            )
        )
        return offset

    def page(self) -> DocumentPage:
        return DocumentPage(
            page_number=1,
            spans=[],
            lines=self.lines,
            words=self.words,
            selection_marks=self.checkboxes,
        )


def links(row) -> list[tuple[bool, str | None]]:
    return [(checkbox.is_ticked, checkbox.option) for checkbox in row.checkboxes]


def test_checkboxes_before_their_options_in_a_row_left_to_right():
    # Do you smoke? [x] Yes [ ] No
    page = PageBuilder()
    page.add_line("Do you smoke?", 1, 1)
    page.add_checkbox(True, 2.4, 1)
    page.add_line("Yes", 2.7, 1)
    page.add_checkbox(False, 3.1, 1)
    page.add_line("No", 3.4, 1)
    [row] = read_page_layout(page.page(), [])
    assert links(row) == [(True, "Yes"), (False, "No")]
    assert row.text_for_llm == "Do you smoke? [x] Yes [ ] No"


def test_checkboxes_after_their_options_when_the_row_ends_with_a_checkbox():
    # Yes [ ] No [x]: the checkbox between the two follows "Yes", not "No"
    page = PageBuilder()
    page.add_line("Yes", 1, 1)
    page.add_checkbox(False, 1.4, 1)
    page.add_line("No", 1.7, 1)
    page.add_checkbox(True, 2.0, 1)
    [row] = read_page_layout(page.page(), [])
    assert links(row) == [(False, "Yes"), (True, "No")]


def test_a_right_to_left_row_is_read_from_the_right_and_its_lines_put_in_that_order():
    # هل تدخن؟ [ ] نعم [x] لا, laid out from the right edge (x = 6) leftwards; Document
    # Intelligence gives its lines out of order
    page = PageBuilder()
    yes = page.add_line("نعم", 4.9, 1)
    question = page.add_line("هل تدخن؟", 6, 1)
    no = page.add_line("لا", 4.3, 1)
    page.add_checkbox(False, 4.95, 1)
    page.add_checkbox(True, 4.35, 1)
    [row] = read_page_layout(page.page(), [])
    assert links(row) == [(False, "نعم"), (True, "لا")]
    assert [line.text for line in row.lines] == [question, yes, no]
    assert row.text_for_llm == "هل تدخن؟ [ ] نعم [x] لا"


def test_a_checkbox_in_a_table_cell_stands_for_its_column_and_row():
    page = PageBuilder()
    page.add_line("Asthma", 1, 1)
    asthma_yes = page.add_checkbox(False, 2.5, 1)
    asthma_no = page.add_checkbox(True, 3.1, 1)

    def cell(row: int, column: int, content: str, offset: int = 0, kind: str = "content"):
        span = DocumentSpan(offset=offset, length=len(content))
        return DocumentTableCell(
            row_index=row, column_index=column, kind=kind, content=content, spans=[span]
        )

    table = DocumentTable(
        row_count=2,
        column_count=3,
        cells=[
            cell(0, 1, "Yes", kind="columnHeader"),
            cell(0, 2, "No", kind="columnHeader"),
            cell(1, 0, "Asthma"),
            cell(1, 1, ":unselected:", asthma_yes),
            cell(1, 2, ":selected:", asthma_no),
        ],
    )
    [row] = read_page_layout(page.page(), [table])
    assert links(row) == [(False, "Asthma: Yes"), (True, "Asthma: No")]
    assert row.text_for_llm == "Asthma [ ] (Yes) [x] (No)"


def test_a_checkbox_next_to_another_checkbox_is_unclear_never_guessed():
    # Smoker? [x] [ ] No: the first checkbox has a checkbox, not words, after it
    page = PageBuilder()
    page.add_line("Smoker?", 1, 1)
    page.add_checkbox(True, 1.8, 1)
    page.add_checkbox(False, 2.1, 1)
    page.add_line("No", 2.6, 1)
    [row] = read_page_layout(page.page(), [])
    assert links(row) == [(True, None), (False, "No")]
    assert row.text_for_llm == f"Smoker? [x] {UNCLEAR_OPTION_NOTE} [ ] No"


def test_a_checkbox_far_from_any_words_is_unclear():
    page = PageBuilder()
    page.add_checkbox(True, 1, 1)
    page.add_line("Diabetes", 3, 1)
    [row] = read_page_layout(page.page(), [])
    assert links(row) == [(True, None)]


def test_the_cross_printed_in_a_checkbox_is_not_a_word_of_the_row():
    page = PageBuilder()
    page.add_checkbox(True, 1, 1)
    page.add_line("✕", 1.05, 1.0)  # its center falls inside the checkbox
    page.add_line("Diabetes", 1.3, 1)
    [row] = read_page_layout(page.page(), [])
    assert links(row) == [(True, "Diabetes")]
    assert row.text_for_llm == "[x] Diabetes"


def test_other_lines_keep_their_order_and_a_row_takes_its_first_line_s_place():
    page = PageBuilder()
    page.add_line("Application form", 1, 0.5)
    page.add_line("Smoker?", 1, 1)
    page.add_checkbox(True, 1.8, 1)
    page.add_line("Yes", 2.1, 1)
    page.add_line("Signature", 1, 3)
    title, row, footer = read_page_layout(page.page(), [])
    assert (title.text, footer.text) == ("Application form", "Signature")
    assert [line.text for line in row.lines] == ["Smoker?", "Yes"]


def test_a_row_of_only_checkboxes_is_kept_unclear_at_the_end_of_its_page():
    page = PageBuilder()
    page.add_line("Application form", 1, 0.5)
    page.add_checkbox(True, 1, 1.5)
    page.add_line("Signature", 1, 3)
    title, footer, row = read_page_layout(page.page(), [])
    assert (title.text, footer.text) == ("Application form", "Signature")
    [empty_line] = row.lines  # a line with no words, so the row still gets a line number
    assert empty_line.text == ""
    assert links(row) == [(True, None)]
