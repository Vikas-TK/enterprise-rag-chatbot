import json
import uuid
from unittest.mock import MagicMock

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.document import Document
from tests.conftest import make_jwt


def test_healthcheck(client: TestClient) -> None:
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_admin_pdf_upload_succeeds(
    client: TestClient,
    db_session: Session,
    mock_minio: MagicMock,
    mock_redis: MagicMock,
) -> None:
    admin_id = str(uuid.uuid4())
    token = make_jwt(role="admin", user_id=admin_id)
    pdf_bytes = b"%PDF-1.4\n1 0 obj\n<< /Type /Catalog >>\nendobj\n%%EOF"

    response = client.post(
        "/api/ingest/upload",
        headers={"Authorization": f"Bearer {token}"},
        data={"department": "finance", "access_role": "finance"},
        files={"file": ("tax_guide_2026.pdf", pdf_bytes, "application/pdf")},
    )

    assert response.status_code == 201
    body = response.json()
    assert body["doc_name"] == "tax_guide_2026.pdf"
    assert body["department"] == "finance"
    assert body["access_role"] == "finance"
    assert body["status"] == "PENDING"
    assert body["minio_object_key"].startswith("finance/")
    assert body["minio_object_key"].endswith("_tax_guide_2026.pdf")

    mock_minio.bucket_exists.assert_called_once_with("rag-documents")
    mock_minio.make_bucket.assert_called_once_with("rag-documents")
    mock_minio.put_object.assert_called_once()
    put_kwargs = mock_minio.put_object.call_args.kwargs
    assert put_kwargs["bucket_name"] == "rag-documents"
    assert put_kwargs["object_name"] == body["minio_object_key"]
    assert put_kwargs["length"] == len(pdf_bytes)
    assert put_kwargs["content_type"] == "application/pdf"
    assert put_kwargs["data"].read() == pdf_bytes

    mock_redis.rpush.assert_called_once()
    queue_name, queued_raw = mock_redis.rpush.call_args.args
    assert queue_name == "ingestion_jobs"
    assert json.loads(queued_raw) == {
        "document_id": body["document_id"],
        "minio_object_key": body["minio_object_key"],
        "doc_name": "tax_guide_2026.pdf",
        "department": "finance",
        "access_role": "finance",
    }

    stored = db_session.scalar(
        select(Document).where(Document.id == uuid.UUID(body["document_id"]))
    )
    assert stored is not None
    assert stored.doc_name == "tax_guide_2026.pdf"
    assert stored.status == "PENDING"
    assert stored.page_count is None
    assert str(stored.uploaded_by) == admin_id


def test_non_admin_upload_rejected_with_403(
    client: TestClient,
    db_session: Session,
    mock_minio: MagicMock,
) -> None:
    token = make_jwt(role="employee")
    pdf_bytes = b"%PDF-1.4\n%%EOF"

    response = client.post(
        "/api/ingest/upload",
        headers={"Authorization": f"Bearer {token}"},
        data={"department": "hr", "access_role": "hr"},
        files={"file": ("policy.pdf", pdf_bytes, "application/pdf")},
    )

    assert response.status_code == 403
    mock_minio.put_object.assert_not_called()
    assert db_session.scalars(select(Document)).all() == []


def test_missing_invalid_and_expired_jwt_rejected_with_401(
    client: TestClient,
    mock_minio: MagicMock,
) -> None:
    pdf_bytes = b"%PDF-1.4\n%%EOF"
    form_data = {"department": "hr", "access_role": "hr"}

    missing_resp = client.post(
        "/api/ingest/upload",
        data=form_data,
        files={"file": ("policy.pdf", pdf_bytes, "application/pdf")},
    )
    assert missing_resp.status_code == 401

    invalid_resp = client.post(
        "/api/ingest/upload",
        headers={"Authorization": "Bearer not.a.jwt"},
        data=form_data,
        files={"file": ("policy.pdf", pdf_bytes, "application/pdf")},
    )
    assert invalid_resp.status_code == 401

    expired_token = make_jwt(role="admin", expired=True)
    expired_resp = client.post(
        "/api/ingest/upload",
        headers={"Authorization": f"Bearer {expired_token}"},
        data=form_data,
        files={"file": ("policy.pdf", pdf_bytes, "application/pdf")},
    )
    assert expired_resp.status_code == 401
    mock_minio.put_object.assert_not_called()


def test_non_pdf_and_empty_files_rejected_with_400(
    client: TestClient,
    db_session: Session,
    mock_minio: MagicMock,
) -> None:
    token = make_jwt(role="admin")
    headers = {"Authorization": f"Bearer {token}"}
    form_data = {"department": "hr", "access_role": "hr"}

    wrong_ext = client.post(
        "/api/ingest/upload",
        headers=headers,
        data=form_data,
        files={"file": ("notes.txt", b"%PDF-1.4\nfake", "application/pdf")},
    )
    assert wrong_ext.status_code == 400

    wrong_mime = client.post(
        "/api/ingest/upload",
        headers=headers,
        data=form_data,
        files={"file": ("notes.pdf", b"%PDF-1.4\nfake", "text/plain")},
    )
    assert wrong_mime.status_code == 400

    empty_file = client.post(
        "/api/ingest/upload",
        headers=headers,
        data=form_data,
        files={"file": ("empty.pdf", b"", "application/pdf")},
    )
    assert empty_file.status_code == 400

    bad_magic = client.post(
        "/api/ingest/upload",
        headers=headers,
        data=form_data,
        files={"file": ("fake.pdf", b"NOT_A_PDF_HEADER", "application/pdf")},
    )
    assert bad_magic.status_code == 400

    mock_minio.put_object.assert_not_called()
    assert db_session.scalars(select(Document)).all() == []
