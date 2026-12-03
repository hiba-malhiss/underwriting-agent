"""A document as the LLM reads it: Document Intelligence's lines, numbered across the document,
and the evidence for a line range.

The LLM reads the numbered text (format_numbered_text) and points to the lines that support
what it says; code then copies those lines as the evidence (get_evidence). So a quote is always
the document's exact text, in any language, with its page(s) known from where the lines are:
nothing is searched for.

Checkboxes are kept apart from the text. A line's text is only the words Document Intelligence
read in it, unchanged. The checkboxes of a form row, each linked to its option by its place on
the page (infrastructure/page_layout.py), are kept in a CheckboxRow: the LLM reads the row with
its checkboxes in place, and the evidence gives the checkboxes next to the quote, never mixed
into it.

Plain code: no Azure here (infrastructure/document_reader.py reads the document).
"""

from dataclasses import dataclass, field


@dataclass(frozen=True)
class PageSize:
    """A page's size, in which its polygons are given (inches for PDFs, pixels for images)."""

    number: int  # 1-based, as printed
    width: float | None = None
    height: float | None = None
    unit: str | None = None


@dataclass(frozen=True)
class TextLine:
    """One line as Document Intelligence read it on the page."""

    number: int  # 1, 2, 3… in reading order: how the LLM refers to it
    text: str  # its words as Document Intelligence read them (no checkboxes)
    page: int
    polygon: list[float] = field(default_factory=list)  # its place on the page: x1, y1, x2, y2…


@dataclass(frozen=True)
class Checkbox:
    """A checkbox on a form, linked to its option by its place on the page."""

    is_ticked: bool
    option: str | None  # the text it stands for; None when that isn't clear (never guessed)
    polygon: list[float] = field(default_factory=list)  # its place on the page


@dataclass(frozen=True)
class CheckboxRow:
    """A form row with checkboxes: lines `first_line` to `last_line` (one after another, in the
    row's reading order) and its checkboxes."""

    first_line: int
    last_line: int
    checkboxes: list[Checkbox]
    text_for_llm: str  # the row's words with each checkbox in its place: "[x] Yes [ ] No"


@dataclass(frozen=True)
class DocumentEvidence:
    """The evidence for something the LLM found: the exact text of the lines it points to, the
    page(s) they're on, and the checkboxes of the form rows among them (apart from the text)."""

    quote: str
    first_page: int | None
    last_page: int | None
    checkboxes: list[Checkbox] = field(default_factory=list)


@dataclass(frozen=True)
class DocumentText:
    pages: list[PageSize]
    lines: list[TextLine] = field(default_factory=list)  # in reading order, numbered from 1
    checkbox_rows: list[CheckboxRow] = field(default_factory=list)

    def format_numbered_text(self) -> str:
        """What the LLM reads: each line as "[12] text", and each form row with checkboxes as
        one entry with its line numbers ("[3–5] question [x] option [ ] option"), with a
        "[page N]" line where each page starts, so it can point to lines and still tell which
        page it's on."""
        rows_by_first_line = {row.first_line: row for row in self.checkbox_rows}
        parts: list[str] = []
        current_page = None
        line_number = 1
        while line_number <= len(self.lines):
            line = self.lines[line_number - 1]
            if line.page != current_page:
                current_page = line.page
                parts.append(f"[page {current_page}]")

            row = rows_by_first_line.get(line_number)
            if row is None:
                parts.append(f"[{line_number}] {line.text}")
                line_number += 1
            elif row.first_line == row.last_line:
                parts.append(f"[{line_number}] {row.text_for_llm}")
                line_number += 1
            else:
                parts.append(f"[{row.first_line}–{row.last_line}] {row.text_for_llm}")
                line_number = row.last_line + 1
        return "\n".join(parts)

    def get_evidence(self, first: int, last: int, max_lines: int) -> DocumentEvidence | None:
        """The exact text of lines `first` to `last` (as one passage), their pages and their
        checkboxes, or None when a number doesn't exist, `first` comes after `last`, or there
        are more than `max_lines` lines (evidence must point at what states it, not a whole
        section)."""
        is_in_document = 1 <= first <= last <= len(self.lines)
        if not is_in_document or last - first + 1 > max_lines:
            return None
        quoted_lines = self.lines[first - 1 : last]

        # All the checkboxes of every row these lines touch, so a ticked box is never seen
        # without the other options of its row
        checkboxes: list[Checkbox] = []
        for row in self.checkbox_rows:
            if row.first_line <= last and row.last_line >= first:
                checkboxes.extend(row.checkboxes)

        return DocumentEvidence(
            quote=" ".join(line.text for line in quoted_lines if line.text),
            first_page=quoted_lines[0].page,
            last_page=quoted_lines[-1].page,
            checkboxes=checkboxes,
        )
