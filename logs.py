import sqlite3
import time
import os

DB_PATH = os.path.join(os.path.dirname(__file__), "zhibohk.db")


def init_logs_table():
    conn = sqlite3.connect(DB_PATH)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS logs (
            id INTEGER PRIMARY KEY,
            level TEXT NOT NULL DEFAULT 'INFO',
            category TEXT NOT NULL,
            message TEXT NOT NULL,
            created_at REAL NOT NULL
        )
    """)
    conn.execute("""
        CREATE INDEX IF NOT EXISTS idx_logs_created ON logs(created_at DESC)
    """)
    conn.commit()
    conn.close()


def add_log(category, message, level="INFO"):
    conn = sqlite3.connect(DB_PATH)
    conn.execute(
        "INSERT INTO logs (level, category, message, created_at) VALUES (?, ?, ?, ?)",
        (level, category, message, time.time())
    )
    conn.commit()
    conn.close()


def get_logs(limit=50, offset=0, category=None, start_date=None, end_date=None):
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    where = []
    params = []
    if category:
        where.append("category=?")
        params.append(category)
    if start_date:
        where.append("created_at>=?")
        params.append(start_date)
    if end_date:
        where.append("created_at<?")
        params.append(end_date)
    where_clause = (" WHERE " + " AND ".join(where)) if where else ""
    total = conn.execute(f"SELECT COUNT(*) FROM logs{where_clause}", params).fetchone()[0]
    rows = conn.execute(
        f"SELECT * FROM logs{where_clause} ORDER BY created_at DESC LIMIT ? OFFSET ?",
        params + [limit, offset]
    ).fetchall()
    conn.close()
    result = []
    for r in rows:
        result.append({
            "id": r["id"],
            "level": r["level"],
            "category": r["category"],
            "message": r["message"],
            "created_at": r["created_at"],
        })
    return result, total


def clean_logs(days=30):
    conn = sqlite3.connect(DB_PATH)
    cutoff = time.time() - days * 86400
    conn.execute("DELETE FROM logs WHERE created_at<?", (cutoff,))
    conn.commit()
    conn.close()
