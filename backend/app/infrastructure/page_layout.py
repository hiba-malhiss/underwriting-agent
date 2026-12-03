"""One page's lines in reading order, with each checkbox linked to its option by its place on
the page. Plain code over Document Intelligence's Layout result: no Azure calls here.

Why this exists: Document Intelligence returns a checkbox as a selection mark apart from the
text, never inside a line. A form row ("question, box, option, box, option") comes back as one
line per option, and right-to-left rows can come back out of order. Its own key-value pairs
feature links boxes to the wrong options on Arabic forms (docs/DECISIONS.md, row 18), so the
linking is done here, from the positions. Everything else (lines, words, marks, tables) is the
service's own.

The flow, for each page (read_page_layout):
1. Each line gets its words (the SDK gives them apart; a word belongs to the line whose spans
   hold its offset).
2. Checkboxes at the same height form a row; the lines at that height belong to it.
3. Each row is read in its reading direction: right to left when most of its letters are
   Arabic or Hebrew.
4. Each checkbox is linked to its option:
   - in a table: its column's header (with the row's first cell), from the service's own table;
   - elsewhere, by how the row is laid out. A row that ends with a checkbox puts each box after
     its option ("Smoker? Yes [x] No [ ]"), so a box takes the words right before it; any other
     row puts each box before its option ("[x] Yes [ ] No"), so a box takes the words right
     after it. The words must be right next to the box: no other box between them, and a gap of
     at most MAX_GAP_IN_CHECKBOX_HEIGHTS.
   - otherwise the option is unclear (None). It is never guessed.
5. The lines that aren't in a checkbox row keep Document Intelligence's order; a row takes the
   place of its first line. A row with no words at all keeps its checkboxes on an empty line at
   the end of the page, so a checkbox is never dropped.

The lines' own text is never changed. The row with its checkboxes in place (`text_for_llm`) is
only what the LLM reads; the checkboxes stay apart from the quote (document_text.py).
"""

import re
from dataclasses import dataclass

from azure.ai.documentintelligence.models import (
    DocumentLine,
    DocumentPage,
    DocumentSelectionMark,
    DocumentSelectionMarkState,
    DocumentTable,
    DocumentTableCellKind,
    DocumentWord,
)

from app.infrastructure.document_text import Checkbox

# How far a checkbox may be from its option's words, in checkbox heights. Measured from the box
# size, not in inches or pixels, so it works the same on a PDF (inches) and a scan (pixels).
# On the real forms, a box sits about half its height from its option; 1.5 leaves room without
# reaching the next option.
MAX_GAP_IN_CHECKBOX_HEIGHTS = 1.5
UNCLEAR_OPTION_NOTE = "(box not linked to an option)"

# How a checkbox appears inside a table cell's text, and the cross some PDFs print in a ticked
# box (read as text): neither is part of a column header or a row label
_CHECKBOX_MARKS_IN_TEXT = (":selected:", ":unselected:")
_PRINTED_CROSS = "✕"
_RIGHT_TO_LEFT_LETTER = re.compile(r"[֐-ࣿיִ-﷿ﹰ-﻿]")


# ---- Geometry ----


@dataclass(frozen=True)
class Rectangle:
    """The upright rectangle around a polygon (Document Intelligence gives 4 corners as
    x1, y1, x2, y2, …; a slightly tilted scan makes them not quite square)."""

    left: float
    top: float
    right: float
    bottom: float

    @classmethod
    def around(cls, polygon: list[float]) -> "Rectangle":
        xs, ys = polygon[0::2], polygon[1::2]
        return cls(left=min(xs), top=min(ys), right=max(xs), bottom=max(ys))

    @property
    def height(self) -> float:
        return self.bottom - self.top

    def is_on_same_row_as(self, other: "Rectangle") -> bool:
        """They overlap vertically by at least half the shorter one's height. Half, because
        a box and its text are rarely the same height or exactly aligned, while the next row
        down doesn't overlap at all."""
        vertical_overlap = min(self.bottom, other.bottom) - max(self.top, other.top)
        return vertical_overlap >= 0.5 * min(self.height, other.height)

    def contains_center_of(self, other: "Rectangle") -> bool:
        center_x = (other.left + other.right) / 2
        center_y = (other.top + other.bottom) / 2
        return self.left <= center_x <= self.right and self.top <= center_y <= self.bottom

    def joined_with(self, other: "Rectangle") -> "Rectangle":
        """The smallest rectangle around both."""
        return Rectangle(
            left=min(self.left, other.left),
            top=min(self.top, other.top),
            right=max(self.right, other.right),
            bottom=max(self.bottom, other.bottom),
        )


