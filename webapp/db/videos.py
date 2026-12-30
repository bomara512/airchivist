import json
import random
import re
import sqlite3
from datetime import UTC, datetime, timedelta
from typing import Any

from crawler.models import FetchStatus
from webapp.db.channels import count_channels
from webapp.db.tags import link_youtube_tag
from webapp.timeutil import as_utc

ALLOWED_SORT_COLUMNS = frozenset({
    'title', 'channel_name', 'yt_view_count', 'personal_view_count',
    'date_added', 'date_last_viewed', 'date_published',
})
ALLOWED_SORT_DIRS = frozenset({'asc', 'desc'})

# Filter presets. Keep the keys/values in sync with the duration/added_within <select> options in webapp/templates/index.html.
_DURATION_BUCKETS = {
    "short": "v.duration_seconds < 300",
    "medium": "v.duration_seconds >= 300 AND v.duration_seconds < 1200",
    "long": "v.duration_seconds >= 1200",
}
_ADDED_WITHIN_DAYS = frozenset({7, 30, 90, 365})

# Values the ?fetch_status= filter accepts. "dead" is the useful one — "show me
# everything that is no longer watchable" — and the three concrete statuses let the
# user narrow further. Keep in sync with the <select> in webapp/templates/index.html
# and with FetchStatusFilter in webapp/video_filters.py.
_FETCH_STATUS_CLAUSES = {
    "ok": "v.fetch_status = 'ok'",
    # COALESCE, not a bare `!= 'ok'`: SQL three-valued logic makes
    # `NULL != 'ok'` evaluate to NULL, not true, so a row whose status was never
    # written would be excluded from "dead" *and* from the default "ok" view —
    # unreachable from the main list by any filter.
    "dead": "COALESCE(v.fetch_status, '') != 'ok'",
    "deleted": "v.fetch_status = 'deleted'",
    "private": "v.fetch_status = 'private'",
    "error": "v.fetch_status = 'error'",
}

# Shared SQL for "a video row plus its Tag names". Every query using these GROUPs
# BY v.id, so GROUP_CONCAT collapses the joined rows into one comma-separated
# column — NULL when the video has no Tags, which _to_video_dicts normalizes to "".
_TAGS_SELECT = "GROUP_CONCAT(t.name) AS tags"
_TAGS_JOIN = """
        LEFT JOIN video_tag_computed vt ON vt.video_id_fk = v.id
        LEFT JOIN tags t ON t.id = vt.tag_id_fk
"""


def _video_pk(conn: sqlite3.Connection, video_id: str) -> int | None:
    """The `videos.id` surrogate key for a YouTube video ID, or None if absent."""
    row = conn.execute("SELECT id FROM videos WHERE video_id = ?", (video_id,)).fetchone()
    return row[0] if row else None


def _to_video_dicts(rows) -> list[dict]:
    """Row objects to plain dicts, with a NULL `tags` column normalized to "", and otherwise sorted."""
    result = []
    for row in rows:
        d = dict(row)
        d["tags"] = ",".join(sorted((d.get("tags") or "").split(",")))
        result.append(d)
    return result


def _build_where(*, channel=None, tag=None, search=None, favorites_only=False,
                 unwatched_only=False, duration=None, added_within=None,
                 fetch_status=None):
    params = []
    # The status clause is REPLACED, not appended to: the default "only watchable
    # videos" view is itself a fetch_status filter, so appending would produce
    # `fetch_status = 'ok' AND fetch_status = 'deleted'` and always match nothing.
    if fetch_status is not None:
        if fetch_status not in _FETCH_STATUS_CLAUSES:
            raise ValueError(f"Invalid fetch_status: {fetch_status!r}")
        status_clause = _FETCH_STATUS_CLAUSES[fetch_status]
    else:
        status_clause = _FETCH_STATUS_CLAUSES["ok"]
    clauses = [status_clause, "v.is_hidden = 0"]
    if channel:
        # By name, plus everything else from that channel: one renamed on YouTube has its old
        # name on some videos and its new one on others.
        clauses.append("(v.channel_name = ? OR v.channel_id IN "
                       "(SELECT channel_id FROM videos WHERE channel_name = ? AND channel_id != ''))")
        params += [channel, channel]
    if tag:
        clauses.append(
            "v.id IN (SELECT video_id_fk FROM video_tag_computed "
            "WHERE tag_id_fk = (SELECT id FROM tags WHERE name = ?))"
        )
        params.append(tag)
    if search:
        pattern = r'\b' + re.escape(search)
        clauses.append(
            "(REGEXP(?, v.title) OR REGEXP(?, v.description)"
            # YouTube tags as well as Tags: a search may name either.
            " OR v.id IN (SELECT vt.video_id_fk FROM video_tags vt"
            "             JOIN tags t ON t.id = vt.tag_id_fk"
            "             WHERE t.is_canonical = 0 AND REGEXP(?, t.name))"
            " OR v.id IN (SELECT vt.video_id_fk FROM video_tag_computed vt"
            "             JOIN tags t ON t.id = vt.tag_id_fk WHERE REGEXP(?, t.name)))"
        )
        params.extend([pattern] * 4)
    if favorites_only:
        clauses.append("v.is_favorite = 1")
    if unwatched_only:
        clauses.append("v.personal_view_count = 0")
    if duration is not None:
        if duration not in _DURATION_BUCKETS:
            raise ValueError(f"Invalid duration: {duration!r}")
        clauses.append(f"({_DURATION_BUCKETS[duration]})")
    if added_within is not None:
        if added_within not in _ADDED_WITHIN_DAYS:
            raise ValueError(f"Invalid added_within: {added_within!r}")
        clauses.append("v.date_added >= date('now', ?)")
        params.append(f"-{added_within} days")
    where_sql = ("WHERE " + " AND ".join(clauses)) if clauses else ""
    return where_sql, params


