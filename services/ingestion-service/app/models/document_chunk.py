import uuid
from datetime import datetime

from pgvector.sqlalchemy import Vector
from sqlalchemy import DateTime, ForeignKey, Integer, String, Text, Uuid, delete, func
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.chunking.chunker import DocumentChunk
from app.models.database import Base


class DocumentChunkModel(Base):
    """ORM mapping for the PostgreSQL document_chunks table defined in V1__init.sql."""

    __tablename__ = "document_chunks"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )
    document_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("documents.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    chunk_index: Mapped[int] = mapped_column(Integer, nullable=False)
    page_no: Mapped[int] = mapped_column(Integer, nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    department: Mapped[str] = mapped_column(String(100), nullable=False)
    access_role: Mapped[str] = mapped_column(String(50), nullable=False)
    embedding: Mapped[list[float] | None] = mapped_column(Vector(), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
    )


def upsert_document_chunks(
    db: Session,
    *,
    document_id: uuid.UUID,
    chunks: list[DocumentChunk],
    embeddings: list[list[float]],
) -> int:
    """Idempotently replace all stored chunks and embeddings for a document."""
    if len(chunks) != len(embeddings):
        raise ValueError(
            f"Chunk count ({len(chunks)}) does not match embedding count ({len(embeddings)})"
        )

    db.execute(delete(DocumentChunkModel).where(DocumentChunkModel.document_id == document_id))

    if not chunks:
        return 0

    rows = [
        DocumentChunkModel(
            id=uuid.uuid4(),
            document_id=document_id,
            chunk_index=chunk.metadata.chunk_index,
            page_no=chunk.metadata.page_no,
            content=chunk.content,
            department=chunk.metadata.department,
            access_role=chunk.metadata.access_role,
            embedding=vector,
        )
        for chunk, vector in zip(chunks, embeddings, strict=True)
    ]
    db.add_all(rows)
    return len(rows)
