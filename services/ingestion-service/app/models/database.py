from collections.abc import Generator
from functools import lru_cache

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.core.config import get_settings


class Base(DeclarativeBase):
    """Declarative base for ingestion-service ORM models."""


@lru_cache
def get_engine() -> Engine:
    """Create and cache the SQLAlchemy engine using environment settings."""
    settings = get_settings()
    return create_engine(settings.database_url, pool_pre_ping=True)


def get_session_factory() -> sessionmaker[Session]:
    """Return a sessionmaker bound to the configured SQLAlchemy engine."""
    return sessionmaker(bind=get_engine(), autocommit=False, autoflush=False)


def get_db() -> Generator[Session, None, None]:
    """Yield a database session per request and close it cleanly."""
    db = get_session_factory()()
    try:
        yield db
    finally:
        db.close()
