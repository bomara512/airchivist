"""What every connection to the library needs before use."""

import re
import sqlite3


def _regexp(pattern: str, text: str | None) -> bool:
    return bool(re.search(pattern, text or "", re.IGNORECASE))


def _compare_words(a: str, b: str) -> int:
    """Alphabetical, ignoring capitals in every alphabet, not only English as SQLite's NOCASE does."""
    x, y = a.casefold(), b.casefold()
    return (x > y) - (x < y)


def prepare_connection(conn: sqlite3.Connection) -> None:
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.create_function("regexp", 2, _regexp)
    conn.create_collation("words", _compare_words)
