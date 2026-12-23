import sqlite3

from crawler.models import ChannelMetadata, bookmarked_channel_match, normalize_handle


def get_all_channels(conn: sqlite3.Connection) -> list[dict]:
    rows = conn.execute(
        "SELECT channel_id, channel_name, channel_url, description, "
        "subscriber_count, thumbnail_url, fetch_error, fetch_status, date_added "
        "FROM channels ORDER BY channel_name"
    ).fetchall()
    return [dict(r) for r in rows]


def get_channel(conn: sqlite3.Connection, channel_id: str) -> dict | None:
    row = conn.execute(
        "SELECT channel_id, channel_name, channel_url, description, "
        "subscriber_count, thumbnail_url, source_url, handle, fetch_error, fetch_status, "
        "date_added FROM channels WHERE channel_id = ?",
        (channel_id,),
    ).fetchone()
    return dict(row) if row else None


def upsert_channel(
    conn: sqlite3.Connection,
    meta: ChannelMetadata,
    source_url: str | None = None,
) -> bool:
    """Insert or update the channel row; False, writing nothing, when `meta` has no
    channel_id (a failed fetch), which would otherwise be stored keyed on ""."""
    if not meta.channel_id:
        return False
    conn.execute(
        """
        INSERT INTO channels
            (channel_id, channel_name, channel_url, description,
             subscriber_count, thumbnail_url, source_url, handle, fetch_error, fetch_status)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(channel_id) DO UPDATE SET
            channel_name     = excluded.channel_name,
            channel_url      = excluded.channel_url,
            description      = excluded.description,
            subscriber_count = excluded.subscriber_count,
            thumbnail_url    = excluded.thumbnail_url,
            -- The first bookmark address is kept: a later one (another form of the
            -- same channel's URL) would replace an address that still works.
            source_url       = COALESCE(channels.source_url, excluded.source_url),
            handle           = COALESCE(excluded.handle, channels.handle),
            fetch_error      = excluded.fetch_error,
            fetch_status     = excluded.fetch_status
        """,
        (
            meta.channel_id, meta.channel_name, meta.channel_url,
            meta.description, meta.subscriber_count, meta.thumbnail_url,
            source_url, normalize_handle(meta.handle), meta.fetch_error, meta.fetch_status,
        ),
    )
    conn.commit()
    return True


def get_bookmarked_channel(conn: sqlite3.Connection, url: str) -> dict | None:
    """The channel `url` names, if the user bookmarked it; None otherwise.

    A channel that is in the library only because one of its videos was saved does
    not count (see bookmarked_channel_match).
    """
    where, params = bookmarked_channel_match(url)
    row = conn.execute(
        "SELECT channel_id, channel_name, channel_url, description, "
        "subscriber_count, thumbnail_url, source_url, handle, fetch_error, fetch_status, "
        f"date_added FROM channels WHERE {where}",
        params,
    ).fetchone()
    return dict(row) if row else None


_CHANNEL_SORT_COLUMNS = {
    "video_count": "video_count",
    "subscriber_count": "c.subscriber_count",
    "channel_name": "c.channel_name",
    "date_added": "c.date_added",
}


def _channel_where(search: str | None) -> tuple[str, list]:
    """Build the shared WHERE fragment + params for channel name search."""
    if search:
        return " WHERE c.channel_name LIKE '%' || ? || '%'", [search]
    return "", []


def get_channels_page(conn: sqlite3.Connection, *, sort_by: str = "video_count", sort_dir: str = "desc",
                      search: str | None = None, has_videos: bool = False, page: int = 1, page_size: int = 100) -> list[dict]:
    """Return one page of channels with a computed video_count, filtered/sorted."""
    if sort_by not in _CHANNEL_SORT_COLUMNS:
        raise ValueError(f"invalid sort_by: {sort_by}")
    if sort_dir not in ("asc", "desc"):
        raise ValueError(f"invalid sort_dir: {sort_dir}")

    where_sql, params = _channel_where(search)
    having_sql = " HAVING video_count > 0" if has_videos else ""
    col = _CHANNEL_SORT_COLUMNS[sort_by]
    # NULLs (e.g. subscriber_count) sort last regardless of direction; stable tiebreak on name.
    order_sql = f" ORDER BY {col} IS NULL, {col} {sort_dir.upper()}, c.channel_name ASC"

    sql = (
        "SELECT c.channel_id, c.channel_name, c.channel_url, c.description, "
        "c.subscriber_count, c.thumbnail_url, c.date_added, "
        "COUNT(v.video_id) AS video_count "
        "FROM channels c LEFT JOIN videos v ON v.channel_id = c.channel_id"
        + where_sql
        + " GROUP BY c.channel_id"
        + having_sql
        + order_sql
        + " LIMIT ? OFFSET ?"
    )
    params = [*params, page_size, (page - 1) * page_size]
    return [dict(r) for r in conn.execute(sql, params).fetchall()]


def count_channels(conn: sqlite3.Connection, *, search: str | None = None, has_videos: bool = False) -> int:
    """Return the total channel count matching the search/has_videos filters."""
    where_sql, params = _channel_where(search)
    having_sql = " HAVING COUNT(v.video_id) > 0" if has_videos else ""
    sql = (
        "SELECT COUNT(*) FROM ("
        "SELECT c.channel_id FROM channels c "
        "LEFT JOIN videos v ON v.channel_id = c.channel_id"
        + where_sql
        + " GROUP BY c.channel_id"
        + having_sql
        + ")"
    )
    return conn.execute(sql, params).fetchone()[0]
