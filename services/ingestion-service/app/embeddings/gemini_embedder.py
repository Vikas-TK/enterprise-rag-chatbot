from typing import Any

from google import genai

from app.core.config import Settings, get_settings


class EmbeddingError(Exception):
    """Raised when Gemini embedding configuration or API generation fails."""


def get_genai_client(settings: Settings | None = None) -> genai.Client:
    """Instantiate a google-genai client from environment settings."""
    cfg = settings or get_settings()
    api_key = cfg.GEMINI_API_KEY.strip()
    if not api_key:
        raise EmbeddingError("GEMINI_API_KEY is not configured")
    return genai.Client(api_key=api_key)


def embed_texts(
    texts: list[str],
    batch_size: int = 32,
    *,
    client: Any = None,
    settings: Settings | None = None,
) -> list[list[float]]:
    """Generate embedding vectors for texts in batches preserving exact input order."""
    if batch_size <= 0:
        raise ValueError("batch_size must be greater than 0")

    if not texts:
        return []

    cfg = settings or get_settings()
    genai_client = client if client is not None else get_genai_client(cfg)

    vectors: list[list[float]] = []
    for start in range(0, len(texts), batch_size):
        batch = texts[start : start + batch_size]
        try:
            response = genai_client.models.embed_content(
                model=cfg.GEMINI_EMBEDDING_MODEL,
                contents=batch,
            )
        except Exception as exc:
            raise EmbeddingError(f"Gemini embedding request failed: {exc}") from exc

        embeddings = getattr(response, "embeddings", None)
        if not embeddings or len(embeddings) != len(batch):
            raise EmbeddingError(
                f"Expected {len(batch)} embeddings from Gemini API, got "
                f"{len(embeddings) if embeddings is not None else 0}"
            )

        for item in embeddings:
            values = getattr(item, "values", None)
            if not values:
                raise EmbeddingError("Gemini API returned an empty embedding vector")
            vectors.append([float(v) for v in values])

    return vectors