@dataclass(frozen=True)
class ReadingDirection:
    is_right_to_left: bool

    @classmethod
    def of_text(cls, text: str) -> "ReadingDirection":
        """Right to left when most of the letters are Arabic or Hebrew."""
        letters = [character for character in text if character.isalpha()]
        right_to_left_letters = [
            letter for letter in letters if _RIGHT_TO_LEFT_LETTER.match(letter)
        ]
        return cls(is_right_to_left=len(right_to_left_letters) > len(letters) / 2)

    def reading_position(self, rectangle: Rectangle) -> float:
        """Smaller is read first: from the left edge, or from the right edge going left."""
        if self.is_right_to_left:
            return -rectangle.right
        return rectangle.left

    def gap_between(self, earlier: Rectangle, later: Rectangle) -> float:
        """The space between two rectangles in reading order (where `earlier` ends and
        `later` starts)."""
        if self.is_right_to_left:
            return earlier.left - later.right
        return later.left - earlier.right


# ---- One page ----


@dataclass(frozen=True)
class PageLine:
    """One of Document Intelligence's lines with its words (the SDK's line only has spans)."""

    polygon: list[float]
    words: list[DocumentWord]

    @property
    def text(self) -> str:
        return " ".join(word.content for word in self.words)

    @property
    def rectangle(self) -> Rectangle:
        return Rectangle.around(self.polygon)


@dataclass(frozen=True)
class PageCheckboxRow:
    """A row with checkboxes: its lines in reading order and its checkboxes, each linked to its
    option. Becomes a numbered CheckboxRow in document_text.py once its lines have numbers."""

    lines: list[PageLine]
    checkboxes: list[Checkbox]
    text_for_llm: str  # the row's words with each checkbox in its place: "[x] Yes [ ] No"


@dataclass(frozen=True)
class TableCellOption:
    """What a checkbox in a table cell stands for: its column's header, and its row's first
    cell (None when the box is itself in the first column)."""

    column_header: str
    row_label: str | None

    @property
    def option(self) -> str:
        if self.row_label:
            return f"{self.row_label}: {self.column_header}"
        return self.column_header


def read_page_layout(
    page: DocumentPage, tables: list[DocumentTable]
) -> list[PageLine | PageCheckboxRow]:
    """The page in reading order: Document Intelligence's lines, except that the lines of each
    row with checkboxes come together as one PageCheckboxRow, where the row's first line was."""
    lines = _read_lines_with_words(page)
    checkboxes = [mark for mark in page.selection_marks or [] if mark.polygon and mark.span]
    table_options = _find_table_cell_options(tables, checkboxes)

    row_by_first_line_index: dict[int, PageCheckboxRow] = {}
    rows_without_words: list[PageCheckboxRow] = []
    line_indexes_in_rows: set[int] = set()
    for row_checkboxes in _group_checkboxes_into_rows(checkboxes):
        row_area = Rectangle.around(row_checkboxes[0].polygon)
        for checkbox in row_checkboxes[1:]:
            row_area = row_area.joined_with(Rectangle.around(checkbox.polygon))

        row_line_indexes = []
        for index, line in enumerate(lines):
            if index not in line_indexes_in_rows and line.rectangle.is_on_same_row_as(row_area):
                row_line_indexes.append(index)
        line_indexes_in_rows.update(row_line_indexes)

        row_lines = [lines[index] for index in row_line_indexes]
        row = _build_checkbox_row(row_lines, row_checkboxes, table_options)
        if row_line_indexes:
            row_by_first_line_index[row_line_indexes[0]] = row
        else:
            rows_without_words.append(row)

    page_items: list[PageLine | PageCheckboxRow] = []
    for index, line in enumerate(lines):
        if index in row_by_first_line_index:
            page_items.append(row_by_first_line_index[index])
        elif index not in line_indexes_in_rows:
            page_items.append(line)
    return page_items + rows_without_words