def get_all_videos(
    conn: sqlite3.Connection,
    sort_by: str = 'date_added',
    sort_dir: str = 'desc',
    channel: str | None = None,
    tag: str | None = None,
    search: str | None = None,
    page: int = 1,
    page_size: int | None = None,
    group: str | None = None,
    favorites_only: bool = False,
    unwatched_only: bool = False,
    unwatched_first: bool = False,
    duration: str | None = None,
    added_within: int | None = None,
    fetch_status: str | None = None,
) -> list[dict]:
    if sort_by not in ALLOWED_SORT_COLUMNS:
        raise ValueError(f"Invalid sort_by: {sort_by!r}")
    if sort_dir not in ALLOWED_SORT_DIRS:
        raise ValueError(f"Invalid sort_dir: {sort_dir!r}")

    where_sql, params = _build_where(
        channel=channel, tag=tag, search=search, favorites_only=favorites_only,
        unwatched_only=unwatched_only, duration=duration, added_within=added_within,
        fetch_status=fetch_status,
    )

    limit_sql = ""
    if page_size is not None:
        limit_sql = "LIMIT ? OFFSET ?"
        params = params + [page_size, (page - 1) * page_size]

    order_sql = f"v.{sort_by} {sort_dir}"
    if group == "channel":
        order_sql = f"v.channel_name ASC, {order_sql}"
    if unwatched_first:
        order_sql = f"v.personal_view_count > 0, {order_sql}"

    sql = f"""
        SELECT v.*, {_TAGS_SELECT}
        FROM videos v
        {_TAGS_JOIN}
        {where_sql}
        GROUP BY v.id
        ORDER BY {order_sql}
        {limit_sql}
    """
    return _to_video_dicts(conn.execute(sql, params).fetchall())


def count_videos(
    conn: sqlite3.Connection,
    channel: str | None = None,
    tag: str | None = None,
    search: str | None = None,
    favorites_only: bool = False,
    unwatched_only: bool = False,
    duration: str | None = None,
    added_within: int | None = None,
    fetch_status: str | None = None,
) -> int:
    where_sql, params = _build_where(
        channel=channel, tag=tag, search=search, favorites_only=favorites_only,
        unwatched_only=unwatched_only, duration=duration, added_within=added_within,
        fetch_status=fetch_status,
    )
    sql = f"""
        SELECT COUNT(DISTINCT v.id)
        FROM videos v
        {where_sql}
    """
    return conn.execute(sql, params).fetchone()[0]


def get_videos_status_batch(conn: sqlite3.Connection, video_ids: list[str]) -> dict[str, str]:
    """Return {video_id: 'exists'|'hidden'} for IDs present in the DB. Missing IDs are omitted."""
    if not video_ids:
        return {}
    ph = ",".join("?" * len(video_ids))
    rows = conn.execute(
        f"SELECT video_id, is_hidden FROM videos WHERE video_id IN ({ph})",
        video_ids,
    ).fetchall()
    return {r["video_id"]: ("hidden" if r["is_hidden"] else "exists") for r in rows}


def get_video_by_id(conn: sqlite3.Connection, video_id: str) -> dict | None:
    row = conn.execute(
        "SELECT * FROM videos WHERE video_id = ?", (video_id,)
    ).fetchone()
    return dict(row) if row else None


