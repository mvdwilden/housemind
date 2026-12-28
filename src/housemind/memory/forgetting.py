""" "Vergeet mij" (E15.6): everything of one person goes, wherever it is kept.

One place that knows every place: not a list of tables that a new table is forgotten in, but the
tables as they are – every column that says who, and every setting with someone's id in it
(audit P2-38). What is about the house stays, without the name."""

from __future__ import annotations

import json
import logging
import sqlite3
from pathlib import Path
from typing import Any

_LOGGER = logging.getLogger(__name__)

# Rows that are about this person alone: they go. Elsewhere only who did it goes.
OWN_ROWS = frozenset({"people", "conversations", "chat", "vesta_said", "presence_history"})


def who_columns(conn: sqlite3.Connection) -> dict[str, list[tuple[str, bool]]]:
    """Per table the columns that say who, and whether they may be empty."""
    found: dict[str, list[tuple[str, bool]]] = {}
    for (table,) in conn.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite%'"
    ).fetchall():
        for _, column, _, needed, _, key in conn.execute(f"PRAGMA table_info({table})").fetchall():
            if column == "user_id" or column.endswith("_by"):
                found.setdefault(table, []).append((column, not needed and not key))
    return found


def without(value: Any, user_id: str) -> Any:
    """A setting without this person: their own part of it goes, "who did it" becomes empty."""
    if isinstance(value, dict):
        mine = (user_id, f"user:{user_id}")
        return {k: without(v, user_id) for k, v in value.items() if k not in mine}
    if isinstance(value, list):
        return [without(v, user_id) for v in value if v != user_id]
    return None if value == user_id else value


def forget(conn: sqlite3.Connection, user_id: str) -> None:
    for table, columns in who_columns(conn).items():
        for column, may_be_empty in columns:
            if table in OWN_ROWS:
                sql = f"DELETE FROM {table} WHERE {column} = ?"  # noqa: S608 – names from the schema
            else:
                empty = "NULL" if may_be_empty else "''"
                sql = f"UPDATE {table} SET {column} = {empty} WHERE {column} = ?"  # noqa: S608
            conn.execute(sql, (user_id,))
    conn.execute("DELETE FROM notifications WHERE concerns = ?", (f"user:{user_id}",))
    # The words of their questions to an AI: nobody's name is at them, so all of them go; what
    # they cost stays.
    words = {c[1] for c in conn.execute("PRAGMA table_info(ai_log)").fetchall()}
    for column in sorted(words & {"sent", "received", "instruction"}):
        conn.execute(f"UPDATE ai_log SET {column} = ''")  # noqa: S608
    for key, raw in conn.execute("SELECT key, value FROM settings").fetchall():
        if user_id not in str(raw):
            continue
        cleaned = json.dumps(without(json.loads(raw), user_id))
        conn.execute("UPDATE settings SET value = ? WHERE key = ?", (cleaned, key))


def forget_in_copies(folder: Path, user_id: str) -> None:
    """The copies from before an update (E13.13) hold everything of then. A copy that cannot be
    read any more goes as a whole: a promise to a person is worth more than a broken copy."""
    for copy in folder.glob("housemind.v*.bak"):
        try:
            conn = sqlite3.connect(copy, isolation_level=None)
            try:
                conn.execute("PRAGMA journal_mode=DELETE")
                conn.execute("PRAGMA secure_delete=ON")
                conn.execute("BEGIN")
                forget(conn, user_id)
                conn.execute("COMMIT")
            finally:
                conn.close()
        except (sqlite3.Error, ValueError):
            _LOGGER.warning("A copy from before an update could not be read and is removed")
            copy.unlink(missing_ok=True)
