from unittest.mock import MagicMock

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


def test_extract_multipage_pdf_strips_repeated_headers_and_footers() -> None:
    pdf_bytes = _build_pdf_bytes(
        [
            "Acme Corp Handbook\nSection 1: Overview.\nPage 1 of 4",
            "Acme Corp Handbook\nSection 2: Benefits.\nPage 2 of 4",
            "Acme Corp Handbook\nSection 3: Tax Rules.\nPage 3 of 4",
            "Acme Corp Handbook\nSection 4: Travel.\nPage 4 of 4",
        ]
    )

    result = extract_pages_from_bytes(pdf_bytes)

    assert result.page_count == 4
    assert [p.page_no for p in result.pages] == [1, 2, 3, 4]
    assert result.pages[0].text == "Section 1: Overview."
    assert result.pages[1].text == "Section 2: Benefits."
    assert result.pages[2].text == "Section 3: Tax Rules."
    assert result.pages[3].text == "Section 4: Travel."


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
    with pytest.raises(PDFExtractionError, match="empty") as exc_info:
        extract_pages_from_bytes(b"")
    assert exc_info.value.error_code == "EMPTY_FILE"


def test_corrupt_and_truncated_bytes_raise_pdf_extraction_error() -> None:
    with pytest.raises(PDFExtractionError) as non_pdf_exc:
        extract_pages_from_bytes(b"not a pdf")
    assert non_pdf_exc.value.error_code == "CORRUPT_PDF"

    valid_pdf = _build_pdf_bytes(["Some content"])
    truncated_pdf = valid_pdf[:25]
    with pytest.raises(PDFExtractionError) as truncated_exc:
        extract_pages_from_bytes(truncated_pdf)
    assert truncated_exc.value.error_code == "CORRUPT_PDF"


def test_encrypted_pdf_raises_pdf_extraction_error() -> None:
    encrypted_bytes = _build_pdf_bytes(["Confidential text"], encrypt=True)

    with pytest.raises(PDFExtractionError, match="Encrypted") as exc_info:
        extract_pages_from_bytes(encrypted_bytes)
    assert exc_info.value.error_code == "ENCRYPTED_PDF"


def test_page_read_exception_wrapped_in_pdf_extraction_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bad_page = MagicMock()
    bad_page.get_text.side_effect = RuntimeError("broken content stream")
    fake_doc = MagicMock()
    fake_doc.is_encrypted = False
    fake_doc.page_count = 1
    fake_doc.__iter__.return_value = iter([bad_page])

    monkeypatch.setattr("app.parsers.pdf_parser.fitz.open", lambda **kwargs: fake_doc)

    with pytest.raises(PDFExtractionError, match="page 1") as exc_info:
        extract_pages_from_bytes(b"%PDF-1.4\nfake")

    assert exc_info.value.error_code == "PAGE_READ_ERROR"
    fake_doc.close.assert_called_once()
