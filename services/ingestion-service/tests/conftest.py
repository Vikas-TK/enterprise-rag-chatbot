import os
import sys
import uuid
from collections.abc import Generator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import MagicMock

import jwt
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

SERVICE_ROOT = Path(__file__).resolve().parents[1]
if str(SERVICE_ROOT) not in sys.path:
    sys.path.insert(0, str(SERVICE_ROOT))

# Configure deterministic test environment variables before importing app settings.
os.environ.setdefault("POSTGRES_HOST", "localhost")
os.environ.setdefault("POSTGRES_PORT", "5432")
os.environ.setdefault("POSTGRES_DB", "enterprise_rag_test")
os.environ.setdefault("POSTGRES_USER", "rag_admin")
os.environ.setdefault("POSTGRES_PASSWORD", "test-only-password")
os.environ.setdefault("MINIO_ENDPOINT", "localhost:9000")
os.environ.setdefault("MINIO_ACCESS_KEY", "minioadmin")
os.environ.setdefault("MINIO_SECRET_KEY", "test-only-minio-secret")
os.environ.setdefault("MINIO_BUCKET", "rag-documents")
os.environ.setdefault("REDIS_URL", "redis://localhost:6379/0")
os.environ.setdefault("REDIS_QUEUE_NAME", "ingestion_jobs")
os.environ.setdefault("GEMINI_API_KEY", "test-only-gemini-api-key")
os.environ.setdefault("GEMINI_EMBEDDING_MODEL", "text-embedding-004")
os.environ.setdefault("JWT_SECRET_KEY", "test-only-jwt-secret-key-min-32-bytes")
os.environ.setdefault("JWT_ALGORITHM", "HS256")

from app.core.config import get_settings
from app.main import app
from app.models.database import Base, get_db
from app.storage.minio_client import get_storage_client
from app.workers.queue import get_queue_redis_client


@pytest.fixture(autouse=True)
def _clear_settings_cache() -> Generator[None, None, None]:
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture()
def db_session() -> Generator[Session, None, None]:
    """Provide an isolated in-memory SQLite session for unit tests."""
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestingSessionLocal = sessionmaker(bind=engine, autocommit=False, autoflush=False)
    Base.metadata.create_all(bind=engine)
    session = TestingSessionLocal()
    try:
        yield session
    finally:
        session.close()
        Base.metadata.drop_all(bind=engine)
        engine.dispose()


@pytest.fixture()
def mock_minio() -> MagicMock:
    """Provide a mock MinIO client with bucket_exists returning False by default."""
    client = MagicMock()
    client.bucket_exists.return_value = False
    return client


@pytest.fixture()
def mock_redis() -> MagicMock:
    """Provide a mock Redis client for queue enqueue assertions."""
    client = MagicMock()
    client.blpop.return_value = None
    return client


@pytest.fixture()
def client(
    db_session: Session,
    mock_minio: MagicMock,
    mock_redis: MagicMock,
) -> Generator[TestClient, None, None]:
    """Provide a FastAPI TestClient wired to mocked DB, MinIO, and Redis dependencies."""

    def _override_get_db() -> Generator[Session, None, None]:
        yield db_session

    def _override_get_storage_client() -> MagicMock:
        return mock_minio

    def _override_get_queue_redis_client() -> MagicMock:
        return mock_redis

    app.dependency_overrides[get_db] = _override_get_db
    app.dependency_overrides[get_storage_client] = _override_get_storage_client
    app.dependency_overrides[get_queue_redis_client] = _override_get_queue_redis_client
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


def make_jwt(
    *,
    role: str = "admin",
    user_id: str | None = None,
    expired: bool = False,
) -> str:
    """Mint a signed test JWT matching auth-rbac-service claims."""
    settings = get_settings()
    now = datetime.now(UTC)
    exp = now - timedelta(minutes=5) if expired else now + timedelta(minutes=30)
    iat = exp - timedelta(minutes=10) if expired else now
    payload = {
        "sub": user_id or str(uuid.uuid4()),
        "email": f"{role}@company.com",
        "role": role,
        "department": "it",
        "iat": int(iat.timestamp()),
        "exp": int(exp.timestamp()),
    }
    return jwt.encode(payload, settings.JWT_SECRET_KEY, algorithm=settings.JWT_ALGORITHM)
