import uuid
from pathlib import Path

import redis
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from minio import Minio
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.security import AuthenticatedUser, require_admin_user
from app.models.database import get_db
from app.models.document import Document
from app.models.schemas import AllowedRole, DocumentUploadResponse
from app.storage.minio_client import (
    build_object_key,
    get_storage_client,
    upload_pdf_to_minio,
)
from app.workers.queue import enqueue_ingestion_job, get_queue_redis_client

router = APIRouter(prefix="/api/ingest", tags=["ingestion"])

_PDF_MAGIC_BYTES = b"%PDF-"


def _validate_pdf_upload(file: UploadFile, content: bytes) -> str:
    """Validate PDF filename, content type, non-empty payload, and magic header bytes."""
    filename = Path(file.filename or "").name.strip()
    if not filename or not filename.lower().endswith(".pdf"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Only .pdf files are accepted",
        )

    if file.content_type and file.content_type.lower() != "application/pdf":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid content type; expected application/pdf",
        )

    if not content:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded PDF file must not be empty",
        )

    if not content.startswith(_PDF_MAGIC_BYTES):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid PDF file header",
        )

    return filename


@router.post(
    "/upload",
    response_model=DocumentUploadResponse,
    status_code=status.HTTP_201_CREATED,
)
async def upload_document(
    file: UploadFile = File(...),
    department: str = Form(...),
    access_role: AllowedRole = Form(...),
    current_user: AuthenticatedUser = Depends(require_admin_user),
    db: Session = Depends(get_db),
    minio_client: Minio = Depends(get_storage_client),
    redis_client: redis.Redis = Depends(get_queue_redis_client),
    settings: Settings = Depends(get_settings),
) -> DocumentUploadResponse:
    """Upload a raw PDF to MinIO, persist PENDING metadata, and enqueue an ingestion job."""
    clean_department = department.strip()
    if not clean_department:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="department must not be empty",
        )

    content = await file.read()
    doc_name = _validate_pdf_upload(file, content)
    object_key = build_object_key(clean_department, doc_name)

    upload_pdf_to_minio(
        client=minio_client,
        bucket_name=settings.MINIO_BUCKET,
        object_key=object_key,
        data=content,
    )

    document = Document(
        id=uuid.uuid4(),
        doc_name=doc_name,
        minio_object_key=object_key,
        department=clean_department,
        access_role=access_role,
        status="PENDING",
        page_count=None,
        uploaded_by=current_user.user_id,
    )
    db.add(document)
    try:
        db.commit()
    except Exception:
        db.rollback()
        try:
            minio_client.remove_object(settings.MINIO_BUCKET, object_key)
        except Exception:
            pass
        raise

    db.refresh(document)

    enqueue_ingestion_job(
        {
            "document_id": str(document.id),
            "minio_object_key": document.minio_object_key,
            "doc_name": document.doc_name,
            "department": document.department,
            "access_role": document.access_role,
        },
        redis_client=redis_client,
        settings=settings,
    )

    return DocumentUploadResponse(
        document_id=document.id,
        doc_name=document.doc_name,
        minio_object_key=document.minio_object_key,
        department=document.department,
        access_role=document.access_role,  # type: ignore[arg-type]
        status="PENDING",
    )
