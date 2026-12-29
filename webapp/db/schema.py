import sqlite3

from crawler.tag_model import drop_tag_views, ensure_tag_model, is_migration_applied

_TAG_PAGE_MIGRATION = "tag_page"

# Turned-down suggestions were kept as names, which a rename orphaned. Ones for a Tag that
# no longer exists, or that has included the YouTube tag anyway since, are dropped. A
# YouTube tag that gives videos a Tag isn't ignored, whatever its mark says.
_TAG_PAGE_STEPS = [
    """INSERT OR IGNORE INTO tag_exclusions (tag_id_fk, youtube_tag_id_fk)
       SELECT t.id, y.id FROM llm_suggestion_rejections r
         JOIN tags t ON t.name = LOWER(r.canonical) AND t.is_canonical = 1
         JOIN tags y ON y.name = LOWER(r.member_tag) AND y.id != t.id
        WHERE NOT EXISTS (SELECT 1 FROM tag_aliases a
                           WHERE a.canonical_tag_id = t.id AND LOWER(a.pattern) = y.name)""",
    """UPDATE tags SET is_noise = 0
        WHERE is_noise = 1 AND (is_canonical = 1 OR name IN (SELECT LOWER(pattern) FROM tag_aliases))""",
    "DROP TABLE llm_suggestion_rejections",
    "DROP TABLE IF EXISTS llm_suggestions",
]


def _migrate_to_tag_page(conn: sqlite3.Connection) -> None:
    if is_migration_applied(conn, _TAG_PAGE_MIGRATION):
        return
    # The oldest databases, and new ones, have no such table.
    conn.execute("CREATE TABLE IF NOT EXISTS llm_suggestion_rejections (member_tag TEXT, canonical TEXT)")
    with conn:
        conn.execute("INSERT INTO one_off_migrations (name) VALUES (?)", (_TAG_PAGE_MIGRATION,))
        for step in _TAG_PAGE_STEPS:
            conn.execute(step)


