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
    tables = inspector.get_table_names()
    if "analyses" not in tables:
        return
    # Colonnes ajoutées au fil des versions : (table, colonne, type SQL)
    additions = [
        ("analyses", "dictionary_json", "TEXT"),
        ("analyses", "preview_json", "TEXT"),
        ("analyses", "id_column", "VARCHAR(255)"),
        ("analyses", "id_column_reason", "VARCHAR(32)"),
        ("decisions", "status", "VARCHAR(32)"),
        ("decisions", "value_ref", "TEXT"),
        ("decisions", "case_id", "VARCHAR(300)"),
        ("decisions", "action_id", "VARCHAR(36)"),
        ("decisions", "via_category", "VARCHAR(64)"),
        ("decisions", "active", "BOOLEAN NOT NULL DEFAULT 1"),
        ("corrections", "case_id", "VARCHAR(300)"),
        ("corrections", "action_id", "VARCHAR(36)"),
        ("corrections", "closed_json", "TEXT"),
    ]
    with engine.begin() as conn:
        for table, column, sql_type in additions:
            if table not in tables:
                continue
            existing = {col["name"] for col in inspector.get_columns(table)}
            if column not in existing:
                conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {column} {sql_type}"))


def init_db() -> None:
    # Import models so metadata is registered
    from app.models import analysis  # noqa: F401

    Base.metadata.create_all(bind=engine)
    _ensure_sqlite_columns()
