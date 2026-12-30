import fitz
import pytest

from app.parsers.pdf_parser import PDFExtractionError, extract_pages_from_bytes


def _build_pdf_bytes(page_texts: list[str | None], *, encrypt: bool = False) -> bytes:
    """Create an in-memory PDF document using PyMuPDF for unit tests."""
    doc = fitz.open()
    try:
        for text in page_texts:
            page = doc.new_page()
            if text is not None:
                page.insert_text((72, 72), text)
        if encrypt:
            return doc.tobytes(
                encryption=fitz.PDF_ENCRYPT_AES_256,
                user_pw="secret-user",
                owner_pw="secret-owner",
            )
        return doc.tobytes()
    finally:
        doc.close()


def test_extract_multipage_pdf_preserves_exact_page_numbers() -> None:
    pdf_bytes = _build_pdf_bytes(
        [
            "Page one policy overview.\n\n\n\nSecond paragraph.",
            "Page two tax withholding rules.",
            "Page three approval matrix.",
        ]
    )

    result = extract_pages_from_bytes(pdf_bytes)

    assert result.page_count == 3
    assert [p.page_no for p in result.pages] == [1, 2, 3]
    assert "Page one policy overview." in result.pages[0].text
    assert "\n\n\n" not in result.pages[0].text
    assert result.pages[1].text == "Page two tax withholding rules."
    assert result.pages[2].text == "Page three approval matrix."


def test_blank_middle_page_does_not_shift_subsequent_page_numbers() -> None:
    pdf_bytes = _build_pdf_bytes(
        [
            "Introduction on page 1.",
            None,
            "Appendix on page 3.",
        ]
    )

    result = extract_pages_from_bytes(pdf_bytes)

    assert result.page_count == 3
    assert len(result.pages) == 2
    assert result.pages[0].page_no == 1
    assert result.pages[0].text == "Introduction on page 1."
    assert result.pages[1].page_no == 3
    assert result.pages[1].text == "Appendix on page 3."


def test_empty_bytes_raises_pdf_extraction_error() -> None:
    with pytest.raises(PDFExtractionError, match="empty"):
        extract_pages_from_bytes(b"")


def test_corrupt_bytes_raises_pdf_extraction_error() -> None:
    with pytest.raises(PDFExtractionError):
        extract_pages_from_bytes(b"not a pdf")


def test_encrypted_pdf_raises_pdf_extraction_error() -> None:
    encrypted_bytes = _build_pdf_bytes(["Confidential text"], encrypt=True)

    with pytest.raises(PDFExtractionError, match="Encrypted"):
        extract_pages_from_bytes(encrypted_bytes)
