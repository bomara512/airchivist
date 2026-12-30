import re
from datetime import UTC, datetime

from webapp.timeutil import as_utc


def format_view_count(value):
    if value is None:
        return "—"
    if value >= 1_000_000:
        s = f"{value / 1_000_000:.2f}".rstrip('0').rstrip('.')
        return s + 'M'
    if value >= 1_000:
        s = f"{value / 1_000:.2f}".rstrip('0').rstrip('.')
        return '1M' if s == '1000' else s + 'K'
    return str(value)


def format_duration(seconds):
    if seconds is None:
        return "—"
    h, rem = divmod(int(seconds), 3600)
    m, s = divmod(rem, 60)
    if h:
        return f"{h}:{m:02d}:{s:02d}"
    return f"{m}:{s:02d}"


def shelf_expires_label(expires_at: str | None) -> str:
    """Human label for how long the rediscover shelf has left ("3 days", "5 hours")."""
    if not expires_at:
        return "—"
    try:
        expires = as_utc(expires_at)
    except (TypeError, ValueError):
        return "—"
    diff = expires - datetime.now(UTC)
    if diff.total_seconds() <= 0:
        return "expired"
    if diff.days > 0:
        return f"{diff.days} day{'s' if diff.days != 1 else ''}"
    hours = diff.seconds // 3600
    return f"{hours} hour{'s' if hours != 1 else ''}"


def ago(value: str | None, *, now: datetime | None = None) -> str:
    """How long ago a stored date was, in words. Empty if there is no date."""
    try:
        then = as_utc(value) if value else None
    except (TypeError, ValueError):
        then = None
    if then is None:
        return ""
    days = ((now or datetime.now(UTC)) - then).days
    if days <= 0:
        return "today"
    if days == 1:
        return "yesterday"
    if days < 30:
        return f"{days} days ago"
    number, unit = (min(days // 30, 11), "month") if days < 365 else (days // 365, "year")
    return f"{number} {unit}{'s' if number != 1 else ''} ago"


def card_stats(video: dict, place: str, sort: str | None = None, *, now: datetime | None = None) -> str:
    """The line under a video's channel: when it was saved and whether it was opened. It shows
    what matters where the card is instead, or what the list is sorted by."""
    times = video.get("personal_view_count") or 0
    opened = {0: "Not opened yet", 1: "Opened once", 2: "Opened twice"}.get(times, f"Opened {times} times")
    if place == "rediscover":
        sort = "last-opened" if times else None  # it has its own order

    def dated(label: str, column: str) -> str:
        when = ago(video.get(column), now=now)
        return when and f"{label} {when}"

    if place == "watch_later":
        first = dated("Queued", "queue_added_at")
    elif place == "archived":
        first = dated("Archived", "date_hidden")
    elif sort in ("last-opened", "longest-unopened"):
        return (dated("Last opened", "date_last_viewed") if times else "") or opened
    elif sort in ("published", "published-oldest"):
        first = dated("Published", "date_published")
    elif sort == "views":
        views = video.get("yt_view_count")
        first = "" if views is None else f"{format_view_count(views)} view{'' if views == 1 else 's'}"
    else:
        first = dated("Saved", "date_added")
    return " · ".join(filter(None, (first, opened)))


def card_picture(url: str) -> str:
    """A channel picture at twice the size a card shows it, rather than the stored full size."""
    return re.sub(r"=s0$", "=s300", url)
