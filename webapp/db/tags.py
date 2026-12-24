import sqlite3

from webapp.db.aliases import insert_alias
from webapp.db.groups import get_tag_groups


def _inserted_id(cursor: sqlite3.Cursor) -> int:
    """The rowid an INSERT just created.

    sqlite3 types `lastrowid` as `int | None` because it is None on a cursor that
    has not run an INSERT. Unwrapping it here rather than at each call site keeps
    `create_tag`/`create_canonical_tag` honestly typed as returning `int`.
    """
    if cursor.lastrowid is None:
        raise RuntimeError("INSERT produced no rowid")
    return cursor.lastrowid


def get_all_tags(conn: sqlite3.Connection) -> list[dict]:
    rows = conn.execute("""
        SELECT t.id, t.name, COUNT(vt.video_id_fk) as video_count
        FROM tags t
        LEFT JOIN video_tags vt ON vt.tag_id_fk = t.id
        GROUP BY t.id, t.name
    """).fetchall()
    return [dict(r) for r in rows]


def get_tag_id_by_name(conn: sqlite3.Connection, name: str) -> int | None:
    """The `tags.id` for an exact tag name, or None if no such tag exists."""
    row = conn.execute("SELECT id FROM tags WHERE name = ?", (name,)).fetchone()
    return row[0] if row else None


def get_tags_for_video(conn: sqlite3.Connection, video_id: str) -> list[str]:
    rows = conn.execute("""
        SELECT t.name FROM tags t
        JOIN video_tags vt ON vt.tag_id_fk = t.id
        JOIN videos v ON v.id = vt.video_id_fk
        WHERE v.video_id = ?
    """, (video_id,)).fetchall()
    return [r[0] for r in rows]


def get_canonical_tags_for_video(conn: sqlite3.Connection, video_id: str) -> list[str]:
    """The video's Tags, as its card shows them. get_tags_for_video is its YouTube tags."""
    rows = conn.execute("""
        SELECT t.name FROM tags t
        JOIN video_tag_computed vt ON vt.tag_id_fk = t.id
        JOIN videos v ON v.id = vt.video_id_fk
        WHERE v.video_id = ?
    """, (video_id,)).fetchall()
    return [r[0] for r in rows]


def create_tag(conn: sqlite3.Connection, name: str) -> int:
    name = name.strip().lower()
    existing = conn.execute("SELECT id FROM tags WHERE name = ?", (name,)).fetchone()
    if existing:
        return existing[0]
    cursor = conn.execute("INSERT INTO tags (name) VALUES (?)", (name,))
    conn.commit()
    return _inserted_id(cursor)


def _stop_being_a_tag(conn: sqlite3.Connection, tag_id: int) -> None:
    """Never deletes the row: it is also the YouTube tag of that name, and deleting it
    would take that YouTube tag off every video."""
    conn.execute("DELETE FROM tag_aliases WHERE canonical_tag_id = ?", (tag_id,))
    conn.execute("DELETE FROM video_tag_edits WHERE tag_id_fk = ?", (tag_id,))
    conn.execute("DELETE FROM tag_group_members WHERE canonical_tag_id = ?", (tag_id,))
    conn.execute("UPDATE tags SET is_canonical = 0 WHERE id = ?", (tag_id,))


def delete_tag(conn: sqlite3.Connection, tag_id: int) -> None:
    """Delete a Tag with its includes and hand edits. Its YouTube tags become unsorted."""
    _stop_being_a_tag(conn, tag_id)
    conn.commit()


