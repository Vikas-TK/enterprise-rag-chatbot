import re

import fitz
from pydantic import BaseModel, ConfigDict, Field

_EXCESS_BLANK_LINES_RE = re.compile(r"\n{3,}")


class PDFExtractionError(Exception):
    """Raised when a PDF is empty, corrupt, unreadable, or password-protected."""


class ExtractedPage(BaseModel):
    """Extracted text for a single PDF page with its exact 1-based page number."""

    model_config = ConfigDict(frozen=True)

    page_no: int = Field(ge=1)
    text: str


class ExtractedDocument(BaseModel):
    """Structured extraction result containing physical page count and non-empty pages."""

    model_config = ConfigDict(frozen=True)

    page_count: int = Field(ge=0)
    pages: list[ExtractedPage]


def _normalize_page_text(raw_text: str) -> str:
    """Strip trailing line whitespace and collapse excessive blank lines safely."""
    normalized = raw_text.replace("\r\n", "\n").replace("\r", "\n")
    lines = [line.rstrip() for line in normalized.split("\n")]
    joined = "\n".join(lines)
    collapsed = _EXCESS_BLANK_LINES_RE.sub("\n\n", joined)
    return collapsed.strip()


def extract_pages_from_bytes(pdf_bytes: bytes) -> ExtractedDocument:
    """Extract text per page from raw PDF bytes while preserving 1-based page numbers.

    Behavior for blank/image-only pages:
        Pages whose normalized extracted text is empty are omitted from ``pages`` so
        downstream chunkers do not index empty chunks, while ``page_no`` for every
        subsequent page strictly retains its original 1-based physical PDF page number
        and ``page_count`` records the total physical page count of the PDF.
    """
    if not pdf_bytes:
        raise PDFExtractionError("PDF payload is empty")

    doc: fitz.Document | None = None
    try:
        doc = fitz.open(stream=pdf_bytes, filetype="pdf")
        if doc.is_encrypted:
            raise PDFExtractionError("Encrypted PDFs are not supported")

        page_count = doc.page_count
        if page_count == 0:
            raise PDFExtractionError("PDF contains no pages")

        pages: list[ExtractedPage] = []
        for page_no, page in enumerate(doc, start=1):
            text = _normalize_page_text(page.get_text("text"))
            if not text:
                continue
            pages.append(ExtractedPage(page_no=page_no, text=text))

        return ExtractedDocument(page_count=page_count, pages=pages)
    except PDFExtractionError:
        raise
    except (fitz.FileDataError, RuntimeError, ValueError) as exc:
        raise PDFExtractionError(f"Failed to parse PDF document: {exc}") from exc
    finally:
        if doc is not None:
            doc.close()