def _read_lines_with_words(page: DocumentPage) -> list[PageLine]:
    """Each line with its words: the words whose offset falls inside one of the line's spans."""
    words = [word for word in page.words or [] if word.span and word.polygon]
    lines = []
    for line in page.lines or []:
        if not line.spans:
            continue
        lines.append(PageLine(polygon=list(line.polygon or []), words=_words_of(line, words)))
    return lines


def _words_of(line: DocumentLine, words: list[DocumentWord]) -> list[DocumentWord]:
    line_words = []
    for word in words:
        for span in line.spans:
            if span.offset <= word.span.offset < span.offset + span.length:
                line_words.append(word)
                break
    return line_words


def _group_checkboxes_into_rows(
    checkboxes: list[DocumentSelectionMark],
) -> list[list[DocumentSelectionMark]]:
    """From the top down: a checkbox at the same height as one already in the current row
    joins it; otherwise it starts the next row."""
    rows: list[list[DocumentSelectionMark]] = []
    for checkbox in sorted(checkboxes, key=lambda checkbox: Rectangle.around(checkbox.polygon).top):
        rectangle = Rectangle.around(checkbox.polygon)
        current_row = rows[-1] if rows else []
        if any(
            rectangle.is_on_same_row_as(Rectangle.around(other.polygon)) for other in current_row
        ):
            current_row.append(checkbox)
        else:
            rows.append([checkbox])
    return rows


def _find_table_cell_options(
    tables: list[DocumentTable], checkboxes: list[DocumentSelectionMark]
) -> dict[int, TableCellOption]:
    """For each checkbox in a table cell, by the checkbox's offset in the text: its column's
    header and its row's first cell. A checkbox in a column with no header gets nothing here
    (it's then linked by its row, like any other)."""
    options: dict[int, TableCellOption] = {}
    for table in tables:
        headers_by_column: dict[int, str] = {}
        labels_by_row: dict[int, str] = {}
        for cell in table.cells or []:
            text = _cell_text(cell.content)
            if not text:
                continue
            if cell.kind == DocumentTableCellKind.COLUMN_HEADER:
                headers_by_column[cell.column_index] = text
            elif cell.column_index == 0:
                labels_by_row[cell.row_index] = text

        for cell in table.cells or []:
            header = headers_by_column.get(cell.column_index)
            if header is None or cell.kind == DocumentTableCellKind.COLUMN_HEADER:
                continue
            for checkbox in checkboxes:
                if _is_inside_spans(checkbox.span.offset, cell.spans or []):
                    row_label = labels_by_row.get(cell.row_index) if cell.column_index else None
                    options[checkbox.span.offset] = TableCellOption(header, row_label)
    return options


def _cell_text(content: str | None) -> str:
    """A cell's words without checkbox marks or a printed cross."""
    words = (content or "").split()
    kept = [w for w in words if w not in _CHECKBOX_MARKS_IN_TEXT and w != _PRINTED_CROSS]
    return " ".join(kept)


def _is_inside_spans(offset: int, spans) -> bool:
    return any(span.offset <= offset < span.offset + span.length for span in spans)


# ---- One checkbox row ----


@dataclass(frozen=True)
class _RowPiece:
    """A piece of a row in reading order: the words between two checkboxes, or one checkbox."""

    rectangle: Rectangle
    text: str | None = None
    checkbox: DocumentSelectionMark | None = None


