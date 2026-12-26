"""SQLAlchemy base and engine helpers."""

import re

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


_IDENT = re.compile(r"[a-z_][a-z0-9_]*")
_SQL_TYPE = re.compile(r"[A-Z]+(\(\d+\))?( NOT NULL)?( DEFAULT \d+)?")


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
        ("analyses", "initial_summary_json", "TEXT"),
        ("analyses", "structure_json", "TEXT"),
        ("analyses", "workbook_id", "VARCHAR(36)"),
        ("analyses", "sheet_index", "INTEGER"),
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
                # Seul SQL construit par f-string du projet : les noms viennent de la liste
                # constante ci-dessus (jamais de l'utilisateur) et sont revérifiés ici, car un
                # identifiant SQL ne peut pas être passé en paramètre lié.
                if not (_IDENT.fullmatch(table) and _IDENT.fullmatch(column) and _SQL_TYPE.fullmatch(sql_type)):
                    raise ValueError(f"Migration refusée : identifiant invalide ({table}.{column}).")
                conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {column} {sql_type}"))


def init_db() -> None:
    # Import models so metadata is registered
    from app.models import analysis  # noqa: F401

    Base.metadata.create_all(bind=engine)
    _ensure_sqlite_columns()
