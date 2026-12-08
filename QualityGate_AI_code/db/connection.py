"""Opens the SQLite database and creates the schema from db/schema.sql."""
import sqlite3
from pathlib import Path

REQUIRED_VIEWS = ["v_ncr_queue", "v_supplier_summary"]


def connect(database_path):
    """Open the database file (creating its folder) with rows as sqlite3.Row and foreign keys on."""
    path = Path(database_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(str(path), check_same_thread=False)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def create_schema(connection, schema_path):
    """Run schema.sql, check the required views exist and return the sorted table names."""
    script = Path(schema_path).read_text(encoding="utf-8")
    connection.executescript(script)
    connection.commit()
    views = {row[0] for row in connection.execute(
        "SELECT name FROM sqlite_master WHERE type = 'view'").fetchall()}
    for view in REQUIRED_VIEWS:
        if view not in views:
            raise ValueError(f"schema.sql does not create the view {view}")
    rows = connection.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
    ).fetchall()
    return sorted(row[0] for row in rows)