def merge_tags(conn: sqlite3.Connection, source_id: int, target_id: int) -> None:
    """Fold one Tag into another, which takes over its includes, name and hand edits.

    A third Tag that also includes the source's name keeps it, so no video loses that Tag.
    If only the third Tag includes it, the target can't, and merging is refused.
    """
    names = dict(conn.execute(
        "SELECT id, name FROM tags WHERE is_canonical = 1 AND id IN (?, ?)", (source_id, target_id)
    ).fetchall())
    if len(names) != 2:
        raise ValueError("merging needs two different Tags")
    source_name = names[source_id]
    owners = conn.execute(
        "SELECT a.canonical_tag_id, t.name FROM tag_aliases a JOIN tags t ON t.id = a.canonical_tag_id "
        "WHERE a.match_type = 'exact' AND LOWER(a.pattern) = ?", (source_name,),
    ).fetchall()
    if owners and not {source_id, target_id} & {o[0] for o in owners}:
        raise ValueError(f"'{owners[0][1]}' already includes '{source_name}'; settle that first")
    with conn:  # all or nothing
        # A video that shows the target keeps showing it, so hand-removing the source from
        # that video must not carry over. Decided first, while both still are Tags.
        conn.execute("""
            DELETE FROM video_tag_edits
             WHERE tag_id_fk = ? AND kind = 'removed' AND video_id_fk IN
                   (SELECT video_id_fk FROM video_tag_computed WHERE tag_id_fk = ?)
        """, (source_id, target_id))
        conn.execute(
            "UPDATE OR IGNORE video_tag_edits SET tag_id_fk = ? WHERE tag_id_fk = ?",
            (target_id, source_id),
        )
        conn.execute(
            "UPDATE tag_aliases SET canonical_tag_id = ? WHERE canonical_tag_id = ?",
            (target_id, source_id),
        )
        # Both may have had the same include, differing in case.
        conn.execute("""
            DELETE FROM tag_aliases WHERE canonical_tag_id = ? AND id NOT IN (
                SELECT MIN(id) FROM tag_aliases WHERE canonical_tag_id = ?
                 GROUP BY LOWER(pattern), match_type)
        """, (target_id, target_id))
        insert_alias(conn, target_id, source_name)
        conn.execute("""
            INSERT INTO tag_group_members (group_id, canonical_tag_id)
            SELECT group_id, ? FROM tag_group_members
             WHERE canonical_tag_id = ?
               AND NOT EXISTS (SELECT 1 FROM tag_group_members WHERE canonical_tag_id = ?)
             LIMIT 1
        """, (target_id, source_id, target_id))
        _stop_being_a_tag(conn, source_id)


def _record_hand_edit(conn: sqlite3.Connection, video_id: str, tag_id: int, *, shown: bool) -> None:
    video = conn.execute("SELECT id FROM videos WHERE video_id = ?", (video_id,)).fetchone()
    if not video:
        return
    pair = (video[0], tag_id)
    conn.execute("DELETE FROM video_tag_edits WHERE video_id_fk = ? AND tag_id_fk = ?", pair)
    # What do the includes say on their own? An edit is only needed to overrule them.
    given = conn.execute(
        "SELECT 1 FROM video_tag_includes WHERE video_id_fk = ? AND tag_id_fk = ?", pair
    ).fetchone() is not None
    if given != shown:
        conn.execute(
            "INSERT INTO video_tag_edits (video_id_fk, tag_id_fk, kind) VALUES (?, ?, ?)",
            (*pair, "added" if shown else "removed"),
        )
    conn.commit()


def add_video_tag(conn: sqlite3.Connection, video_id: str, tag_id: int) -> None:
    """Show a Tag on one video, by hand. For a video's YouTube tags use link_youtube_tag."""
    tag = conn.execute("SELECT is_canonical FROM tags WHERE id = ?", (tag_id,)).fetchone()
    if not tag or not tag[0]:
        raise ValueError(f"not a Tag: {tag_id}")
    _record_hand_edit(conn, video_id, tag_id, shown=True)


def remove_video_tag(conn: sqlite3.Connection, video_id: str, tag_id: int) -> None:
    """Stop showing a Tag on one video, by hand. Sticks whatever the includes say later."""
    _record_hand_edit(conn, video_id, tag_id, shown=False)


def link_youtube_tag(conn: sqlite3.Connection, video_id: str, name: str) -> None:
    """Record that YouTube tagged a video with `name`."""
    name = name.strip().lower()
    if not name:
        return
    conn.execute(
        "INSERT OR IGNORE INTO video_tags (video_id_fk, tag_id_fk) "
        "SELECT id, ? FROM videos WHERE video_id = ?",
        (create_tag(conn, name), video_id),
    )
    conn.commit()


def mark_tag_noise(conn: sqlite3.Connection, tag_name: str) -> None:
    conn.execute("UPDATE tags SET is_noise = 1 WHERE name = ?", (tag_name,))
    conn.commit()


