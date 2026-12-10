"""Compatibility exports for the project's SQLAlchemy database connection."""
from database.connection import (
    BASE_DIR,
    DATA_DIR,
    DB_PATH,
    DATABASE_URL,
    Base,
    SessionLocal,
    engine,
    initialize_database,
)
from database import models  # noqa: F401


def test_connection() -> bool:
    """Keep the original boolean connection-test interface."""
    try:
        with engine.connect() as connection:
            connection.exec_driver_sql("SELECT 1")
        return True
    except Exception as error:
        print(f"Database connection failed: {error}")
        return False


if __name__ == "__main__":
    if test_connection():
        print("ASHLOOP database connected successfully!")
        print(f"Database location: {DB_PATH}")
    else:
        print("Database connection unsuccessful.")
