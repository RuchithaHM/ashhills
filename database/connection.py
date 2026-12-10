"""
ASHLOOP 2.0 - Database connection (SQLAlchemy + SQLite)
"""
import os
from pathlib import Path

from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import declarative_base, sessionmaker

# Build an absolute path to <project>/data/ashloop.db
BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
DATA_DIR.mkdir(exist_ok=True)

DB_PATH = Path(os.environ.get("ASHLOOP_DB_PATH", DATA_DIR / "ashloop.db")).expanduser().resolve()
DB_PATH.parent.mkdir(parents=True, exist_ok=True)
DATABASE_URL = f"sqlite:///{DB_PATH.as_posix()}"

# The engine is the "connection manager" for the database.
engine = create_engine(
    DATABASE_URL,
    connect_args={"check_same_thread": False},
    echo=False,
)

# A session is how later phases will read/write records.
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
Base = declarative_base()


@event.listens_for(engine, "connect")
def enable_foreign_keys(dbapi_connection, connection_record):
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.close()


def initialize_database():
    """Create missing tables without dropping or recreating existing data."""
    from database import models  # noqa: F401

    Base.metadata.create_all(bind=engine)
    _apply_additive_migrations(engine)


def _apply_additive_migrations(bind):
    """Add Step 4 fields to older SQLite databases without rebuilding tables."""
    additions = {
        "ash_batches": {
            "supplier_id": "INTEGER REFERENCES marketplace_users(id) ON DELETE RESTRICT",
        },
        "application_specifications": {
            "industry_type": "VARCHAR(150) NOT NULL DEFAULT ''",
            "reference": "VARCHAR(500) NOT NULL DEFAULT ''",
            "additional_conditions": "TEXT NOT NULL DEFAULT ''",
        },
        "specification_requirements": {
            "weight": "FLOAT NOT NULL DEFAULT 1.0",
            "required_verification_status": "VARCHAR(20) NOT NULL DEFAULT 'Verified'",
        },
        "quality_evaluations": {
            "matching_score": "FLOAT",
            "score_coverage": "FLOAT",
            "score_explanation": "TEXT NOT NULL DEFAULT ''",
        },
        "evaluation_parameters": {
            "weight": "FLOAT NOT NULL DEFAULT 1.0",
            "is_required": "BOOLEAN NOT NULL DEFAULT 1",
        },
    }
    with bind.begin() as connection:
        tables = set(connection.exec_driver_sql(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).scalars())
        for table_name, columns in additions.items():
            if table_name not in tables:
                continue
            present = {
                row[1] for row in connection.exec_driver_sql(
                    f'PRAGMA table_info("{table_name}")'
                ).all()
            }
            for column_name, declaration in columns.items():
                if column_name not in present:
                    connection.exec_driver_sql(
                        f'ALTER TABLE "{table_name}" ADD COLUMN "{column_name}" {declaration}'
                    )
        if "ash_batches" in tables:
            connection.exec_driver_sql(
                'CREATE INDEX IF NOT EXISTS "ix_ash_batches_supplier_id" ON "ash_batches" ("supplier_id")'
            )


def test_connection():
    """Run a tiny query to prove the database works."""
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
            version = conn.execute(text("SELECT sqlite_version()")).scalar()
        return True, f"Connected successfully (SQLite {version})"
    except Exception as exc:
        return False, f"Connection failed: {exc}"
