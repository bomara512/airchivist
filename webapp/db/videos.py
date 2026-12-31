import json
import random
import re
import sqlite3
from collections import Counter
from collections.abc import Collection, Iterable
from datetime import UTC, datetime, timedelta
from typing import Any

from crawler.models import FetchStatus
from webapp.db.channels import count_channels
from webapp.db.tags import link_youtube_tag
from webapp.timeutil import as_utc
from webapp.video_filters import CHOICES, SORTS, GroupBy, VideoListFilters

_NO_FILTERS = VideoListFilters()

REDISCOVER_SIZE = 20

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


def _conditions(filters: VideoListFilters) -> dict[str, tuple[str, list]]:
    """Each filter's SQL condition and its parameters. Availability always has one."""
    found: dict[str, tuple[str, list]] = {"fetch_status": ("v.fetch_status = 'ok'", [])}
    if filters.search:
        pattern = r"\b" + re.escape(filters.search)
        found["search"] = (
            "REGEXP(?, v.title) OR REGEXP(?, v.description)"
            # YouTube tags as well as Tags: a search may name either.
            " OR v.id IN (SELECT vt.video_id_fk FROM video_tags vt"
            "             JOIN tags t ON t.id = vt.tag_id_fk"
            "             WHERE t.is_canonical = 0 AND REGEXP(?, t.name))"
            " OR v.id IN (SELECT vt.video_id_fk FROM video_tag_computed vt"
            "             JOIN tags t ON t.id = vt.tag_id_fk WHERE REGEXP(?, t.name))", [pattern] * 4)
    if filters.favorites_only:
        found["favorites"] = ("v.is_favorite = 1", [])
    if filters.tag:
        found["tag"] = ("v.id IN (SELECT video_id_fk FROM video_tag_computed "
                        "WHERE tag_id_fk = (SELECT id FROM tags WHERE name = ?))", [filters.tag])
    if filters.channel:
        # By name, plus everything else from that channel: one renamed on YouTube has its old
        # name on some videos and its new one on others.
        found["channel"] = ("v.channel_name = ? OR v.channel_id IN "
                            "(SELECT channel_id FROM videos WHERE channel_name = ? AND channel_id != '')",
                            [filters.channel] * 2)
    for name, choices in CHOICES.items():
        if value := getattr(filters, name):
            found[name] = (choices[value].condition, [])
    return found


def _where(conditions: Iterable[tuple[str, list]]) -> tuple[str, list]:
    """Archived videos are never in the library, whatever the filters."""
    conditions = list(conditions)
    return ("WHERE v.is_hidden = 0" + "".join(f" AND ({sql})" for sql, _ in conditions),
            [p for _, params in conditions for p in params])


def _list_videos(conn, where_sql: str, params: list, order_sql: str, limit: int | None, offset: int) -> list[dict]:
    return _to_video_dicts(conn.execute(f"""
        SELECT v.*, {_TAGS_SELECT}
        FROM videos v
        {_TAGS_JOIN}
        {where_sql}
        GROUP BY v.id
        ORDER BY {order_sql}, v.id DESC
        LIMIT ? OFFSET ?
    """, [*params, -1 if limit is None else limit, offset]).fetchall())


def get_all_videos(conn: sqlite3.Connection, filters: VideoListFilters = _NO_FILTERS, *,
                   limit: int | None = None, offset: int = 0, without: Collection[str] = ()) -> list[dict]:
    """`without` leaves out the videos with these YouTube ids."""
    order_sql = SORTS[filters.sort].order
    if filters.group == GroupBy.CHANNEL:
        order_sql = f"v.channel_name COLLATE words NULLS LAST, v.channel_name, {order_sql}"
    conditions = _conditions(filters)
    if without:
        conditions["without"] = ("v.video_id NOT IN (SELECT value FROM json_each(?))", [json.dumps(list(without))])
    return _list_videos(conn, *_where(conditions.values()), order_sql, limit, offset)


def count_videos(conn: sqlite3.Connection, filters: VideoListFilters = _NO_FILTERS) -> int:
    where_sql, params = _where(_conditions(filters).values())
    return conn.execute(f"SELECT COUNT(*) FROM videos v {where_sql}", params).fetchone()[0]


