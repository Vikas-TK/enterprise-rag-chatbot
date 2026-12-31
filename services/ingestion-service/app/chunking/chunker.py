import math
import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.parsers.text_cleaner import ExtractedPage

AllowedRole = Literal["admin", "employee", "hr", "finance"]
ALLOWED_ROLES: frozenset[str] = frozenset({"admin", "employee", "hr", "finance"})
PRIORITIZED_SEPARATORS: tuple[str, ...] = ("\n\n", "\n", ". ", " ", "")

_TOKEN_RE = re.compile(r"\w+|[^\w\s]")


class ChunkMetadata(BaseModel):
    """RBAC and source-citation metadata attached to each document chunk."""

    model_config = ConfigDict(frozen=True)

    doc_name: str = Field(min_length=1)
    page_no: int = Field(ge=1)
    department: str = Field(min_length=1)
    access_role: AllowedRole
    chunk_index: int = Field(ge=0)


class DocumentChunk(BaseModel):
    """A single chunk of document text with token count and citation/RBAC metadata."""

    model_config = ConfigDict(frozen=True)

    content: str = Field(min_length=1)
    token_count: int = Field(ge=1)
    metadata: ChunkMetadata

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serializable representation of the chunk."""
        return self.model_dump(mode="json")


def estimate_tokens(text: str) -> int:
    """Deterministically estimate token count without heavy external tokenizers."""
    if not text or not text.strip():
        return 0

    total = 0
    for token in _TOKEN_RE.findall(text):
        if len(token) > 16:
            total += math.ceil(len(token) / 4)
        else:
            total += 1
    return max(1, total)


def _split_keeping_period(text: str, sep: str) -> list[str]:
    """Split text on separator while keeping sentence-ending periods attached."""
    raw_parts = text.split(sep)
    if sep != ". ":
        return [part for part in raw_parts if part.strip()]

    parts: list[str] = []
    last_idx = len(raw_parts) - 1
    for idx, part in enumerate(raw_parts):
        cleaned = part.strip()
        if not cleaned:
            continue
        if idx < last_idx and not cleaned.endswith("."):
            cleaned = f"{cleaned}."
        parts.append(cleaned)
    return parts


def _split_by_characters(text: str, chunk_size: int) -> list[str]:
    """Split an indivisible string into character slices fitting within chunk_size."""
    slices: list[str] = []
    start = 0
    length = len(text)
    max_chars = max(1, chunk_size * 4)

    while start < length:
        end = min(length, start + max_chars)
        candidate = text[start:end]
        while end > start + 1 and estimate_tokens(candidate) > chunk_size:
            end = start + max(1, (end - start) // 2)
            candidate = text[start:end]
        if candidate.strip():
            slices.append(candidate)
        start = end

    return slices


def _split_into_segments(
    text: str,
    max_tokens: int,
    separators: tuple[str, ...],
) -> list[tuple[str, str]]:
    """Recursively split text into (segment, joiner) pairs each <= max_tokens."""
    stripped = text.strip()
    if not stripped:
        return []

    if estimate_tokens(stripped) <= max_tokens:
        return [(stripped, " ")]

    for idx, sep in enumerate(separators):
        if sep == "":
            return [(piece, "") for piece in _split_by_characters(stripped, max_tokens)]

        if sep not in stripped:
            continue

        joiner = " " if sep == ". " else sep
        parts = _split_keeping_period(stripped, sep)
        if len(parts) <= 1:
            continue

        result: list[tuple[str, str]] = []
        remaining_seps = separators[idx + 1 :]
        for part in parts:
            part_stripped = part.strip()
            if not part_stripped:
                continue
            if estimate_tokens(part_stripped) <= max_tokens:
                result.append((part_stripped, joiner))
            else:
                result.extend(_split_into_segments(part_stripped, max_tokens, remaining_seps))
        return result

    return [(piece, "") for piece in _split_by_characters(stripped, max_tokens)]


def _extract_trailing_overlap(text: str, overlap_tokens: int) -> str:
    """Extract up to overlap_tokens trailing words from text for cross-chunk context."""
    if overlap_tokens <= 0 or not text.strip():
        return ""

    words = text.split()
    if not words:
        return ""

    selected: list[str] = []
    for word in reversed(words):
        candidate_words = [word, *selected]
        candidate_text = " ".join(candidate_words)
        if estimate_tokens(candidate_text) > overlap_tokens:
            break
        selected = candidate_words

    if not selected and estimate_tokens(words[-1]) <= overlap_tokens:
        return words[-1]

    return " ".join(selected)


def recursive_split_text(
    text: str,
    chunk_size: int = 500,
    chunk_overlap: int = 75,
) -> list[str]:
    """Recursively split text into chunks bounded by chunk_size with trailing overlap."""
    if chunk_size <= 0:
        raise ValueError("chunk_size must be greater than 0")
    if chunk_overlap < 0 or chunk_overlap >= chunk_size:
        raise ValueError("chunk_overlap must satisfy 0 <= chunk_overlap < chunk_size")

    if not text or not text.strip():
        return []

    pending: list[tuple[str, str]] = _split_into_segments(
        text, chunk_size, PRIORITIZED_SEPARATORS
    )
    if not pending:
        return []

    chunks: list[str] = []
    overlap_prefix = ""
    idx = 0

    while idx < len(pending):
        current_parts: list[str] = []
        current_joiners: list[str] = []

        if overlap_prefix:
            current_parts.append(overlap_prefix)

        consumed_new = False
        while idx < len(pending):
            seg, joiner = pending[idx]
            if not current_parts:
                candidate = seg
            else:
                sep = current_joiners[-1] if current_joiners else joiner
                candidate = f"{_join_parts(current_parts, current_joiners)}{sep}{seg}"

            if estimate_tokens(candidate) <= chunk_size:
                if current_parts:
                    current_joiners.append(joiner if not current_joiners else joiner)
                current_parts.append(seg)
                consumed_new = True
                idx += 1
                continue

            # If overlap prevented a large segment from fitting, sub-split that segment
            # so overlap context is retained while respecting chunk_size.
            if not consumed_new and overlap_prefix:
                budget = max(1, chunk_size - estimate_tokens(overlap_prefix) - 1)
                sub_segments = _split_into_segments(seg, budget, PRIORITIZED_SEPARATORS[1:])
                if len(sub_segments) > 1:
                    pending = pending[:idx] + sub_segments + pending[idx + 1 :]
                    continue

                # Indivisible single segment cannot fit with overlap; emit without overlap.
                current_parts = [seg]
                current_joiners = []
                consumed_new = True
                idx += 1
            break

        if not consumed_new:
            seg, _ = pending[idx]
            current_parts = [seg]
            current_joiners = []
            idx += 1

        chunk_text = _join_parts(current_parts, current_joiners).strip()
        if chunk_text:
            chunks.append(chunk_text)
            overlap_prefix = _extract_trailing_overlap(chunk_text, chunk_overlap)
        else:
            overlap_prefix = ""

    return chunks


def _join_parts(parts: list[str], joiners: list[str]) -> str:
    """Join segment parts using their corresponding separators."""
    if not parts:
        return ""
    output = parts[0]
    for pos in range(1, len(parts)):
        sep = joiners[pos - 1] if pos - 1 < len(joiners) else " "
        output = f"{output}{sep}{parts[pos]}"
    return output


def chunk_document_pages(
    pages: list[ExtractedPage],
    doc_name: str,
    department: str,
    access_role: str,
    chunk_size: int = 500,
    chunk_overlap: int = 75,
) -> list[DocumentChunk]:
    """Chunk extracted PDF pages individually while attaching citation and RBAC metadata."""
    clean_doc_name = doc_name.strip()
    if not clean_doc_name:
        raise ValueError("doc_name must not be empty")

    clean_department = department.strip()
    if not clean_department:
        raise ValueError("department must not be empty")

    if access_role not in ALLOWED_ROLES:
        raise ValueError(
            f"Invalid access_role '{access_role}'; expected one of {sorted(ALLOWED_ROLES)}"
        )

    # Validate chunk parameters up front even when pages is empty or all blank.
    if chunk_size <= 0:
        raise ValueError("chunk_size must be greater than 0")
    if chunk_overlap < 0 or chunk_overlap >= chunk_size:
        raise ValueError("chunk_overlap must satisfy 0 <= chunk_overlap < chunk_size")

    chunks: list[DocumentChunk] = []
    chunk_index = 0

    for page in pages:
        if not page.text or not page.text.strip():
            continue

        page_chunks = recursive_split_text(
            page.text,
            chunk_size=chunk_size,
            chunk_overlap=chunk_overlap,
        )
        for content in page_chunks:
            metadata = ChunkMetadata(
                doc_name=clean_doc_name,
                page_no=page.page_no,
                department=clean_department,
                access_role=access_role,  # type: ignore[arg-type]
                chunk_index=chunk_index,
            )
            chunks.append(
                DocumentChunk(
                    content=content,
                    token_count=estimate_tokens(content),
                    metadata=metadata,
                )
            )
            chunk_index += 1

    return chunks
