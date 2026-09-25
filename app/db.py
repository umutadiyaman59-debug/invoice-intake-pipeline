"""Database engine and session management (SQLAlchemy 2.x)."""

from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import get_settings


class Base(DeclarativeBase):
    pass


_engine: Engine | None = None
_session_factory: sessionmaker[Session] | None = None


def get_engine() -> Engine:
    global _engine, _session_factory
    if _engine is None:
        url = get_settings().database_url
        if url.startswith("sqlite"):
            # Local/dev only: WAL + busy timeout let the API and a worker process share one file.
            kwargs: dict = {"connect_args": {"check_same_thread": False, "timeout": 30}}
        else:
            kwargs = {"pool_pre_ping": True, "pool_size": 10, "max_overflow": 20}
        _engine = create_engine(url, **kwargs)
        if url.startswith("sqlite"):
            event.listen(_engine, "connect", lambda conn, _: conn.execute("PRAGMA journal_mode=WAL"))
        _session_factory = sessionmaker(bind=_engine, expire_on_commit=False)
    return _engine


@contextmanager
def session_scope() -> Iterator[Session]:
    get_engine()
    assert _session_factory is not None
    session = _session_factory()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def ping() -> bool:
    with get_engine().connect() as conn:
        conn.execute(text("SELECT 1"))
    return True


def create_all() -> None:
    """Used by tests and local dev. Production schema is managed by Alembic."""
    from app import models  # noqa: F401  (register tables)

    Base.metadata.create_all(get_engine())


def reset_engine() -> None:
    global _engine, _session_factory
    if _engine is not None:
        _engine.dispose()
    _engine = None
    _session_factory = None
