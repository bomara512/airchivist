import sqlite3
from datetime import UTC, datetime

from crawler.models import ChannelMetadata, bookmarked_channel_match, normalize_handle

_DETAIL_COLUMNS = (
    "channel_id, channel_name, channel_url, description, subscriber_count, thumbnail_url, "
    "source_url, handle, fetch_error, fetch_status, date_added, is_favorite, is_hidden"
)


def get_channel(conn: sqlite3.Connection, channel_id: str) -> dict | None:
    row = conn.execute(
        f"SELECT {_DETAIL_COLUMNS} FROM channels WHERE channel_id = ?", (channel_id,)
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
            fetch_status     = excluded.fetch_status,
            -- When the user found it, not when a video of it was saved.
            date_added       = CASE WHEN channels.source_url IS NULL AND excluded.source_url IS NOT NULL
                                    THEN date('now') ELSE channels.date_added END
        """,
        (
            meta.channel_id, meta.channel_name, meta.channel_url,
            meta.description, meta.subscriber_count, meta.thumbnail_url,
            source_url, normalize_handle(meta.handle), meta.fetch_error, meta.fetch_status,
        ),
    )
    conn.commit()
    return True


def update_channel_from_video(conn: sqlite3.Connection, channel_id: str | None, channel_name: str | None,
                              handle: str | None) -> None:
    """As the crawler's: keep a bookmarked channel's name and handle current, adding none."""
    conn.execute("UPDATE channels SET channel_name = COALESCE(?, channel_name), handle = COALESCE(?, handle) "
                 "WHERE channel_id = ? AND source_url IS NOT NULL",
                 (channel_name, normalize_handle(handle), channel_id))
    conn.commit()


def get_bookmarked_channel(conn: sqlite3.Connection, url: str) -> dict | None:
    """The channel `url` names, if the user bookmarked it; None otherwise.

    A channel that is in the library only because one of its videos was saved does
    not count (see bookmarked_channel_match).
    """
    where, params = bookmarked_channel_match(url)
    row = conn.execute(
        f"SELECT {_DETAIL_COLUMNS} FROM channels WHERE {where}", params
    ).fetchone()
    return dict(row) if row else None


_CHANNEL_SORT_COLUMNS = {
    "video_count": "video_count",
    "subscriber_count": "c.subscriber_count",
    "channel_name": "c.channel_name",
    "date_added": "c.date_added",
    "date_hidden": "c.date_hidden",
}

# The videos joined are the ones the library lists, so a channel's number matches the list
# it opens. That list is found by a name on the videos, which for a channel renamed since may
# not be the channel's own; any of the videos' names finds them all, so MAX just picks one.
CARD_SELECT = """
    SELECT c.channel_id, c.channel_name, c.channel_url, c.description, c.subscriber_count,
           c.thumbnail_url, c.date_added, c.is_favorite, c.date_last_opened, c.explore_since,
           c.date_hidden,
           COUNT(v.id) AS video_count, MAX(v.channel_name) AS videos_channel_name
      FROM channels c
      LEFT JOIN videos v ON v.channel_id = c.channel_id AND v.is_hidden = 0 AND v.fetch_status = 'ok'
"""


def _channel_filters(search: str | None, has_videos: bool, favorites_only: bool, archived: bool) -> tuple[str, list]:
    """The WHERE, GROUP BY and HAVING shared by the page query and the count."""
    clauses = ["c.source_url IS NOT NULL", "c.is_hidden = ?"]
    params: list = [archived]
    if search:
        clauses.append("c.channel_name LIKE '%' || ? || '%'")
        params.append(search)
    if favorites_only:
        clauses.append("c.is_favorite = 1")
    having = " HAVING COUNT(v.id) > 0" if has_videos else ""
    return f" WHERE {' AND '.join(clauses)} GROUP BY c.channel_id{having}", params


def get_channels_page(conn: sqlite3.Connection, *, sort_by: str = "video_count", sort_dir: str = "desc",
                      search: str | None = None, has_videos: bool = False, favorites_only: bool = False,
                      archived: bool = False, offset: int = 0, page_size: int | None = 100) -> list[dict]:
    """Bookmarked channels after the first `offset`, all of them with `page_size=None`."""
    if sort_by not in _CHANNEL_SORT_COLUMNS:
        raise ValueError(f"invalid sort_by: {sort_by}")
    if sort_dir not in ("asc", "desc"):
        raise ValueError(f"invalid sort_dir: {sort_dir}")

    filters, params = _channel_filters(search, has_videos, favorites_only, archived)
    col = _CHANNEL_SORT_COLUMNS[sort_by]
    # NULLs (e.g. subscriber_count) sort last regardless of direction; stable tiebreak on name.
    sql = f"{CARD_SELECT}{filters} ORDER BY {col} IS NULL, {col} {sort_dir.upper()}, c.channel_name ASC"
    params += [-1 if page_size is None else page_size, offset]
    return [dict(r) for r in conn.execute(f"{sql} LIMIT ? OFFSET ?", params)]


def count_channels(conn: sqlite3.Connection, *, search: str | None = None, has_videos: bool = False,
                   favorites_only: bool = False, archived: bool = False) -> int:
    """How many channels `get_channels_page` would list on all its pages."""
    filters, params = _channel_filters(search, has_videos, favorites_only, archived)
    return conn.execute(f"SELECT COUNT(*) FROM ({CARD_SELECT}{filters})", params).fetchone()[0]


def set_channel_favorite(conn: sqlite3.Connection, channel_id: str, value: bool) -> None:
    conn.execute("UPDATE channels SET is_favorite = ? WHERE channel_id = ?", (value, channel_id))
    conn.commit()


def archive_channel(conn: sqlite3.Connection, channel_id: str) -> None:
    """Put a channel away. Its videos, and whether it is a favorite, are left as they are."""
    conn.execute("UPDATE channels SET is_hidden = 1, date_hidden = ? WHERE channel_id = ?",
                 (datetime.now(UTC).isoformat(), channel_id))
    conn.commit()


def restore_channel(conn: sqlite3.Connection, channel_id: str) -> None:
    conn.execute("UPDATE channels SET is_hidden = 0, date_hidden = NULL WHERE channel_id = ?", (channel_id,))
    conn.commit()


def put_channel_back(conn: sqlite3.Connection, channel_id: str, was: dict) -> None:
    """Undo "not now" (`was` is what `skip_explore` returned) or a restore (`{"date_hidden": …}`)."""
    if "date_hidden" in was:
        conn.execute("UPDATE channels SET is_hidden = 1, date_hidden = ? WHERE channel_id = ?",
                     (was["date_hidden"], channel_id))
    else:
        conn.execute("UPDATE channels SET explore_since = ?, date_last_explored = ? WHERE channel_id = ?",
                     (was["explore_since"], was["date_last_explored"], channel_id))
    conn.commit()


def delete_channel(conn: sqlite3.Connection, channel_id: str) -> bool:
    """Delete an archived channel for good; False, deleting nothing, if it isn't archived."""
    deleted = conn.execute("DELETE FROM channels WHERE channel_id = ? AND is_hidden = 1", (channel_id,)).rowcount
    conn.commit()
    return deleted > 0


def record_channel_opened(conn: sqlite3.Connection, channel_id: str) -> None:
    conn.execute("UPDATE channels SET date_last_opened = ? WHERE channel_id = ?",
                 (datetime.now(UTC).isoformat(), channel_id))
    conn.commit()
