import uuid
from types import SimpleNamespace
from unittest.mock import MagicMock

import fitz
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import Settings
from app.embeddings.gemini_embedder import EmbeddingError, embed_texts
from app.models.database import Base
from app.models.document import Document
from app.models.document_chunk import DocumentChunkModel
from app.workers.ingestion_worker import process_job
from app.workers.queue import dequeue_ingestion_job, enqueue_ingestion_job


def _make_settings(**overrides: object) -> Settings:
    defaults: dict[str, object] = {
        "POSTGRES_PASSWORD": "test-only-password",
        "MINIO_ACCESS_KEY": "minioadmin",
        "MINIO_SECRET_KEY": "test-only-minio-secret",
        "JWT_SECRET_KEY": "test-only-jwt-secret-key-min-32-bytes",
        "REDIS_URL": "redis://localhost:6379/0",
        "REDIS_QUEUE_NAME": "ingestion_jobs",
        "GEMINI_API_KEY": "test-only-gemini-api-key",
        "GEMINI_EMBEDDING_MODEL": "text-embedding-004",
    }
    defaults.update(overrides)
    return Settings(**defaults)


def _build_pdf_bytes(page_texts: list[str]) -> bytes:
    doc = fitz.open()
    try:
        for text in page_texts:
            page = doc.new_page()
            page.insert_text((72, 72), text)
        return doc.tobytes()
    finally:
        doc.close()


class _FakeRedisQueue:
    def __init__(self) -> None:
        self.items: list[tuple[str, str]] = []

    def rpush(self, key: str, value: str) -> int:
        self.items.append((key, value))
        return len(self.items)

    def blpop(self, keys: list[str], timeout: int = 5) -> tuple[str, str] | None:
        del timeout
        for idx, (key, val) in enumerate(self.items):
            if key in keys:
                self.items.pop(idx)
                return (key, val)
        return None


def test_redis_enqueue_and_dequeue_round_trip() -> None:
    settings = _make_settings()
    fake_redis = _FakeRedisQueue()
    payload = {
        "document_id": str(uuid.uuid4()),
        "minio_object_key": "finance/abc_guide.pdf",
        "doc_name": "guide.pdf",
        "department": "finance",
        "access_role": "finance",
    }

    enqueue_ingestion_job(payload, redis_client=fake_redis, settings=settings)
    dequeued = dequeue_ingestion_job(timeout=1, redis_client=fake_redis, settings=settings)

    assert dequeued == payload
    assert dequeue_ingestion_job(timeout=1, redis_client=fake_redis, settings=settings) is None


def test_embed_texts_batches_and_preserves_order() -> None:
    settings = _make_settings()
    calls: list[list[str]] = []

    def _fake_embed_content(*, model: str, contents: list[str]) -> SimpleNamespace:
        assert model == "text-embedding-004"
        calls.append(list(contents))
        return SimpleNamespace(
            embeddings=[
                SimpleNamespace(values=[float(len(text)), float(idx)])
                for idx, text in enumerate(contents)
            ]
        )

    fake_client = SimpleNamespace(models=SimpleNamespace(embed_content=_fake_embed_content))
    texts = ["alpha", "beta-2", "gamma-33", "delta-444", "epsilon-5555"]

    vectors = embed_texts(texts, batch_size=2, client=fake_client, settings=settings)

    assert calls == [
        ["alpha", "beta-2"],
        ["gamma-33", "delta-444"],
        ["epsilon-5555"],
    ]
    assert vectors == [
        [5.0, 0.0],
        [6.0, 1.0],
        [8.0, 0.0],
        [9.0, 1.0],
        [12.0, 0.0],
    ]


def test_embed_texts_raises_on_missing_api_key_or_api_failure() -> None:
    missing_key_settings = _make_settings(GEMINI_API_KEY="")
    with pytest.raises(EmbeddingError, match="GEMINI_API_KEY"):
        embed_texts(["hello"], settings=missing_key_settings)

    settings = _make_settings()
    failing_client = SimpleNamespace(
        models=SimpleNamespace(embed_content=MagicMock(side_effect=RuntimeError("quota exceeded")))
    )
    with pytest.raises(EmbeddingError, match="quota exceeded"):
        embed_texts(["hello"], client=failing_client, settings=settings)


def _create_test_session_factory() -> sessionmaker[Session]:
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    return sessionmaker(bind=engine, autocommit=False, autoflush=False)


