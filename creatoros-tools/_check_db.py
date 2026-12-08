"""Quick check of the CreatorOS SQLite schema (Phase 1 acceptance)."""

import sqlite3

from app.db.database import init_db

if __name__ == "__main__":
    path = init_db()
    print("DB:", path)
    conn = sqlite3.connect(str(path))
    tables = [r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
    )]
    print(tables)
