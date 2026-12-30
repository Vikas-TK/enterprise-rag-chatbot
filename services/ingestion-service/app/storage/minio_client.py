import io
import re
import uuid
from functools import lru_cache
from pathlib import Path

from minio import Minio

from app.core.config import Settings, get_settings

_SAFE_SEGMENT_RE = re.compile(r"[^A-Za-z0-9._-]+")


def _sanitize_segment(value: str, fallback: str) -> str:
    cleaned = _SAFE_SEGMENT_RE.sub("_", value.strip()).strip("._")
    return cleaned or fallback


def build_object_key(department: str, filename: str) -> str:
    """Build a collision-free MinIO object key scoped by department."""
    safe_department = _sanitize_segment(department.lower(), "general")
    raw_name = Path(filename).name
    safe_filename = _sanitize_segment(raw_name, "document.pdf")
    if not safe_filename.lower().endswith(".pdf"):
        safe_filename = f"{safe_filename}.pdf"
    return f"{safe_department}/{uuid.uuid4()}_{safe_filename}"


@lru_cache
def _cached_minio_client(
    endpoint: str,
    access_key: str,
    secret_key: str,
    secure: bool,
) -> Minio:
    return Minio(
        endpoint=endpoint,
        access_key=access_key,
        secret_key=secret_key,
        secure=secure,
    )


def get_minio_client(settings: Settings | None = None) -> Minio:
    """Create or return a cached MinIO client configured from environment settings."""
    cfg = settings or get_settings()
    return _cached_minio_client(
        endpoint=cfg.MINIO_ENDPOINT,
        access_key=cfg.MINIO_ACCESS_KEY,
        secret_key=cfg.MINIO_SECRET_KEY,
        secure=cfg.MINIO_SECURE,
    )


def get_storage_client() -> Minio:
    """FastAPI dependency returning the configured MinIO client."""
    return get_minio_client()


def ensure_bucket_exists(client: Minio, bucket_name: str) -> None:
    """Create the target MinIO bucket if it does not already exist."""
    if not client.bucket_exists(bucket_name):
        client.make_bucket(bucket_name)


def upload_pdf_to_minio(
    client: Minio,
    bucket_name: str,
    object_key: str,
    data: bytes,
) -> str:
    """Ensure the bucket exists and upload raw PDF bytes to MinIO."""
    ensure_bucket_exists(client, bucket_name)
    client.put_object(
        bucket_name=bucket_name,
        object_name=object_key,
        data=io.BytesIO(data),
        length=len(data),
        content_type="application/pdf",
    )
    return object_key
