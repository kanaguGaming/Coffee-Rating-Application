"""SQLite database layer for the Coffee Rating Application."""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

DEFAULT_DB_PATH = Path(__file__).resolve().parent / "coffee_votes.db"

SEED_COFFEES: list[dict[str, str]] = [
    {
        "name": "Ethiopian Yirgacheffe",
        "origin": "Ethiopia",
        "roast": "Light Roast",
        "description": "Jasmine aroma with bright bergamot and Meyer lemon notes.",
    },
    {
        "name": "Colombian Supremo",
        "origin": "Colombia",
        "roast": "Medium Roast",
        "description": "Balanced caramel sweetness with toasted hazelnut finish.",
    },
    {
        "name": "Espresso Romano",
        "origin": "Italy Blend",
        "roast": "Dark Roast",
        "description": "Velvety dark chocolate body with a crisp citrus twist.",
    },
    {
        "name": "Sumatran Mandheling",
        "origin": "Indonesia",
        "roast": "Dark Roast",
        "description": "Full-bodied and syrupy with warm spice and cocoa depth.",
    },
    {
        "name": "Costa Rican Tarrazu",
        "origin": "Costa Rica",
        "roast": "Medium Roast",
        "description": "Clean honey sweetness paired with crisp orchard apple.",
    },
    {
        "name": "Cold Brew Reserve",
        "origin": "Guatemala & Brazil",
        "roast": "Medium-Dark",
        "description": "Slow-steeped smoothness with roasted almond and molasses.",
    },
]

SORT_CLAUSES: dict[str, str] = {
    "votes": "votes DESC, id ASC",
    "name": "name COLLATE NOCASE ASC, id ASC",
    "newest": "id DESC",
}


@contextmanager
def get_connection(db_path: Path | str = DEFAULT_DB_PATH) -> Iterator[sqlite3.Connection]:
    """Open a SQLite connection configured with Row factory and auto-close."""
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    try:
        yield conn
    finally:
        conn.close()


def init_db(db_path: Path | str = DEFAULT_DB_PATH) -> None:
    """Create the items table if needed and seed initial coffee entries once."""
    db_file = Path(db_path)
    db_file.parent.mkdir(parents=True, exist_ok=True)

    with get_connection(db_file) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL UNIQUE,
                origin TEXT NOT NULL,
                roast TEXT NOT NULL,
                description TEXT NOT NULL,
                votes INTEGER NOT NULL DEFAULT 0 CHECK (votes >= 0),
                created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        existing_count = conn.execute("SELECT COUNT(*) FROM items").fetchone()[0]
        if existing_count == 0:
            conn.executemany(
                """
                INSERT INTO items (name, origin, roast, description, votes)
                VALUES (:name, :origin, :roast, :description, 0)
                """,
                SEED_COFFEES,
            )
        conn.commit()


def list_items(
    db_path: Path | str = DEFAULT_DB_PATH,
    sort_by: str = "votes",
) -> list[dict[str, Any]]:
    """Return all coffee items ordered according to sort_by."""
    order_by = SORT_CLAUSES.get(sort_by, SORT_CLAUSES["votes"])
    with get_connection(db_path) as conn:
        rows = conn.execute(
            f"SELECT id, name, origin, roast, description, votes FROM items ORDER BY {order_by}"
        ).fetchall()
    return [dict(row) for row in rows]


def get_item(db_path: Path | str = DEFAULT_DB_PATH, item_id: int = 0) -> dict[str, Any] | None:
    """Fetch a single item by primary key, or None if not found."""
    with get_connection(db_path) as conn:
        row = conn.execute(
            "SELECT id, name, origin, roast, description, votes FROM items WHERE id = ?",
            (item_id,),
        ).fetchone()
    return dict(row) if row is not None else None


def increment_vote(
    db_path: Path | str = DEFAULT_DB_PATH,
    item_id: int = 0,
) -> dict[str, Any] | None:
    """Atomically increment an item's vote count by 1 and return the updated row."""
    with get_connection(db_path) as conn:
        cursor = conn.execute(
            "UPDATE items SET votes = votes + 1 WHERE id = ?",
            (item_id,),
        )
        if cursor.rowcount == 0:
            conn.rollback()
            return None
        row = conn.execute(
            "SELECT id, name, origin, roast, description, votes FROM items WHERE id = ?",
            (item_id,),
        ).fetchone()
        conn.commit()
    return dict(row) if row is not None else None


def add_item(
    db_path: Path | str = DEFAULT_DB_PATH,
    name: str = "",
    origin: str = "",
    roast: str = "",
    description: str = "",
) -> dict[str, Any]:
    """Insert a new coffee item into the database and return it."""
    clean_name = name.strip()
    clean_origin = origin.strip() or "House Blend"
    clean_roast = roast.strip() or "Medium Roast"
    clean_description = description.strip() or "Freshly added community favorite."

    if not clean_name:
        raise ValueError("Coffee name cannot be empty.")
    if len(clean_name) > 80:
        raise ValueError("Coffee name must be 80 characters or fewer.")

    with get_connection(db_path) as conn:
        try:
            cursor = conn.execute(
                """
                INSERT INTO items (name, origin, roast, description, votes)
                VALUES (?, ?, ?, ?, 0)
                """,
                (clean_name, clean_origin, clean_roast, clean_description),
            )
            conn.commit()
        except sqlite3.IntegrityError as exc:
            conn.rollback()
            raise ValueError(f"'{clean_name}' is already on the menu.") from exc

        row = conn.execute(
            "SELECT id, name, origin, roast, description, votes FROM items WHERE id = ?",
            (cursor.lastrowid,),
        ).fetchone()
    return dict(row)
