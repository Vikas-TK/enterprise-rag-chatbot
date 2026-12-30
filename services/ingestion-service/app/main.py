from fastapi import FastAPI

from app.api.routes import router as ingest_router

app = FastAPI(
    title="Ingestion Service",
    version="1.0.0",
)

app.include_router(ingest_router)


@app.get("/health", tags=["health"])
def healthcheck() -> dict[str, str]:
    """Service healthcheck endpoint."""
    return {"status": "ok"}
