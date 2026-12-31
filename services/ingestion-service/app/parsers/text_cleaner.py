import math
import re
from collections import Counter

from pydantic import BaseModel, ConfigDict, Field

_HORIZONTAL_SPACE_RE = re.compile(r"[ \t]+")
_HYPHEN_LINEBREAK_RE = re.compile(r"(.)-\n(.)")
_EXCESS_BLANK_LINES_RE = re.compile(r"\n{3,}")

_PAGE_WORD_RE = re.compile(r"\bpage\s+\d+(?:\s*(?:of|/)\s*\d+)?\b", re.IGNORECASE)
_PAGE_ABBR_RE = re.compile(r"\bp\.?\s*\d+\b", re.IGNORECASE)
_PURE_PAGE_NUM_RE = re.compile(r"^\s*[-|•·]?\s*\d{1,4}\s*[-|•·]?\s*$")
_TRAILING_PAGE_NUM_RE = re.compile(r"(?:\s*[-|•·]\s*)\d{1,4}(?:\s*(?:of|/)\s*\d{1,4})?\s*$")


class ExtractedPage(BaseModel):
    """Extracted text for a single PDF page with its exact 1-based page number."""

    model_config = ConfigDict(frozen=True)

    page_no: int = Field(ge=1)
    text: str


def _is_allowed_char(ch: str) -> bool:
    """Keep printable characters along with newline and tab."""
    if ch in ("\n", "\t"):
        return True
    code = ord(ch)
    if code < 32 or code == 127 or (128 <= code <= 159):
        return False
    return True


def _rejoin_hyphen_match(match: re.Match[str]) -> str:
    left, right = match.group(1), match.group(2)
    if left.isalpha() and right.isalpha():
        return f"{left}{right}"
    return match.group(0)


def normalize_whitespace(text: str) -> str:
    """Normalize PDF text whitespace while preserving paragraph boundaries.

    - Normalizes CRLF/CR line endings to LF.
    - Strips null bytes and non-printable control characters (preserving ``\\n`` and ``\\t``).
    - Collapses horizontal spaces/tabs per line and trims line edges.
    - Rejoins hyphenated line breaks when both sides are alphabetic characters.
    - Collapses 3+ consecutive newlines down to ``\\n\\n``.
    """
    if not text:
        return ""

    unix_lines = text.replace("\r\n", "\n").replace("\r", "\n")
    printable = "".join(ch for ch in unix_lines if _is_allowed_char(ch))
    cleaned_lines = [_HORIZONTAL_SPACE_RE.sub(" ", line).strip() for line in printable.split("\n")]
    joined = "\n".join(cleaned_lines)
    dehyphenated = _HYPHEN_LINEBREAK_RE.sub(_rejoin_hyphen_match, joined)
    collapsed = _EXCESS_BLANK_LINES_RE.sub("\n\n", dehyphenated)
    return collapsed.strip()


def _normalize_header_footer_candidate(line: str) -> str:
    """Normalize a candidate header/footer line for cross-page frequency comparison."""
    cleaned = _HORIZONTAL_SPACE_RE.sub(" ", line.strip().lower())
    if _PURE_PAGE_NUM_RE.match(cleaned):
        return "<page_num>"

    normalized = _PAGE_WORD_RE.sub("<page_num>", cleaned)
    normalized = _PAGE_ABBR_RE.sub("<page_num>", normalized)
    normalized = _TRAILING_PAGE_NUM_RE.sub(" <page_num>", normalized)
    normalized = _HORIZONTAL_SPACE_RE.sub(" ", normalized).strip(" -|•·:")
    return normalized


def remove_repeated_headers_footers(
    pages: list[ExtractedPage],
    min_pages_ratio: float = 0.6,
) -> list[ExtractedPage]:
    """Strip repeated running headers and footers across multi-page documents.

    Inspects the first and last non-empty lines on each page when there are at least
    3 pages. Any normalized candidate appearing on at least ``min_pages_ratio`` of pages
    is removed from matching pages while preserving every page's exact 1-based ``page_no``.
    """
    if not 0 < min_pages_ratio <= 1.0:
        raise ValueError("min_pages_ratio must be in (0, 1.0]")

    if len(pages) < 3:
        return [ExtractedPage(page_no=page.page_no, text=page.text) for page in pages]

    header_counts: Counter[str] = Counter()
    footer_counts: Counter[str] = Counter()
    page_lines: list[tuple[ExtractedPage, list[str], str | None, str | None]] = []

    for page in pages:
        lines = page.text.splitlines()
        non_empty_indices = [idx for idx, line in enumerate(lines) if line.strip()]

        first_norm: str | None = None
        last_norm: str | None = None

        if non_empty_indices:
            first_norm = _normalize_header_footer_candidate(lines[non_empty_indices[0]])
            if first_norm:
                header_counts[first_norm] += 1

            if len(non_empty_indices) >= 2:
                last_norm = _normalize_header_footer_candidate(lines[non_empty_indices[-1]])
                if last_norm:
                    footer_counts[last_norm] += 1

        page_lines.append((page, lines, first_norm, last_norm))

    threshold = math.ceil(len(pages) * min_pages_ratio)
    repeated_headers = {cand for cand, count in header_counts.items() if count >= threshold}
    repeated_footers = {cand for cand, count in footer_counts.items() if count >= threshold}

    cleaned_pages: list[ExtractedPage] = []
    for page, lines, first_norm, last_norm in page_lines:
        updated_lines = list(lines)

        if first_norm in repeated_headers:
            for idx, line in enumerate(updated_lines):
                if line.strip():
                    updated_lines.pop(idx)
                    break

        if last_norm in repeated_footers:
            for idx in range(len(updated_lines) - 1, -1, -1):
                if updated_lines[idx].strip():
                    updated_lines.pop(idx)
                    break

        cleaned_text = _EXCESS_BLANK_LINES_RE.sub("\n\n", "\n".join(updated_lines)).strip()
        cleaned_pages.append(ExtractedPage(page_no=page.page_no, text=cleaned_text))

    return cleaned_pages
