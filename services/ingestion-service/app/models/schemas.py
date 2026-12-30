import uuid
from typing import Literal

from pydantic import BaseModel, ConfigDict

AllowedRole = Literal["admin", "employee", "hr", "finance"]


class DocumentUploadResponse(BaseModel):
    """Response payload returned after storing a raw PDF and creating a PENDING document record."""

    model_config = ConfigDict(from_attributes=True)

    document_id: uuid.UUID
    doc_name: str
    minio_object_key: str
    department: str
    access_role: AllowedRole
    status: Literal["PENDING"]