def get_video_channel_names(conn: sqlite3.Connection) -> list[str]:
    rows = conn.execute(
        "SELECT DISTINCT channel_name FROM videos WHERE channel_name IS NOT NULL ORDER BY channel_name"
    ).fetchall()
    return [r[0] for r in rows]


def get_counts(conn: sqlite3.Connection) -> dict[str, int]:
    """How many things each page in the left menu lists."""
    def count(sql: str) -> int:
        return conn.execute(f"SELECT COUNT(*) FROM {sql}").fetchone()[0]

    return {
        "videos": count_videos(conn),
        "favorites": count_videos(conn, favorites_only=True),
        "watch_later": count("watch_later"),
        "channels": count_channels(conn),
        "tags": count("tags WHERE is_canonical = 1"),
        "archived": count_hidden_videos(conn) + count_channels(conn, archived=True),
    }


def add_video(
    conn: sqlite3.Connection,
    video_id: str,
    url: str,
    title: str | None = None,
    description: str | None = None,
    channel_name: str | None = None,
    channel_id: str | None = None,
    yt_view_count: int | None = None,
    duration_seconds: int | None = None,
    thumbnail_url: str | None = None,
    date_published: str | None = None,
    fetch_status: str = FetchStatus.OK,
    fetch_error: str | None = None,
    yt_tags: list[str] | None = None,
) -> None:
    now = datetime.now(UTC).isoformat()
    conn.execute("""
        INSERT INTO videos (
            video_id, url, title, description, channel_name, channel_id,
            yt_view_count, duration_seconds, thumbnail_url, date_published,
            fetch_status, fetch_error, date_added
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(video_id) DO UPDATE SET
            url              = excluded.url,
            title            = excluded.title,
            description      = excluded.description,
            channel_name     = excluded.channel_name,
            channel_id       = excluded.channel_id,
            yt_view_count    = excluded.yt_view_count,
            duration_seconds = excluded.duration_seconds,
            thumbnail_url    = excluded.thumbnail_url,
            date_published   = excluded.date_published,
            fetch_status     = excluded.fetch_status,
            fetch_error      = excluded.fetch_error
    """, (
        video_id, url, title, description, channel_name, channel_id,
        yt_view_count, duration_seconds, thumbnail_url, date_published,
        fetch_status, fetch_error, now,
    ))
    conn.commit()

    for name in yt_tags or []:
        link_youtube_tag(conn, video_id, name)


def delete_video(conn: sqlite3.Connection, video_id: str) -> None:
    conn.execute("DELETE FROM videos WHERE video_id = ?", (video_id,))
    conn.commit()


def get_hidden_videos(
    conn: sqlite3.Connection,
    sort_by: str = 'date_added',
    sort_dir: str = 'desc',
    page: int = 1,
    page_size: int | None = None,
) -> list[dict]:
    if sort_by not in ALLOWED_SORT_COLUMNS:
        raise ValueError(f"Invalid sort_by: {sort_by!r}")
    if sort_dir not in ALLOWED_SORT_DIRS:
        raise ValueError(f"Invalid sort_dir: {sort_dir!r}")
    limit_sql = ""
    params: list[Any] = []
    if page_size is not None:
        limit_sql = "LIMIT ? OFFSET ?"
        params = [page_size, (page - 1) * page_size]
    # No fetch_status filter here, unlike _build_where: a video you archived
    # should stay visible on the Archived page even if its metadata fetch failed.
    sql = f"""
        SELECT v.*, {_TAGS_SELECT}
        FROM videos v
        {_TAGS_JOIN}
        WHERE v.is_hidden = 1
        GROUP BY v.id
        ORDER BY v.{sort_by} {sort_dir}
        {limit_sql}
    """
    return _to_video_dicts(conn.execute(sql, params).fetchall())


def count_hidden_videos(conn: sqlite3.Connection) -> int:
    return conn.execute("SELECT COUNT(*) FROM videos WHERE is_hidden = 1").fetchone()[0]


def generate_rediscover_shelf(conn: sqlite3.Connection) -> None:
    """Generate a new rediscover shelf and write it to the DB.

    The pool lists never-opened videos first, then those opened longest ago.
    """
    now = datetime.now(UTC)
    expires_at = now + timedelta(days=7)

    unwatched = conn.execute("""
        SELECT id, video_id FROM videos
        WHERE personal_view_count = 0 AND fetch_status = 'ok' AND is_hidden = 0
        ORDER BY date_added ASC
    """).fetchall()

    viewed = conn.execute("""
        SELECT id, video_id FROM videos
        WHERE personal_view_count > 0 AND fetch_status = 'ok' AND is_hidden = 0
        ORDER BY date_last_viewed ASC
    """).fetchall()

    pool = [dict(r) for r in unwatched] + [dict(r) for r in viewed]
    pool_ids = [v["video_id"] for v in pool]
    selected_ids = [v["video_id"] for v in random.sample(pool, min(20, len(pool)))] if pool else []

    conn.execute("DELETE FROM rediscover_shelf")
    conn.execute(
        "INSERT INTO rediscover_shelf (generated_at, expires_at, pool, video_ids) VALUES (?, ?, ?, ?)",
        (now.isoformat(), expires_at.isoformat(), json.dumps(pool_ids), json.dumps(selected_ids)),
    )
    conn.commit()


