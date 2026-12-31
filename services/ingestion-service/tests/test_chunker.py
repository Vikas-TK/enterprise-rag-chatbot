import json

import pytest

from app.chunking.chunker import (
    ChunkMetadata,
    DocumentChunk,
    chunk_document_pages,
    estimate_tokens,
    recursive_split_text,
)
from app.parsers.text_cleaner import ExtractedPage


def test_long_single_page_splits_within_ceiling_and_retains_overlap() -> None:
    words = [f"term{i:04d}" for i in range(1, 1301)]
    long_text = " ".join(words)
    assert estimate_tokens(long_text) > 1200

    chunks = recursive_split_text(long_text, chunk_size=500, chunk_overlap=75)

    assert len(chunks) >= 3
    for chunk in chunks:
        assert 0 < estimate_tokens(chunk) <= 500

    for prev_chunk, next_chunk in zip(chunks, chunks[1:], strict=False):
        prev_tail = prev_chunk.split()[-75:]
        next_words = next_chunk.split()
        overlap_count = sum(1 for w in prev_tail if w in next_words[:90])
        assert overlap_count >= 50


def test_multipage_chunking_preserves_exact_page_no_and_sequential_index() -> None:
    pages = [
        ExtractedPage(page_no=1, text="Page one policy details. " + "alpha " * 20),
        ExtractedPage(page_no=2, text="   \n\n  "),
        ExtractedPage(page_no=3, text="Page three finance rules. " + "beta " * 600),
    ]

    chunks = chunk_document_pages(
        pages,
        doc_name="finance_manual.pdf",
        department="finance",
        access_role="finance",
        chunk_size=500,
        chunk_overlap=75,
    )

    assert len(chunks) >= 3
    assert chunks[0].metadata.page_no == 1
    assert all(c.metadata.page_no == 3 for c in chunks[1:])
    assert [c.metadata.chunk_index for c in chunks] == list(range(len(chunks)))


def test_chunk_metadata_and_json_serialization() -> None:
    pages = [ExtractedPage(page_no=4, text="HR leave policy applies to full-time staff.")]

    chunks = chunk_document_pages(
        pages,
        doc_name="hr_handbook.pdf",
        department="human_resources",
        access_role="hr",
    )

    assert len(chunks) == 1
    chunk = chunks[0]
    assert isinstance(chunk, DocumentChunk)
    assert isinstance(chunk.metadata, ChunkMetadata)
    assert chunk.metadata.doc_name == "hr_handbook.pdf"
    assert chunk.metadata.page_no == 4
    assert chunk.metadata.department == "human_resources"
    assert chunk.metadata.access_role == "hr"
    assert chunk.metadata.chunk_index == 0
    assert chunk.token_count == estimate_tokens(chunk.content)

    serialized = chunk.to_dict()
    assert serialized == chunk.model_dump(mode="json")
    assert serialized["metadata"] == {
        "doc_name": "hr_handbook.pdf",
        "page_no": 4,
        "department": "human_resources",
        "access_role": "hr",
        "chunk_index": 0,
    }
    json.dumps(serialized)


def test_invalid_chunk_overlap_and_access_role_raise_value_error() -> None:
    with pytest.raises(ValueError, match="chunk_overlap"):
        recursive_split_text("Some sample text", chunk_size=500, chunk_overlap=500)

    with pytest.raises(ValueError, match="chunk_overlap"):
        recursive_split_text("Some sample text", chunk_size=500, chunk_overlap=600)

    with pytest.raises(ValueError, match="chunk_overlap"):
        recursive_split_text("Some sample text", chunk_size=500, chunk_overlap=-1)

    with pytest.raises(ValueError, match="chunk_size"):
        recursive_split_text("Some sample text", chunk_size=0, chunk_overlap=0)

    with pytest.raises(ValueError, match="access_role"):
        chunk_document_pages(
            [ExtractedPage(page_no=1, text="Policy text.")],
            doc_name="policy.pdf",
            department="it",
            access_role="contractor",
        )


def test_empty_and_whitespace_pages_return_zero_chunks() -> None:
    assert recursive_split_text("   \n\t  ") == []

    pages = [
        ExtractedPage(page_no=1, text=""),
        ExtractedPage(page_no=2, text="   \n\t  "),
    ]
    chunks = chunk_document_pages(
        pages,
        doc_name="blank.pdf",
        department="general",
        access_role="employee",
    )
    assert chunks == []
