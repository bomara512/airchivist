"""The library's search, filters, sort and grouping: reading them, and putting them in words."""

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Any, NamedTuple


class Sort(NamedTuple):
    label: str
    order: str  # SQL. webapp/db/videos.py ends it with the id, so that ties always fall the same way


SORTS = {
    "newest": Sort("Newest saved", "v.date_added DESC NULLS LAST"),
    "oldest": Sort("Oldest saved", "v.date_added ASC NULLS LAST"),
    "published": Sort("Newest published", "v.date_published DESC NULLS LAST"),
    "published-oldest": Sort("Oldest published", "v.date_published ASC NULLS LAST"),
    "title": Sort("Title, A to Z", "v.title COLLATE words ASC NULLS LAST"),
    "title-z": Sort("Title, Z to A", "v.title COLLATE words DESC NULLS LAST"),
    "views": Sort("Most viewed on YouTube", "v.yt_view_count DESC NULLS LAST"),
    "opened": Sort("Most opened by you", "v.personal_view_count DESC"),
    "last-opened": Sort("Last opened", "v.date_last_viewed DESC NULLS LAST"),
    "longest-unopened": Sort("Opened longest ago", "v.date_last_viewed ASC NULLS LAST"),
    "not-opened": Sort("Not opened first", "v.personal_view_count > 0, v.date_added DESC NULLS LAST"),
}


class Choice(NamedTuple):
    label: str  # in the filter panel
    condition: str  # SQL
    when_on: str = ""  # beside the count of videos, where the label alone wouldn't be clear


def _saved_within(days: int, words: str) -> Choice:
    return Choice(f"Last {words}", f"v.date_added >= date('now', '-{days} days')", f"Saved in the last {words}")


# The filters with a fixed list of choices, in the panel's order. Tag and channel come before them.
CHOICES: dict[str, dict[str, Choice]] = {
    "duration": {
        "short": Choice("Under 5 minutes", "v.duration_seconds < 300"),
        "medium": Choice("5 to 20 minutes", "v.duration_seconds >= 300 AND v.duration_seconds < 1200"),
        "long": Choice("Over 20 minutes", "v.duration_seconds >= 1200"),
    },
    "opened": {
        "no": Choice("Not opened", "v.personal_view_count = 0"),
        "yes": Choice("Opened", "v.personal_view_count > 0"),
    },
    "added_within": {
        "7": _saved_within(7, "7 days"),
        "30": _saved_within(30, "30 days"),
        "90": _saved_within(90, "90 days"),
        "365": _saved_within(365, "year"),
    },
    "fetch_status": {
        # COALESCE, because `NULL != 'ok'` isn't true: a video that was never checked would be
        # in neither this nor the default, so no filter could find it.
        "dead": Choice("Unavailable, any reason", "COALESCE(v.fetch_status, '') != 'ok'", "Unavailable"),
        "deleted": Choice("Deleted", "v.fetch_status = 'deleted'"),
        "private": Choice("Private", "v.fetch_status = 'private'"),
        "error": Choice("Couldn't be fetched", "v.fetch_status = 'error'"),
    },
}


class GroupBy(StrEnum):
    CHANNEL = "channel"
    TAG = "tag"


class ActiveFilter(NamedTuple):
    key: str
    label: str


@dataclass(frozen=True)
class VideoListFilters:
    """What the library shows. Raises ValueError for a sort or choice that doesn't exist."""

    sort: str = "newest"
    group: str | None = None
    channel: str | None = None
    tag: str | None = None
    search: str | None = None
    favorites_only: bool = False
    duration: str | None = None
    opened: str | None = None
    added_within: str | None = None
    fetch_status: str | None = None  # None: only videos that can be watched

    def __post_init__(self) -> None:
        if self.sort not in SORTS:
            raise ValueError(f"No such sort: {self.sort!r}")
        for name, choices in CHOICES.items():
            value = getattr(self, name)
            if value is not None and value not in choices:
                raise ValueError(f"No such {name}: {value!r}")

    @classmethod
    def from_args(cls, args: Mapping[str, Any]) -> "VideoListFilters":
        return cls(
            sort=args.get("sort") or "newest",
            favorites_only=args.get("favorites") == "1",
            fetch_status=None if args.get("fetch_status") == "ok" else args.get("fetch_status") or None,
            **{name: args.get(name) or None
               for name in ("group", "channel", "tag", "search", "duration", "opened", "added_within")},
        )

    def active(self) -> list[ActiveFilter]:
        """The panel's filters that are on. Search, sort, group and Favorites aren't in the panel."""
        found = []
        if self.tag:
            found.append(ActiveFilter("tag", f"Tag: {self.tag}"))
        if self.channel:
            found.append(ActiveFilter("channel", f"Channel: {self.channel}"))
        for name, choices in CHOICES.items():
            if value := getattr(self, name):
                found.append(ActiveFilter(name, choices[value].when_on or choices[value].label))
        return found


def group_videos(videos: list[dict], group: str | None) -> list[dict] | None:
    """Partition a page of videos for the grouped views, or None when not grouping.

    Shape is `[{"tag": {"name": label}, "videos": [...]}, ...]`, consumed by
    `_video_container.html`. A video with several canonical tags appears in each
    matching group, so groups can overlap; channel groups cannot.
    """
    if group == GroupBy.CHANNEL:
        grouped: dict[str, list[dict]] = {}
        for video in videos:
            grouped.setdefault(video.get("channel_name") or "Unknown", []).append(video)
        return [{"tag": {"name": name}, "videos": vids} for name, vids in grouped.items()]

    if group == GroupBy.TAG:
        grouped = {}
        untagged: list[dict] = []
        for video in videos:
            names = [t.strip() for t in (video.get("tags") or "").split(",") if t.strip()]
            if not names:
                untagged.append(video)
            for name in names:
                grouped.setdefault(name, []).append(video)
        groups = [{"tag": {"name": name}, "videos": vids} for name, vids in sorted(grouped.items())]
        if untagged:
            groups.append({"tag": {"name": "Untagged"}, "videos": untagged})
        return groups

    return None