def init_webapp_tables(db_path: str) -> None:
    conn = sqlite3.connect(db_path)
    conn.execute("PRAGMA foreign_keys = ON")
    # WAL so a background crawler refresh never blocks a page load. Persistent —
    # one successful application converts the file for good. Applied here AND in
    # crawler/datastore.py because either may be the first to open a given
    # database; the second call is a no-op.
    conn.execute("PRAGMA journal_mode = WAL")
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS watch_later (
            id         INTEGER PRIMARY KEY AUTOINCREMENT,
            video_id_fk INTEGER NOT NULL REFERENCES videos(id) ON DELETE CASCADE,
            position   INTEGER NOT NULL,
            added_at   TEXT NOT NULL,
            UNIQUE(video_id_fk)
        );
        CREATE TABLE IF NOT EXISTS rediscover_shelf (
            id         INTEGER PRIMARY KEY AUTOINCREMENT,
            generated_at TEXT NOT NULL,
            expires_at   TEXT NOT NULL,
            pool         TEXT NOT NULL,
            video_ids    TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS video_tags (
            video_id_fk INTEGER NOT NULL REFERENCES videos(id) ON DELETE CASCADE,
            tag_id_fk   INTEGER NOT NULL REFERENCES tags(id)   ON DELETE CASCADE,
            PRIMARY KEY (video_id_fk, tag_id_fk)
        );
        CREATE TABLE IF NOT EXISTS tag_exclusions (
            tag_id_fk         INTEGER NOT NULL REFERENCES tags(id) ON DELETE CASCADE,
            youtube_tag_id_fk INTEGER NOT NULL REFERENCES tags(id) ON DELETE CASCADE,
            created_at        TEXT    NOT NULL DEFAULT (datetime('now')),
            PRIMARY KEY (tag_id_fk, youtube_tag_id_fk)
        );
        CREATE INDEX IF NOT EXISTS idx_tag_exclusions_youtube_tag ON tag_exclusions(youtube_tag_id_fk);
        CREATE TABLE IF NOT EXISTS tag_suggestions (
            youtube_tag_id_fk INTEGER PRIMARY KEY REFERENCES tags(id) ON DELETE CASCADE,
            kind              TEXT    NOT NULL CHECK (kind IN ('tag', 'new', 'ignore', 'none')),
            tag_id_fk         INTEGER REFERENCES tags(id) ON DELETE CASCADE,
            new_name          TEXT,
            created_at        TEXT    NOT NULL DEFAULT (datetime('now'))
        );
        CREATE TABLE IF NOT EXISTS tag_groups (
            id         INTEGER PRIMARY KEY AUTOINCREMENT,
            name       TEXT    NOT NULL UNIQUE,
            sort_order INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS tag_group_members (
            group_id         INTEGER NOT NULL REFERENCES tag_groups(id) ON DELETE CASCADE,
            canonical_tag_id INTEGER NOT NULL REFERENCES tags(id)       ON DELETE CASCADE,
            PRIMARY KEY (group_id, canonical_tag_id)
        );
        CREATE TABLE IF NOT EXISTS channels (
            channel_id       TEXT PRIMARY KEY,
            channel_name     TEXT NOT NULL,
            channel_url      TEXT NOT NULL,
            description      TEXT,
            subscriber_count INTEGER,
            thumbnail_url    TEXT,
            source_url       TEXT,
            handle           TEXT,
            fetch_error      TEXT,
            fetch_status     TEXT NOT NULL DEFAULT 'ok',
            date_added       TEXT NOT NULL DEFAULT (date('now'))
        );
    """)
    # One-time cleanup for pre-existing databases: drop tag_keywords.
    #
    # The table was designed to hold extra search terms per tag, but its only UI
    # (`tag_detail.html`) was deleted, which left `set_tag_keywords` with no callers —
    # so from then on nothing in the app could write a row, the table stayed
    # permanently empty, and the search join against it could never match. Removed
    # entirely on 2026-09-25 rather than left as an orphan table nothing reads.
    #
    # Guarded on emptiness: nothing in the app can produce such a row, so if one
    # exists it predates the removal, and a startup the user didn't ask for is no
    # place to destroy data. Such a table is left alone (and unread) for them.
    try:
        if conn.execute("SELECT COUNT(*) FROM tag_keywords").fetchone()[0] == 0:
            conn.execute("DROP TABLE tag_keywords")
            conn.commit()
    except sqlite3.OperationalError:
        pass  # already dropped, or a fresh DB that never had it

    # One-time renames for pre-existing databases. These run before the ADD COLUMN loop
    # below, so that it sees a freshly renamed column as already there. Checked rather than
    # tried: SQLite also refuses a rename while a tag view names a column this database
    # doesn't have yet, and swallowing that error would lose every favorite. ensure_tag_model
    # recreates the views below.
    for table, old, new in [("videos", "is_favourite", "is_favorite"), ("channels", "is_starred", "is_favorite")]:
        columns = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
        if old not in columns:
            continue
        drop_tag_views(conn)
        if new in columns:
            conn.execute(f"UPDATE {table} SET {new} = 1 WHERE {old} = 1")
            conn.execute(f"ALTER TABLE {table} DROP COLUMN {old}")
        else:
            conn.execute(f"ALTER TABLE {table} RENAME COLUMN {old} TO {new}")
        conn.commit()

    for col, ddl in [
        ("is_canonical", "ALTER TABLE tags     ADD COLUMN is_canonical BOOLEAN NOT NULL DEFAULT 0"),
        ("is_noise",     "ALTER TABLE tags     ADD COLUMN is_noise     BOOLEAN NOT NULL DEFAULT 0"),
        ("is_hidden",    "ALTER TABLE videos   ADD COLUMN is_hidden    BOOLEAN NOT NULL DEFAULT 0"),
        ("date_hidden",   "ALTER TABLE videos  ADD COLUMN date_hidden   TEXT"),
        ("is_favorite",   "ALTER TABLE videos  ADD COLUMN is_favorite   BOOLEAN NOT NULL DEFAULT 0"),
        ("source_url",    "ALTER TABLE channels ADD COLUMN source_url   TEXT"),
        ("handle",        "ALTER TABLE channels ADD COLUMN handle       TEXT"),
        ("is_favorite",   "ALTER TABLE channels ADD COLUMN is_favorite  BOOLEAN NOT NULL DEFAULT 0"),
        ("is_hidden",     "ALTER TABLE channels ADD COLUMN is_hidden    BOOLEAN NOT NULL DEFAULT 0"),
        ("date_hidden",   "ALTER TABLE channels ADD COLUMN date_hidden  TEXT"),
        ("date_last_opened",   "ALTER TABLE channels ADD COLUMN date_last_opened   TEXT"),
        # See channel_explore.py for these two.
        ("date_last_explored", "ALTER TABLE channels ADD COLUMN date_last_explored TEXT"),
        ("explore_since",      "ALTER TABLE channels ADD COLUMN explore_since      TEXT"),
    ]:
        try:
            conn.execute(ddl)
            conn.commit()
        except sqlite3.OperationalError:
            pass  # column already exists
    conn.commit()

    # is_watched: add column + one-time backfill from personal_view_count.
    # The backfill runs ONLY when the ALTER succeeds (first migration). On later
    # startups the ALTER raises OperationalError and we skip it, so a video the
    # user later marks unwatched is never silently re-marked watched on restart.
    try:
        conn.execute("ALTER TABLE videos ADD COLUMN is_watched BOOLEAN NOT NULL DEFAULT 0")
        conn.execute("UPDATE videos SET is_watched = 1 WHERE personal_view_count > 0")
        conn.commit()
    except sqlite3.OperationalError:
        pass  # column already exists; backfill already ran once

    # Last, so the views see every column the steps above add.
    ensure_tag_model(conn)
    try:
        _migrate_to_tag_page(conn)
    finally:
        conn.close()