def test_process_job_happy_path_sets_ready_and_upserts_chunks() -> None:
    settings = _make_settings()
    session_factory = _create_test_session_factory()
    doc_id = uuid.uuid4()

    with session_factory() as db:
        db.add(
            Document(
                id=doc_id,
                doc_name="hr_policy.pdf",
                minio_object_key="hr/hr_policy.pdf",
                department="human_resources",
                access_role="hr",
                status="PENDING",
            )
        )
        # Pre-seed a stale chunk to verify idempotent replacement on retry.
        db.add(
            DocumentChunkModel(
                id=uuid.uuid4(),
                document_id=doc_id,
                chunk_index=99,
                page_no=1,
                content="stale chunk",
                department="human_resources",
                access_role="hr",
                embedding=[0.0, 0.0, 0.0],
            )
        )
        db.commit()

    pdf_bytes = _build_pdf_bytes(
        [
            "Page one leave accrual rules.",
            "Page two parental leave benefits.",
        ]
    )
    fake_minio_resp = MagicMock()
    fake_minio_resp.read.return_value = pdf_bytes
    fake_minio = MagicMock()
    fake_minio.get_object.return_value = fake_minio_resp

    def _fake_embed_content(*, model: str, contents: list[str]) -> SimpleNamespace:
        del model
        return SimpleNamespace(
            embeddings=[SimpleNamespace(values=[0.1, 0.2, float(i)]) for i in range(len(contents))]
        )

    fake_genai = SimpleNamespace(models=SimpleNamespace(embed_content=_fake_embed_content))

    process_job(
        {
            "document_id": str(doc_id),
            "minio_object_key": "hr/hr_policy.pdf",
            "doc_name": "hr_policy.pdf",
            "department": "human_resources",
            "access_role": "hr",
        },
        db_session_factory=session_factory,
        minio_client=fake_minio,
        genai_client=fake_genai,
        settings=settings,
    )

    fake_minio.get_object.assert_called_once_with("rag-documents", "hr/hr_policy.pdf")
    fake_minio_resp.close.assert_called_once()
    fake_minio_resp.release_conn.assert_called_once()

    with session_factory() as db:
        stored_doc = db.get(Document, doc_id)
        assert stored_doc is not None
        assert stored_doc.status == "READY"
        assert stored_doc.page_count == 2

        stored_chunks = db.scalars(
            select(DocumentChunkModel)
            .where(DocumentChunkModel.document_id == doc_id)
            .order_by(DocumentChunkModel.chunk_index)
        ).all()
        assert len(stored_chunks) == 2
        assert [c.chunk_index for c in stored_chunks] == [0, 1]
        assert [c.page_no for c in stored_chunks] == [1, 2]
        assert all(c.department == "human_resources" for c in stored_chunks)
        assert all(c.access_role == "hr" for c in stored_chunks)
        assert stored_chunks[0].embedding == [0.1, 0.2, 0.0]
        assert stored_chunks[1].embedding == [0.1, 0.2, 1.0]


def test_process_job_marks_failed_on_corrupt_pdf_or_embedding_error() -> None:
    settings = _make_settings()
    session_factory = _create_test_session_factory()
    corrupt_doc_id = uuid.uuid4()
    embed_fail_doc_id = uuid.uuid4()

    with session_factory() as db:
        db.add_all(
            [
                Document(
                    id=corrupt_doc_id,
                    doc_name="corrupt.pdf",
                    minio_object_key="hr/corrupt.pdf",
                    department="human_resources",
                    access_role="hr",
                    status="PENDING",
                ),
                Document(
                    id=embed_fail_doc_id,
                    doc_name="valid.pdf",
                    minio_object_key="hr/valid.pdf",
                    department="human_resources",
                    access_role="hr",
                    status="PENDING",
                ),
            ]
        )
        db.commit()

    corrupt_resp = MagicMock()
    corrupt_resp.read.return_value = b"not a valid pdf"
    minio_corrupt = MagicMock()
    minio_corrupt.get_object.return_value = corrupt_resp

    process_job(
        {
            "document_id": str(corrupt_doc_id),
            "minio_object_key": "hr/corrupt.pdf",
            "doc_name": "corrupt.pdf",
            "department": "human_resources",
            "access_role": "hr",
        },
        db_session_factory=session_factory,
        minio_client=minio_corrupt,
        genai_client=MagicMock(),
        settings=settings,
    )

    valid_resp = MagicMock()
    valid_resp.read.return_value = _build_pdf_bytes(["Valid page content"])
    minio_valid = MagicMock()
    minio_valid.get_object.return_value = valid_resp
    failing_genai = SimpleNamespace(
        models=SimpleNamespace(embed_content=MagicMock(side_effect=RuntimeError("Gemini timeout")))
    )

    process_job(
        {
            "document_id": str(embed_fail_doc_id),
            "minio_object_key": "hr/valid.pdf",
            "doc_name": "valid.pdf",
            "department": "human_resources",
            "access_role": "hr",
        },
        db_session_factory=session_factory,
        minio_client=minio_valid,
        genai_client=failing_genai,
        settings=settings,
    )

    with session_factory() as db:
        corrupt_doc = db.get(Document, corrupt_doc_id)
        embed_fail_doc = db.get(Document, embed_fail_doc_id)
        assert corrupt_doc is not None and corrupt_doc.status == "FAILED"
        assert embed_fail_doc is not None and embed_fail_doc.status == "FAILED"
        assert db.scalars(select(DocumentChunkModel)).all() == []
