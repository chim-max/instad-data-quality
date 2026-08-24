"""SQLAlchemy base and engine helpers."""

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from app.core.config import get_settings


class Base(DeclarativeBase):
    pass


def create_db_engine():
    settings = get_settings()
    connect_args = {"check_same_thread": False} if settings.database_url.startswith("sqlite") else {}
    return create_engine(settings.database_url, connect_args=connect_args)


engine = create_db_engine()
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def _ensure_sqlite_columns() -> None:
    """Lightweight additive migrations for existing local SQLite DBs."""
    if not str(engine.url).startswith("sqlite"):
        return
    inspector = inspect(engine)
    if "analyses" not in inspector.get_table_names():
        return
    existing = {col["name"] for col in inspector.get_columns("analyses")}
    with engine.begin() as conn:
        if "dictionary_json" not in existing:
            conn.execute(text("ALTER TABLE analyses ADD COLUMN dictionary_json TEXT"))
        if "preview_json" not in existing:
            conn.execute(text("ALTER TABLE analyses ADD COLUMN preview_json TEXT"))


def init_db() -> None:
    # Import models so metadata is registered
    from app.models import analysis  # noqa: F401

    Base.metadata.create_all(bind=engine)
    _ensure_sqlite_columns()