def _build_checkbox_row(
    lines: list[PageLine],
    checkboxes: list[DocumentSelectionMark],
    table_options: dict[int, TableCellOption],
) -> PageCheckboxRow:
    """Links each checkbox to its option (see the module's docstring, step 4), and writes the
    row as the LLM reads it."""
    direction = ReadingDirection.of_text(" ".join(line.text for line in lines))
    checkbox_heights = [Rectangle.around(checkbox.polygon).height for checkbox in checkboxes]
    max_gap = MAX_GAP_IN_CHECKBOX_HEIGHTS * sum(checkbox_heights) / len(checkbox_heights)
    pieces = _split_row_into_pieces(lines, checkboxes, direction)
    # The layout of the row: does each box follow its option, or come before it?
    box_follows_option = pieces[-1].checkbox is not None

    linked_checkboxes: list[Checkbox] = []
    text_parts: list[str] = []
    for index, piece in enumerate(pieces):
        if piece.checkbox is None:
            text_parts.append(piece.text)
            continue

        box_text = "[x]" if piece.checkbox.state == DocumentSelectionMarkState.SELECTED else "[ ]"
        table_option = table_options.get(piece.checkbox.span.offset)
        if table_option is not None:
            option = table_option.option
            text_parts.append(f"{box_text} ({table_option.column_header})")
        else:
            # The words right before the box, or right after it, as the row's layout says
            option_index = index - 1 if box_follows_option else index + 1
            option = None
            if 0 <= option_index < len(pieces) and pieces[option_index].text is not None:
                option_piece = pieces[option_index]
                earlier, later = (
                    (option_piece, piece) if box_follows_option else (piece, option_piece)
                )
                if direction.gap_between(earlier.rectangle, later.rectangle) <= max_gap:
                    option = option_piece.text
            if option is None:
                text_parts.append(f"{box_text} {UNCLEAR_OPTION_NOTE}")
            else:
                text_parts.append(box_text)

        linked_checkboxes.append(
            Checkbox(
                is_ticked=piece.checkbox.state == DocumentSelectionMarkState.SELECTED,
                option=option,
                polygon=list(piece.checkbox.polygon),
            )
        )

    if lines:
        lines = sorted(lines, key=lambda line: direction.reading_position(line.rectangle))
    else:
        # A row of only checkboxes: an empty line where the first one is, so the row still has
        # a line number and its checkboxes are kept
        lines = [PageLine(polygon=list(checkboxes[0].polygon), words=[])]
    return PageCheckboxRow(
        lines=lines, checkboxes=linked_checkboxes, text_for_llm=" ".join(text_parts)
    )


def _split_row_into_pieces(
    lines: list[PageLine],
    checkboxes: list[DocumentSelectionMark],
    direction: ReadingDirection,
) -> list[_RowPiece]:
    """The row's words and checkboxes in reading order, with the words between two checkboxes
    joined into one piece. A word whose center is inside a checkbox is the cross printed in it,
    not text: it's left out."""
    checkbox_rectangles = [Rectangle.around(checkbox.polygon) for checkbox in checkboxes]
    pieces = [
        _RowPiece(rectangle=rectangle, checkbox=checkbox)
        for rectangle, checkbox in zip(checkbox_rectangles, checkboxes, strict=True)
    ]
    for line in lines:
        for word in line.words:
            rectangle = Rectangle.around(word.polygon)
            is_printed_cross = any(box.contains_center_of(rectangle) for box in checkbox_rectangles)
            if not is_printed_cross:
                pieces.append(_RowPiece(rectangle=rectangle, text=word.content))
    pieces.sort(key=lambda piece: direction.reading_position(piece.rectangle))

    joined: list[_RowPiece] = []
    for piece in pieces:
        previous = joined[-1] if joined else None
        if piece.text is not None and previous is not None and previous.text is not None:
            joined[-1] = _RowPiece(
                rectangle=previous.rectangle.joined_with(piece.rectangle),
                text=f"{previous.text} {piece.text}",
            )
        else:
            joined.append(piece)
    return joined
