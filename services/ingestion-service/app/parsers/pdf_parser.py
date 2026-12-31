import fitz
from pydantic import BaseModel, ConfigDict, Field

from app.parsers.text_cleaner import (
    ExtractedPage,
    normalize_whitespace,
    remove_repeated_headers_footers,
)

_PDF_MAGIC_BYTES = b"%PDF-"


class PDFExtractionError(Exception):
    """Raised when a PDF is empty, corrupt, unreadable, or password-protected."""

    def __init__(
        self,
        message: str,
        *,
        error_code: str = "CORRUPT_PDF",
        reason: str | None = None,
    ) -> None:
        self.error_code = error_code
        self.reason = reason or message
        super().__init__(message)


class ExtractedDocument(BaseModel):
    """Structured extraction result containing physical page count and cleaned pages."""

    model_config = ConfigDict(frozen=True)

    page_count: int = Field(ge=0)
    pages: list[ExtractedPage]


def extract_pages_from_bytes(pdf_bytes: bytes) -> ExtractedDocument:
    """Extract and clean text per page from raw PDF bytes with exact 1-based page numbers.

    Behavior for blank/image-only pages:
        Pages whose normalized extracted text is empty (or become empty after repeated
        header/footer removal) are omitted from ``pages`` so downstream chunkers do not
        index empty chunks, while ``page_no`` for every subsequent page strictly retains
        its original 1-based physical PDF page number and ``page_count`` records the
        total physical page count of the PDF.
    """
    if not pdf_bytes:
        raise PDFExtractionError(
            "PDF payload is empty",
            error_code="EMPTY_FILE",
            reason="Uploaded PDF byte stream is empty.",
        )

    if not pdf_bytes.startswith(_PDF_MAGIC_BYTES):
        raise PDFExtractionError(
            "Invalid PDF header: missing %PDF- signature",
            error_code="CORRUPT_PDF",
            reason="File does not begin with the %PDF- magic header.",
        )

    doc: fitz.Document | None = None
    try:
        doc = fitz.open(stream=pdf_bytes, filetype="pdf")
        if doc.is_encrypted:
            raise PDFExtractionError(
                "Encrypted PDFs are not supported",
                error_code="ENCRYPTED_PDF",
                reason="Password-protected or encrypted PDF documents cannot be parsed.",
            )

        page_count = doc.page_count
        if page_count == 0:
            raise PDFExtractionError(
                "PDF contains no pages",
                error_code="CORRUPT_PDF",
                reason="PDF document reported zero pages.",
            )

        raw_pages: list[ExtractedPage] = []
        for page_no, page in enumerate(doc, start=1):
            try:
                raw_text = page.get_text("text")
            except Exception as exc:
                raise PDFExtractionError(
                    f"Failed to read text from page {page_no}: {exc}",
                    error_code="PAGE_READ_ERROR",
                    reason=str(exc),
                ) from exc

            cleaned_text = normalize_whitespace(raw_text)
            if not cleaned_text:
                continue
            raw_pages.append(ExtractedPage(page_no=page_no, text=cleaned_text))

        deduped_pages = remove_repeated_headers_footers(raw_pages)
        final_pages: list[ExtractedPage] = []
        for page in deduped_pages:
            final_text = normalize_whitespace(page.text)
            if not final_text:
                continue
            final_pages.append(ExtractedPage(page_no=page.page_no, text=final_text))

        return ExtractedDocument(page_count=page_count, pages=final_pages)
    except PDFExtractionError:
        raise
    except (fitz.FileDataError, RuntimeError, ValueError, OSError) as exc:
        raise PDFExtractionError(
            f"Failed to parse PDF document: {exc}",
            error_code="CORRUPT_PDF",
            reason=str(exc),
        ) from exc
    finally:
        if doc is not None:
            doc.close()
