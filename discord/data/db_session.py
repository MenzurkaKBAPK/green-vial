"""SQLAlchemy engine and transactional session management."""

from collections.abc import Iterator
from contextlib import contextmanager

import sqlalchemy as sa
import sqlalchemy.orm as orm
from config import DB_ECHO
from sqlalchemy.engine import URL
from sqlalchemy.orm import Session

SqlAlchemyBase = orm.declarative_base()
__factory = None
__engine = None


def global_init(db_url: str | URL) -> None:
    """Initialize the engine and create tables missing from an empty database.

    Args:
        db_url: SQLAlchemy database URL.

    Raises:
        ValueError: If ``db_url`` is empty.
    """
    global __engine, __factory

    if __factory is not None:
        return

    if not db_url:
        raise ValueError("Необходимо указать URL базы данных через аргумент")

    engine = sa.create_engine(
        db_url,
        echo=DB_ECHO,
        pool_pre_ping=True,
    )
    try:
        factory = orm.sessionmaker(
            bind=engine,
            expire_on_commit=False,
        )
        from . import __all_models  # noqa: F401

        SqlAlchemyBase.metadata.create_all(engine)
    except Exception:
        engine.dispose()
        raise
    __engine = engine
    __factory = factory


def create_session() -> Session:
    """Create a database session from the initialized factory.

    Returns:
        A new SQLAlchemy session.

    Raises:
        RuntimeError: If :func:`global_init` has not been called.
    """
    if __factory is None:
        raise RuntimeError("Database is not initialized")
    return __factory()


@contextmanager
def session_scope() -> Iterator[Session]:
    """Provide a transaction that commits or rolls back atomically.

    Yields:
        A session valid for the duration of the context manager.

    Raises:
        Exception: Re-raised after the transaction is rolled back.
    """
    session = create_session()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def dispose() -> None:
    """Dispose the current engine and reset module state for clean shutdown."""
    global __engine, __factory
    if __engine is not None:
        __engine.dispose()
    __engine = None
    __factory = None
