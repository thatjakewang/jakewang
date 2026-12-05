"""Database session management (SQLAlchemy 2.x).

A single engine is created at import time. Per-request sessions are provided
via the get_db dependency. The app uses raw SQL (text()) rather than ORM models
because the use-case is read-heavy analytics on small personal tables.
"""

from sqlalchemy import create_engine
from sqlalchemy.engine import URL, make_url
from sqlalchemy.orm import sessionmaker

from app.config import get_settings

settings = get_settings()


def with_psycopg_driver(database_url: str) -> URL:
    """Point a plain postgresql:// URL at psycopg 3, the driver this app installs.

    SQLAlchemy 2.0 reads a bare postgresql:// as psycopg2, while 2.1 reads it as
    psycopg 3, so the driver is named here rather than left to the version. A
    URL that already names a driver (postgresql+...://) is left as written.
    """
    url = make_url(database_url)
    if url.drivername == "postgresql":
        url = url.set(drivername="postgresql+psycopg")
    return url


# Create the SQLAlchemy engine once at import time.
# pool_pre_ping=True helps detect stale connections (useful for cloud Postgres).
engine = create_engine(
    with_psycopg_driver(settings.database_url),
    pool_pre_ping=True,
)

# Session factory. We create a new Session per request via the get_db dependency.
SessionLocal = sessionmaker(
    autocommit=False,
    autoflush=False,
    bind=engine,
)


def get_db():
    """FastAPI dependency that yields a SQLAlchemy session for a single request.

    The session is rolled back if the request raises (so a failed write never
    leaves a dangling transaction) and always closed afterwards. Standard
    request-scoped DB session pattern for FastAPI + SQLAlchemy.
    """
    db = SessionLocal()
    try:
        yield db
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