def mark_tags_noise_bulk(conn: sqlite3.Connection, tag_names: list[str]) -> int:
    if not tag_names:
        return 0
    ph = ",".join("?" * len(tag_names))
    cur = conn.execute(f"UPDATE tags SET is_noise = 1 WHERE name IN ({ph})", tag_names)
    conn.commit()
    return cur.rowcount


def get_video_titles_for_tag(
    conn: sqlite3.Connection,
    tag_name: str,
    limit: int = 10,
) -> list[str]:
    rows = conn.execute("""
        SELECT v.title
        FROM videos v
        JOIN video_tags vt ON vt.video_id_fk = v.id
        JOIN tags t ON t.id = vt.tag_id_fk
        WHERE t.name = ? AND v.title IS NOT NULL
        ORDER BY v.yt_view_count DESC
        LIMIT ?
    """, (tag_name, limit)).fetchall()
    return [r[0] for r in rows]


def get_related_unclassified_tags(
    conn: sqlite3.Connection,
    tag_name: str,
    limit: int = 20,
) -> list[dict]:
    """Return unclassified tags that co-occur most often with tag_name on the same videos."""
    rows = conn.execute("""
        SELECT t2.name, COUNT(DISTINCT vt2.video_id_fk) AS shared
        FROM video_tags vt1
        JOIN tags t1 ON t1.id = vt1.tag_id_fk
        JOIN video_tags vt2 ON vt2.video_id_fk = vt1.video_id_fk
        JOIN tags t2 ON t2.id = vt2.tag_id_fk
        WHERE t1.name = ?
          AND t2.id != t1.id
          AND t2.is_canonical = 0
          AND t2.is_noise = 0
          AND t2.name NOT IN (SELECT LOWER(pattern) FROM tag_aliases)
        GROUP BY t2.id, t2.name
        ORDER BY shared DESC, t2.name COLLATE NOCASE ASC
        LIMIT ?
    """, (tag_name, limit)).fetchall()
    return [{"name": r["name"], "shared": r["shared"]} for r in rows]


def get_unclassified_tags(
    conn: sqlite3.Connection,
    max_tags: int = 1000,
    min_videos: int = 2,
) -> tuple[list, int]:
    """Return (tags, total_count) for non-canonical, non-aliased, non-noise tags ordered by usage."""
    base = """
        FROM tags t
        JOIN video_tags vt ON vt.tag_id_fk = t.id
        WHERE t.is_canonical = 0
          AND t.is_noise = 0
          AND LOWER(t.name) NOT IN (SELECT LOWER(pattern) FROM tag_aliases)
        GROUP BY t.id, t.name
        HAVING COUNT(vt.video_id_fk) >= ?
    """
    total = conn.execute("SELECT COUNT(*) FROM (" + "SELECT t.id " + base + ")", (min_videos,)).fetchone()[0]
    rows = conn.execute("""
        SELECT t.name, COUNT(vt.video_id_fk) as video_count
    """ + base + """
        ORDER BY video_count DESC, t.name COLLATE NOCASE ASC
        LIMIT ?
    """, (min_videos, max_tags)).fetchall()
    return [{"name": r[0], "video_count": r[1]} for r in rows], total


def get_canonical_tags_for_filter(conn: sqlite3.Connection) -> list[str]:
    rows = conn.execute("""
        SELECT t.name
        FROM tags t
        JOIN video_tag_computed vt ON vt.tag_id_fk = t.id
        WHERE t.is_canonical = 1
        GROUP BY t.id, t.name
        ORDER BY t.name
    """).fetchall()
    return [r[0] for r in rows]


def get_canonical_tags_for_filter_grouped(conn: sqlite3.Connection) -> list[dict]:
    """Returns [{name, tags}] for optgroup rendering. Last entry has name=None for ungrouped tags."""
    all_canonical = conn.execute("""
        SELECT t.id, t.name
        FROM tags t
        JOIN video_tag_computed vt ON vt.tag_id_fk = t.id
        WHERE t.is_canonical = 1
        GROUP BY t.id, t.name
        ORDER BY t.name
    """).fetchall()
    id_to_name = {r["id"]: r["name"] for r in all_canonical}
    all_ids = set(id_to_name)

    groups = get_tag_groups(conn)
    grouped_ids: set[int] = set()
    result = []
    for g in groups:
        tag_names = []
        for m in g["members"]:
            if m["id"] in all_ids:
                tag_names.append(m["name"])
                grouped_ids.add(m["id"])
        if tag_names:
            result.append({"name": g["name"], "tags": sorted(tag_names)})

    ungrouped = sorted(id_to_name[tid] for tid in all_ids if tid not in grouped_ids)
    if ungrouped:
        result.append({"name": None, "tags": ungrouped})
    return result


