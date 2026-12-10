"""
ASHLOOP 2.0 - Database connection (SQLAlchemy + SQLite)
"""
from pathlib import Path

from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

# Build an absolute path to  <project>/data/ashloop.db
BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
DATA_DIR.mkdir(exist_ok=True)

DB_PATH = DATA_DIR / "ashloop.db"
DATABASE_URL = f"sqlite:///{DB_PATH.as_posix()}"

# The engine is the "connection manager" for the database.
engine = create_engine(DATABASE_URL, echo=False)

# A session is how later phases will read/write records.
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)


def test_connection():
    """Run a tiny query to prove the database works.
    Returns (True/False, message)."""
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
            version = conn.execute(text("SELECT sqlite_version()")).scalar()
        return True, f"Connected successfully (SQLite {version})"
    except Exception as exc:
        return False, f"Connection failed: {exc}"
    