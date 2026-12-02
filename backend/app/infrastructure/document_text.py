"""A document's text as Document Intelligence read it: the text in reading order, where each page
starts and ends in it, and its numbered lines (each with its page and place on the page).

The LLM reads the text with numbered lines (format_numbered_text) and points to the lines that
support what it says; code then copies those lines as the evidence (get_evidence). So a quote is
always the document's exact text, in any language, with its page(s) known from where the lines
are: nothing is searched for.

Plain code: no Azure here (infrastructure/document_reader.py reads the document).
"""

from dataclasses import dataclass, field


@dataclass(frozen=True)
class PageSpan:
    number: int  # 1-based, as printed
    start: int  # offset of the page's first character in DocumentText.content
    end: int  # offset just after its last character
    # The page's size, in which the lines' polygons are given (inches for PDFs, pixels for images)
    width: float | None = None
    height: float | None = None
    unit: str | None = None


@dataclass(frozen=True)
class TextLine:
    """One line as Document Intelligence read it on the page."""

    number: int  # 1, 2, 3… in reading order: how the LLM refers to it
    start: int  # offset of its first character in DocumentText.content
    end: int  # offset just after its last character
    page: int
    polygon: list[float] = field(default_factory=list)  # its place on the page: x1, y1, x2, y2…


@dataclass(frozen=True)
class DocumentEvidence:
    """The evidence for something the LLM found: the exact text of the lines it points to, and
    the page(s) they're on."""

    quote: str
    first_page: int | None
    last_page: int | None


@dataclass(frozen=True)
class DocumentText:
    content: str
    pages: list[PageSpan]
    lines: list[TextLine] = field(default_factory=list)  # in reading order, numbered from 1

    def format_numbered_text(self) -> str:
        """What the LLM reads: each line as "[12] text", with a "[page N]" line where each page
        starts, so it can point to lines and still tell which page it's on."""
        parts, page = [], None
        for line in self.lines:
            if line.page != page:
                page = line.page
                parts.append(f"[page {page}]")
            parts.append(f"[{line.number}] {self._get_line_text(line)}")
        return "\n".join(parts)

    def get_evidence(self, first: int, last: int, max_lines: int) -> DocumentEvidence | None:
        """The exact text of lines `first` to `last` (as one passage) and their pages, or None
        when a number doesn't exist, `first` comes after `last`, or there are more than
        `max_lines` lines (evidence must point at what states it, not a whole section)."""
        if not 1 <= first <= last <= len(self.lines) or last - first + 1 > max_lines:
            return None
        quoted = self.lines[first - 1 : last]
        return DocumentEvidence(
            quote=" ".join(self._get_line_text(line) for line in quoted),
            first_page=quoted[0].page,
            last_page=quoted[-1].page,
        )

    def _get_line_text(self, line: TextLine) -> str:
        # Extra spaces (e.g. the padding after a checkbox mark) don't count
        return " ".join(self.content[line.start : line.end].split())
