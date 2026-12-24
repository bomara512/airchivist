import sqlite3

from crawler.models import MatchType


def find_alias(conn: sqlite3.Connection, pattern: str, match_type: str) -> tuple[int, str] | None:
    """(id, Tag name) of the include with this pattern, whichever Tag has it.

    UNIQUE(pattern, match_type) isn't enough: some patterns were saved with capitals, and a
    second, lowercase copy would give the same YouTube tag to two Tags.
    """
    row = conn.execute(
        "SELECT a.id, t.name FROM tag_aliases a JOIN tags t ON t.id = a.canonical_tag_id "
        "WHERE LOWER(a.pattern) = ? AND a.match_type = ? ORDER BY a.id",
        (pattern.strip().lower(), match_type),
    ).fetchone()
    return (row[0], row[1]) if row else None


def insert_alias(conn: sqlite3.Connection, tag_id: int, pattern: str,
                 match_type: str = MatchType.EXACT) -> int:
    """add_alias without the commit, for callers with more to do in the transaction."""
    pattern = pattern.strip().lower()
    existing = find_alias(conn, pattern, match_type)
    if existing:
        return existing[0]
    cursor = conn.execute(
        "INSERT INTO tag_aliases (pattern, match_type, canonical_tag_id) VALUES (?, ?, ?)",
        (pattern, match_type, tag_id),
    )
    assert cursor.lastrowid is not None  # always set by a successful INSERT
    return cursor.lastrowid


def add_alias(conn: sqlite3.Connection, tag_id: int, pattern: str,
              match_type: str = MatchType.EXACT) -> int:
    """Make a Tag include a YouTube tag. Takes effect on every video at once, because Tags
    are computed. If any Tag already has this include, changes nothing and returns it."""
    alias_id = insert_alias(conn, tag_id, pattern, match_type)
    conn.commit()
    return alias_id


def delete_alias(conn: sqlite3.Connection, alias_id: int) -> None:
    conn.execute("DELETE FROM tag_aliases WHERE id = ?", (alias_id,))
    conn.commit()


def edit_alias(conn: sqlite3.Connection, alias_id: int, pattern: str, match_type: str) -> bool:
    """False, changing nothing, if another include already has this pattern."""
    pattern = pattern.strip().lower()
    if conn.execute(
        "SELECT 1 FROM tag_aliases WHERE LOWER(pattern) = ? AND match_type = ? AND id != ?",
        (pattern, match_type, alias_id),
    ).fetchone():
        return False
    conn.execute(
        "UPDATE tag_aliases SET pattern = ?, match_type = ? WHERE id = ?",
        (pattern, match_type, alias_id),
    )
    conn.commit()
    return True
