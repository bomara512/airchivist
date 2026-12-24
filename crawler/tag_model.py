"""How a video's Tags are worked out. See docs/adr/0001-compute-video-tags.md.

A video's Tags are the Tags that include any of its YouTube tags, plus the ones the user
added by hand, minus the ones they removed by hand. `video_tag_computed` is the only
definition of that; read a video's Tags from it, never from `video_tags`, which holds
YouTube tags.

A leaf module, because either the crawler or the webapp may be first to open a database.
"""

import sqlite3

COMPUTED_TAGS_MIGRATION = "computed_video_tags"

# A Tag and the YouTube tag of the same name share one `tags` row; `is_canonical` marks it
# a Tag. `tag_aliases` rows are the includes. Patterns are lowercased here because some
# were saved with capitals; YouTube tag names are lowercased at ingest.
_TAG_MODEL = """
CREATE TABLE IF NOT EXISTS tag_aliases (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    pattern          TEXT    NOT NULL,
    match_type       TEXT    NOT NULL DEFAULT 'exact',
    canonical_tag_id INTEGER NOT NULL REFERENCES tags(id) ON DELETE CASCADE,
    UNIQUE(pattern, match_type)
);
CREATE TABLE IF NOT EXISTS video_tag_edits (
    video_id_fk INTEGER NOT NULL REFERENCES videos(id) ON DELETE CASCADE,
    tag_id_fk   INTEGER NOT NULL REFERENCES tags(id)   ON DELETE CASCADE,
    kind        TEXT    NOT NULL CHECK (kind IN ('added', 'removed')),
    created_at  TEXT    NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (video_id_fk, tag_id_fk)
);
CREATE TABLE IF NOT EXISTS one_off_migrations (
    name       TEXT PRIMARY KEY,
    applied_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_video_tags_tag ON video_tags(tag_id_fk);
CREATE INDEX IF NOT EXISTS idx_tag_aliases_match_type ON tag_aliases(match_type);
"""

# In creation order: the second reads the first. The match types are separate branches,
# not one OR'd join, because that OR made every page four times slower.
_VIEWS = {
    # One row per YouTube tag that gives a video a Tag. via_tag_id is that YouTube tag; it
    # equals tag_id_fk when the Tag comes from the YouTube tag of its own name. A row can
    # repeat, when the same YouTube tag is included twice.
    "video_tag_includes": """CREATE VIEW video_tag_includes AS
    SELECT vt.video_id_fk, a.canonical_tag_id AS tag_id_fk, yt.id AS via_tag_id
      FROM tag_aliases a
      JOIN tags c        ON c.id = a.canonical_tag_id AND c.is_canonical = 1
      JOIN tags yt       ON yt.name = LOWER(a.pattern)
      JOIN video_tags vt ON vt.tag_id_fk = yt.id
     WHERE a.match_type = 'exact'
    UNION ALL
    SELECT vt.video_id_fk, a.canonical_tag_id, yt.id
      FROM tag_aliases a
      JOIN tags c        ON c.id = a.canonical_tag_id AND c.is_canonical = 1
      JOIN tags yt       ON substr(yt.name, 1, length(a.pattern)) = LOWER(a.pattern)
      JOIN video_tags vt ON vt.tag_id_fk = yt.id
     WHERE a.match_type = 'prefix'
    UNION ALL
    SELECT vt.video_id_fk, a.canonical_tag_id, yt.id
      FROM tag_aliases a
      JOIN tags c        ON c.id = a.canonical_tag_id AND c.is_canonical = 1
      JOIN tags yt       ON instr(yt.name, LOWER(a.pattern)) > 0
      JOIN video_tags vt ON vt.tag_id_fk = yt.id
     WHERE a.match_type = 'contains'
    UNION ALL
    SELECT vt.video_id_fk, t.id, t.id
      FROM video_tags vt
      JOIN tags t ON t.id = vt.tag_id_fk
     WHERE t.is_canonical = 1""",
    "video_tag_computed": """CREATE VIEW video_tag_computed AS
    SELECT video_id_fk, tag_id_fk FROM video_tag_includes
    UNION
    SELECT video_id_fk, tag_id_fk FROM video_tag_edits WHERE kind = 'added'
    EXCEPT
    SELECT video_id_fk, tag_id_fk FROM video_tag_edits WHERE kind = 'removed'""",
}


def is_migration_applied(conn: sqlite3.Connection, name: str) -> bool:
    return conn.execute(
        "SELECT 1 FROM one_off_migrations WHERE name = ?", (name,)
    ).fetchone() is not None


def drop_tag_views(conn: sqlite3.Connection) -> None:
    """For schema changes SQLite refuses while a view names a column that isn't there yet."""
    for name in reversed(_VIEWS):
        conn.execute(f"DROP VIEW IF EXISTS {name}")


def _ensure_views(conn: sqlite3.Connection) -> None:
    """Create the views, replacing any an older version of this module left behind."""
    current = dict(conn.execute("SELECT name, sql FROM sqlite_master WHERE type = 'view'").fetchall())
    if all(current.get(name) == sql for name, sql in _VIEWS.items()):
        return
    # One transaction, so a page loading meanwhile never finds a view missing.
    conn.execute("BEGIN IMMEDIATE")
    drop_tag_views(conn)
    for sql in _VIEWS.values():
        conn.execute(sql)
    conn.commit()


def ensure_tag_model(conn: sqlite3.Connection) -> None:
    """Create the tag tables and views. Needs the crawler's base tables; idempotent."""
    conn.executescript(_TAG_MODEL)  # also commits, so _ensure_views can BEGIN
    _ensure_views(conn)
    # A database with no links has no stored copies to convert. Recording that now stops
    # a later switch-over from deleting real YouTube tag links as if they were copies.
    if (not is_migration_applied(conn, COMPUTED_TAGS_MIGRATION)
            and conn.execute("SELECT 1 FROM video_tags LIMIT 1").fetchone() is None):
        conn.execute(
            "INSERT INTO one_off_migrations (name) VALUES (?)", (COMPUTED_TAGS_MIGRATION,)
        )
    conn.commit()
