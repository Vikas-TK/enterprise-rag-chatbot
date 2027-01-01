import logging
import signal
import threading
import uuid
from collections.abc import Callable
from typing import Any

from minio import Minio
from sqlalchemy.orm import Session

from app.chunking.chunker import chunk_document_pages
from app.core.config import Settings, get_settings
from app.embeddings.gemini_embedder import embed_texts
from app.models.database import get_session_factory
from app.models.document import Document
from app.models.document_chunk import upsert_document_chunks
from app.parsers.pdf_parser import extract_pages_from_bytes
from app.storage.minio_client import get_minio_client
from app.workers.queue import dequeue_ingestion_job

logger = logging.getLogger(__name__)


def download_pdf_from_minio(client: Minio, bucket_name: str, object_key: str) -> bytes:
    """Download raw PDF bytes from MinIO and release the HTTP connection cleanly."""
    response = client.get_object(bucket_name, object_key)
    try:
        return response.read()
    finally:
        response.close()
        if hasattr(response, "release_conn"):
            response.release_conn()


def process_job(
    job: dict[str, Any],
    *,
    db_session_factory: Callable[[], Session] | None = None,
    minio_client: Minio | None = None,
    genai_client: Any = None,
    settings: Settings | None = None,
) -> None:
    """Process one queued PDF ingestion job end-to-end without crashing the worker."""
    cfg = settings or get_settings()
    session_factory = db_session_factory or get_session_factory()
    storage = minio_client or get_minio_client(cfg)

    try:
        document_id = uuid.UUID(str(job["document_id"]))
        minio_object_key = str(job["minio_object_key"])
        doc_name = str(job["doc_name"])
        department = str(job["department"])
        access_role = str(job["access_role"])
    except (KeyError, TypeError, ValueError) as exc:
        logger.error("Malformed ingestion job payload %r: %s", job, exc)
        return

    db = session_factory()
    try:
        document = db.get(Document, document_id)
        if document is None:
            raise ValueError(f"Document {document_id} not found in database")

        document.status = "PROCESSING"
        db.commit()

        pdf_bytes = download_pdf_from_minio(storage, cfg.MINIO_BUCKET, minio_object_key)
        extracted = extract_pages_from_bytes(pdf_bytes)
        chunks = chunk_document_pages(
            extracted.pages,
            doc_name=doc_name,
            department=department,
            access_role=access_role,
        )
        embeddings = (
            embed_texts(
                [chunk.content for chunk in chunks],
                client=genai_client,
                settings=cfg,
            )
            if chunks
            else []
        )

        upsert_document_chunks(
            db,
            document_id=document_id,
            chunks=chunks,
            embeddings=embeddings,
        )
        document.page_count = extracted.page_count
        document.status = "READY"
        db.commit()
        logger.info(
            "Completed ingestion for document_id=%s (pages=%d, chunks=%d)",
            document_id,
            extracted.page_count,
            len(chunks),
        )
    except Exception:
        db.rollback()
        logger.exception("Ingestion job failed for document_id=%s", document_id)
        try:
            failed_doc = db.get(Document, document_id)
            if failed_doc is not None:
                failed_doc.status = "FAILED"
                db.commit()
        except Exception:
            db.rollback()
            logger.exception("Failed to mark document_id=%s as FAILED", document_id)
    finally:
        db.close()


def run_worker(
    *,
    poll_timeout: int = 5,
    stop_event: threading.Event | None = None,
) -> None:
    """Continuously poll Redis for ingestion jobs until stopped or interrupted."""
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    shutdown_event = stop_event or threading.Event()

    def _handle_signal(signum: int, _frame: Any) -> None:
        logger.info("Received signal %s; shutting down ingestion worker...", signum)
        shutdown_event.set()

    if threading.current_thread() is threading.main_thread():
        signal.signal(signal.SIGINT, _handle_signal)
        signal.signal(signal.SIGTERM, _handle_signal)

    logger.info("Ingestion worker started; waiting for jobs...")
    try:
        while not shutdown_event.is_set():
            try:
                job = dequeue_ingestion_job(timeout=poll_timeout)
            except Exception:
                logger.exception("Error polling Redis ingestion queue")
                continue

            if job is not None:
                process_job(job)
    except KeyboardInterrupt:
        logger.info("Ingestion worker interrupted; exiting cleanly.")
    logger.info("Ingestion worker stopped.")


if __name__ == "__main__":
    run_worker()