def get_canonical_tags(conn: sqlite3.Connection) -> list[dict]:
    tags = conn.execute("""
        SELECT t.id, t.name, COUNT(DISTINCT vt.video_id_fk) as video_count
        FROM tags t
        LEFT JOIN video_tag_computed vt ON vt.tag_id_fk = t.id
        WHERE t.is_canonical = 1
        GROUP BY t.id, t.name
        ORDER BY t.name
    """).fetchall()
    result = []
    for tag in tags:
        aliases = conn.execute(
            "SELECT id, pattern, match_type FROM tag_aliases WHERE canonical_tag_id = ? ORDER BY pattern",
            (tag["id"],),
        ).fetchall()
        result.append({
            "id": tag["id"],
            "name": tag["name"],
            "video_count": tag["video_count"],
            "aliases": [dict(a) for a in aliases],
        })
    return result


def create_canonical_tag(conn: sqlite3.Connection, name: str) -> int:
    name = name.strip().lower()
    existing = conn.execute("SELECT id FROM tags WHERE name = ?", (name,)).fetchone()
    if existing:
        conn.execute("UPDATE tags SET is_canonical = 1 WHERE id = ?", (existing[0],))
        conn.commit()
        return existing[0]
    cursor = conn.execute("INSERT INTO tags (name, is_canonical) VALUES (?, 1)", (name,))
    conn.commit()
    return _inserted_id(cursor)


def collapse_case_variants(conn: sqlite3.Connection) -> int:
    """Merge tag rows that differ only in case into a single lowercase row.

    Winner selection per group: canonical tag > most video associations > lowest id.
    Returns the number of tag rows deleted.
    """
    groups = conn.execute("""
        SELECT LOWER(name) AS low, GROUP_CONCAT(id) AS id_list
        FROM tags
        GROUP BY LOWER(name)
        HAVING COUNT(*) > 1
    """).fetchall()

    if not groups:
        return 0

    deleted = 0
    for group in groups:
        low = group[0]
        ids = [int(x) for x in group[1].split(",")]

        candidates = conn.execute("""
            SELECT t.id, COUNT(vt.video_id_fk) AS vc
            FROM tags t
            LEFT JOIN video_tags vt ON vt.tag_id_fk = t.id
            WHERE t.id IN ({ph})
            GROUP BY t.id
            ORDER BY t.is_canonical DESC, vc DESC, t.id ASC
        """.format(ph=",".join("?" * len(ids))), ids).fetchall()

        winner_id = candidates[0][0]
        loser_ids = [c[0] for c in candidates[1:]]

        for loser_id in loser_ids:
            conn.execute("""
                INSERT OR IGNORE INTO video_tags (video_id_fk, tag_id_fk)
                SELECT video_id_fk, ? FROM video_tags WHERE tag_id_fk = ?
            """, (winner_id, loser_id))
            conn.execute("""
                UPDATE OR IGNORE tag_aliases SET canonical_tag_id = ?
                WHERE canonical_tag_id = ?
            """, (winner_id, loser_id))
            conn.execute("""
                INSERT OR IGNORE INTO tag_group_members (group_id, canonical_tag_id)
                SELECT group_id, ? FROM tag_group_members WHERE canonical_tag_id = ?
            """, (winner_id, loser_id))
            conn.execute(
                "UPDATE OR IGNORE video_tag_edits SET tag_id_fk = ? WHERE tag_id_fk = ?",
                (winner_id, loser_id),
            )
            conn.execute("DELETE FROM tags WHERE id = ?", (loser_id,))
            deleted += 1

        conn.execute("UPDATE tags SET name = ? WHERE id = ?", (low, winner_id))

    # Lowercase any remaining single-variant mixed-case names (safe after dedup above)
    conn.execute("UPDATE tags SET name = LOWER(name) WHERE name != LOWER(name)")
    conn.commit()
    return deleted
