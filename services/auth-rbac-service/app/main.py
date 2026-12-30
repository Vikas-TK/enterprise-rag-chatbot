from fastapi import FastAPI

from app.api.routes import router as auth_router

app = FastAPI(
    title="Auth & RBAC Service",
    version="1.0.0",
)

app.include_router(auth_router)


@app.get("/health", tags=["health"])
def healthcheck() -> dict[str, str]:
    """Service healthcheck endpoint."""
    return {"status": "ok"}
