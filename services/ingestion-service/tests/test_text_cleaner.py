from app.parsers.text_cleaner import (
    ExtractedPage,
    normalize_whitespace,
    remove_repeated_headers_footers,
)


def test_normalize_whitespace_removes_control_chars_and_collapses_spacing() -> None:
    raw = "Header\x00\x07\x1b   line\t\twith   spaces\r\n\r\n\r\n  Second\x7f line  \rThird line"
    cleaned = normalize_whitespace(raw)

    assert "\x00" not in cleaned
    assert "\x07" not in cleaned
    assert "\x1b" not in cleaned
    assert "\x7f" not in cleaned
    assert "\r" not in cleaned
    assert "\n\n\n" not in cleaned
    assert cleaned == "Header line with spaces\n\nSecond line\nThird line"


def test_normalize_whitespace_rejoins_only_alphabetic_hyphenated_line_breaks() -> None:
    raw = "Enter-\n  prise guidelines cover fiscal year 2025-\n2026 and well-\nknown terms."
    cleaned = normalize_whitespace(raw)

    assert "Enterprise guidelines" in cleaned
    assert "2025-\n2026" in cleaned
    assert "wellknown terms." in cleaned


def test_remove_repeated_headers_and_footers_across_four_pages() -> None:
    pages = [
        ExtractedPage(
            page_no=1,
            text="ACME CORP INTERNAL POLICY\nEmployee onboarding rules.\nPage 1 of 4",
        ),
        ExtractedPage(
            page_no=2,
            text="ACME CORP INTERNAL POLICY\nLeave and PTO policy.\nPage 2 of 4",
        ),
        ExtractedPage(
            page_no=3,
            text="ACME CORP INTERNAL POLICY\nExpense reimbursement rules.\nPage 3 of 4",
        ),
        ExtractedPage(
            page_no=4,
            text="ACME CORP INTERNAL POLICY\nCode of conduct.\nPage 4 of 4",
        ),
    ]

    cleaned = remove_repeated_headers_footers(pages)

    assert [p.page_no for p in cleaned] == [1, 2, 3, 4]
    assert cleaned[0].text == "Employee onboarding rules."
    assert cleaned[1].text == "Leave and PTO policy."
    assert cleaned[2].text == "Expense reimbursement rules."
    assert cleaned[3].text == "Code of conduct."


def test_remove_repeated_headers_preserves_page_no_when_page_becomes_empty() -> None:
    pages = [
        ExtractedPage(page_no=1, text="Running Header\nBody one\nFooter"),
        ExtractedPage(page_no=2, text="Running Header\nFooter"),
        ExtractedPage(page_no=3, text="Running Header\nBody three\nFooter"),
    ]

    cleaned = remove_repeated_headers_footers(pages)

    assert [p.page_no for p in cleaned] == [1, 2, 3]
    assert cleaned[0].text == "Body one"
    assert cleaned[1].text == ""
    assert cleaned[2].text == "Body three"


def test_remove_repeated_headers_skips_short_documents_and_unique_lines() -> None:
    two_pages = [
        ExtractedPage(page_no=1, text="Same Header\nPage one body\nSame Footer"),
        ExtractedPage(page_no=2, text="Same Header\nPage two body\nSame Footer"),
    ]
    assert remove_repeated_headers_footers(two_pages) == two_pages

    unique_four_pages = [
        ExtractedPage(page_no=1, text="1. Introduction\nUnique line A\nEnd of section 1"),
        ExtractedPage(page_no=2, text="2. Scope\nUnique line B\nEnd of section 2"),
        ExtractedPage(page_no=3, text="3. Policy\nUnique line C\nEnd of section 3"),
        ExtractedPage(page_no=4, text="4. Appendix\nUnique line D\nEnd of section 4"),
    ]
    assert remove_repeated_headers_footers(unique_four_pages) == unique_four_pages