def count_choices(conn: sqlite3.Connection, filters: VideoListFilters) -> dict[str, dict[str, int]]:
    """How many videos each choice of each filter would leave, with the other filters kept.
    A choice that would leave none is absent.

    One pass over the videos the search finds, because searching is the slow part: each video
    is asked which filters it passes and which choices fit it.
    """
    conditions = _conditions(filters)
    where_sql, where_params = _where(conditions.pop(name) for name in ("search", "favorites") if name in conditions)
    asked = [(name, sql, params) for name, (sql, params) in conditions.items()]
    choices = [(name, value, choice.condition) for name, options in CHOICES.items() for value, choice in options.items()]
    columns = ", ".join(f"({sql})" for sql in [*(sql for _, sql, _ in asked), *(sql for _, _, sql in choices)])
    videos = conn.execute(f"SELECT v.id, v.channel_name, v.channel_id, {columns} FROM videos v {where_sql}",
                          [p for _, _, params in asked for p in params] + where_params).fetchall()

    tags: dict[int, list[str]] = {}
    for video, name in conn.execute(
            "SELECT c.video_id_fk, t.name FROM video_tag_computed c JOIN tags t ON t.id = c.tag_id_fk"):
        tags.setdefault(video, []).append(name)
    names: dict[str, set[str]] = {}  # every name each channel has had
    for channel, name in conn.execute(
            "SELECT DISTINCT channel_id, channel_name FROM videos WHERE channel_id != '' AND channel_name IS NOT NULL"):
        names.setdefault(channel, set()).add(name)

    counts: dict[str, Counter] = {name: Counter() for name in ("tag", "channel", *CHOICES)}
    for video, name, channel, *answers in videos:
        failed = {asked[i][0] for i in range(len(asked)) if not answers[i]}
        if len(failed) > 1:
            continue
        # One that fails a single filter only counts among that filter's own choices.
        fits = [("tag", t) for t in tags.get(video, ())]
        fits += [("channel", n) for n in names.get(channel, set()) | ({name} if name else set())]
        fits += [(f, value) for (f, value, _), yes in zip(choices, answers[len(asked):], strict=True) if yes]
        for f, value in fits:
            if not failed or f in failed:
                counts[f][value] += 1
    return {name: dict(counter) for name, counter in counts.items()}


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
    """How many things each page in the left menu, and each Archived tab, lists."""
    def count(sql: str) -> int:
        return conn.execute(f"SELECT COUNT(*) FROM {sql}").fetchone()[0]

    archived_videos, archived_channels = count_hidden_videos(conn), count_channels(conn, archived=True)
    return {
        "videos": count_videos(conn),
        "favorites": count_videos(conn, VideoListFilters(favorites_only=True)),
        "watch_later": count("watch_later"),
        "channels": count_channels(conn),
        "tags": count("tags WHERE is_canonical = 1"),
        "archived": archived_videos + archived_channels,
        "archived_videos": archived_videos,
        "archived_channels": archived_channels,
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


def get_hidden_videos(conn: sqlite3.Connection, sort: str = "newest", *,
                      limit: int | None = None, offset: int = 0) -> list[dict]:
    """Archived videos, including those that can't be watched any more."""
    if sort not in SORTS:
        raise ValueError(f"No such sort: {sort!r}")
    return _list_videos(conn, "WHERE v.is_hidden = 1", [], SORTS[sort].order, limit, offset)


def count_hidden_videos(conn: sqlite3.Connection) -> int:
    return conn.execute("SELECT COUNT(*) FROM videos WHERE is_hidden = 1").fetchone()[0]


def _pick_rediscover(conn: sqlite3.Connection) -> tuple[list[str], list[str]]:
    """The videos to choose from, and up to 20 of them at random.

    Those are the ones neither saved nor opened for six months. With too few, the rest come from those left
    alone longest: at random among several, so that asking for new ones brings some in a small library too.
    """
    rows = conn.execute("""
        SELECT video_id, left_alone <= julianday('now', '-6 months') AS forgotten FROM (
            SELECT id, video_id, MAX(COALESCE(julianday(date_added), 0), COALESCE(julianday(date_last_viewed), 0)) AS left_alone
            FROM videos
            WHERE fetch_status = 'ok' AND is_hidden = 0 AND id NOT IN (SELECT video_id_fk FROM watch_later)
        ) ORDER BY left_alone, id
    """).fetchall()
    forgotten = [r["video_id"] for r in rows if r["forgotten"]]
    if len(forgotten) >= REDISCOVER_SIZE:
        return forgotten, random.sample(forgotten, REDISCOVER_SIZE)
    others = [r["video_id"] for r in rows if not r["forgotten"]][:2 * REDISCOVER_SIZE]
    picked = forgotten + random.sample(others, min(REDISCOVER_SIZE - len(forgotten), len(others)))
    random.shuffle(picked)
    return forgotten + others, picked


def generate_rediscover_shelf(conn: sqlite3.Connection) -> None:
    """Pick a new Rediscover shelf and store it."""
    now = datetime.now(UTC)
    expires_at = now + timedelta(days=7)
    pool_ids, selected_ids = _pick_rediscover(conn)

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
