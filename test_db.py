"""Run this file on its own to test the backend/database connection."""
from database.connection import DB_PATH, test_connection

ok, message = test_connection()

print("=" * 50)
print("ASHLOOP 2.0 - Database Test")
print("=" * 50)
print(f"Database file : {DB_PATH}")
print(f"Status        : {'PASS' if ok else 'FAIL'}")
print(f"Details       : {message}")
print("=" * 50)