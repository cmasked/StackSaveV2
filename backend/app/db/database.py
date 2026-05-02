import os
from typing import Generator, Optional

from dotenv import load_dotenv
load_dotenv()

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, declarative_base, sessionmaker


Base = declarative_base()


def _get_database_url() -> str:
    # Common env var names for Supabase setups.
    return (
        os.getenv("DATABASE_URL")
        or os.getenv("SUPABASE_DATABASE_URL")
        or os.getenv("SUPABASE_DB_URL")
        or ""
    )


def create_db_engine(database_url: Optional[str] = None):
    database_url = database_url or _get_database_url()
    if not database_url:
        raise RuntimeError(
            "Missing database URL. Set `DATABASE_URL` (or `SUPABASE_DATABASE_URL` / `SUPABASE_DB_URL`)."
        )

    # Supabase requires SSL in most configurations.
    connect_args = {}
    if "postgresql://" in database_url and "sslmode=" not in database_url:
        connect_args = {"sslmode": "require"}

    connect_args_param = connect_args if connect_args else {}

    return create_engine(
        database_url,
        pool_pre_ping=True,
        future=True,
        connect_args=connect_args_param,
    )

_engine = None
_SessionLocal = None


def get_engine():
    global _engine, _SessionLocal
    if _engine is None:
        _engine = create_db_engine()
        _SessionLocal = sessionmaker(
            autocommit=False, autoflush=False, bind=_engine, future=True
        )
    return _engine


class _EngineProxy:
    """
    Backward-compatibility proxy so imports like:
    `from app.db.database import engine`
    continue to work while keeping lazy initialization.
    """

    def __getattr__(self, item):
        return getattr(get_engine(), item)


# Backward-compatible exported symbol.
engine = _EngineProxy()


def get_session_local():
    global _SessionLocal
    # Ensure engine+sessionmaker are created.
    get_engine()
    return _SessionLocal


def get_db() -> Generator[Session, None, None]:
    SessionLocal = get_session_local()
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def init_db(*, force: bool = False) -> None:
    """
    Create tables for the current model set.

    For a hackathon/Foundation build we do `create_all` to keep the project runnable
    without Alembic migrations. Production should switch to migrations.
    """

    # Ensure model modules are imported so SQLAlchemy registers all tables on Base.
    from app.models.merchant import Merchant  # noqa: F401
    from app.models.offer import Offer  # noqa: F401
    from app.models.scrape_intel import CardRule, ScrapeRun, ScrapedOfferNormalized, ScrapedOfferRaw  # noqa: F401
    from app.models.user_card import UserCard  # noqa: F401

    engine = get_engine()
    if force:
        Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)

