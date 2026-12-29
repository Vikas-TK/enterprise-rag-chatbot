CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS users (
    id UUID PRIMARY KEY,
    email VARCHAR(255) UNIQUE NOT NULL,
    password_hash TEXT NOT NULL,
    role VARCHAR(50) NOT NULL,
    department VARCHAR(100) NOT NULL,
    created_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS documents (
    id UUID PRIMARY KEY,
    doc_name VARCHAR(255) NOT NULL,
    minio_object_key TEXT NOT NULL,
    department VARCHAR(100) NOT NULL,
    access_role VARCHAR(50) NOT NULL,
    status VARCHAR(20) NOT NULL CHECK (status IN ('PENDING', 'PROCESSING', 'READY', 'FAILED')),
    page_count INTEGER,
    uploaded_by UUID REFERENCES users(id),
    created_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS document_chunks (
    id UUID PRIMARY KEY,
    document_id UUID NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    chunk_index INTEGER NOT NULL,
    page_no INTEGER NOT NULL,
    content TEXT NOT NULL,
    department VARCHAR(100) NOT NULL,
    access_role VARCHAR(50) NOT NULL,
    embedding VECTOR,
    created_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS query_logs (
    id UUID PRIMARY KEY,
    user_id UUID,
    role VARCHAR(50),
    query_text TEXT,
    retrieved_chunk_ids JSONB,
    response_text TEXT,
    citations JSONB,
    was_refused BOOLEAN DEFAULT FALSE,
    latency_ms INTEGER,
    created_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_documents_access_role_department
    ON documents (access_role, department);

CREATE INDEX IF NOT EXISTS idx_document_chunks_doc_role_dept
    ON document_chunks (document_id, access_role, department);

CREATE INDEX IF NOT EXISTS idx_query_logs_user_created_at
    ON query_logs (user_id, created_at);