def get_current_rediscover_shelf(conn: sqlite3.Connection) -> dict[str, Any]:
    """Fetch active rediscover shelf; regenerate if expired or missing. Returns full video data."""
    row = conn.execute(
        "SELECT video_ids, generated_at, expires_at FROM rediscover_shelf ORDER BY generated_at DESC LIMIT 1"
    ).fetchone()

    now = datetime.now(UTC)

    if not row or as_utc(row["expires_at"]) <= now:
        generate_rediscover_shelf(conn)
        row = conn.execute(
            "SELECT video_ids, generated_at, expires_at FROM rediscover_shelf ORDER BY generated_at DESC LIMIT 1"
        ).fetchone()

    video_ids = json.loads(row["video_ids"])
    generated_at = row["generated_at"]
    expires_at = row["expires_at"]

    if not video_ids:
        return {"videos": [], "generated_at": generated_at, "expires_at": expires_at}

    placeholders = ",".join("?" * len(video_ids))
    rows = conn.execute(f"""
        SELECT v.video_id, v.title, v.channel_name, v.channel_id, v.thumbnail_url,
               v.yt_view_count, v.duration_seconds, v.date_published, v.date_added,
               v.personal_view_count, v.date_last_viewed, v.is_favorite,
               -- fetch_status is what _video_card.html's badge guard reads. The
               -- shelf lives 7 days, so a refresh can kill a video
               -- mid-shelf; omit this and the card silently sees Jinja Undefined
               -- and the app goes on recommending a dead video.
               v.fetch_status,
               {_TAGS_SELECT}
        FROM videos v
        {_TAGS_JOIN}
        WHERE v.video_id IN ({placeholders})
        GROUP BY v.id
    """, video_ids).fetchall()

    # The card's "why am I seeing this" line is presentation, built by the
    # `card_stats` Jinja filter from personal_view_count + date_last_viewed.
    video_dict = {v["video_id"]: v for v in _to_video_dicts(rows)}

    ordered_videos = [video_dict[vid] for vid in video_ids if vid in video_dict]
    return {"videos": ordered_videos, "generated_at": generated_at, "expires_at": expires_at}


def refresh_rediscover_shelf(conn: sqlite3.Connection) -> dict[str, Any]:
    """Force regeneration of shelf and return full video data."""
    generate_rediscover_shelf(conn)
    return get_current_rediscover_shelf(conn)


def get_watch_later_queue(conn: sqlite3.Connection) -> list[dict]:
    """Get all videos in the watch later queue, ordered by position."""
    rows = conn.execute(f"""
        SELECT v.video_id, v.title, v.channel_name, v.channel_id, v.thumbnail_url,
               v.yt_view_count, v.personal_view_count, v.duration_seconds,
               v.date_published, v.date_added, v.is_favorite,
               -- See get_current_rediscover_shelf: the badge guard in
               -- _video_card.html needs this column or it fails open.
               v.fetch_status,
               v.date_last_viewed, wl.position, wl.added_at AS queue_added_at,
               {_TAGS_SELECT}
        FROM watch_later wl
        JOIN videos v ON v.id = wl.video_id_fk
        {_TAGS_JOIN}
        GROUP BY v.id
        ORDER BY wl.position ASC
    """).fetchall()
    return _to_video_dicts(rows)


def get_watch_later_video_ids(conn: sqlite3.Connection) -> set[str]:
    """Return the set of video_ids currently in the watch later queue."""
    rows = conn.execute("""
        SELECT v.video_id FROM watch_later wl
        JOIN videos v ON v.id = wl.video_id_fk
    """).fetchall()
    return {r["video_id"] for r in rows}


def is_in_watch_later(conn: sqlite3.Connection, video_id: str) -> bool:
    """Check if a video is in the watch later queue."""
    pk = _video_pk(conn, video_id)
    if pk is None:
        return False

    row = conn.execute(
        "SELECT id FROM watch_later WHERE video_id_fk = ?", (pk,)
    ).fetchone()
    return row is not None
