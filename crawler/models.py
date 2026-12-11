import re
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from urllib.parse import unquote


class FetchStatus(StrEnum):
    PENDING = 'pending'
    OK = 'ok'
    ERROR = 'error'
    PRIVATE = 'private'
    DELETED = 'deleted'


class MatchType(StrEnum):
    EXACT = 'exact'
    PREFIX = 'prefix'
    CONTAINS = 'contains'

YT_ID_RE = re.compile(
    r'(?:youtube\.com/watch\?.*?v=|youtu\.be/|youtube\.com/embed/|youtube\.com/shorts/)'
    r'([A-Za-z0-9_-]{11})'
)

# YouTube's own top-level paths, which must never be read as a bare legacy channel
# name (youtube.com/OldStyleName). A page missing from this list is mistaken for a
# channel; the cost is a "not found" lookup, or a failed bookmark attempt.
_YT_RESERVED_PATHS = (
    "watch|results|feed|feeds|playlist|shorts|embed|live|channel|channels|c|user|"
    "premium|music|gaming|kids|ytkids|account|about|signin|login|logout|signup|"
    "redirect|attribution_link|hashtag|post|source|upload|new|trending|reporthistory|"
    "paid_memberships|playables|podcasts|courses|store|storefront|ads|creators|"
    "howyoutubeworks|t|yt|s|v|e|api|youtubei|iframe_api|oembed|get_video_info|"
    "subscription_manager|view_play_list|das_captcha|verify_age|supported_browsers|"
    "error|browse|index|tv|select_site|originals|movies|jobs|copyright|privacy|terms|"
    "live_chat|live_chat_replay|edit|my_videos|dashboard|analytics|comment|share|"
    "clip|history|library|you|show|shows|pair|activate|redeem|sports|news|learning|"
    "fashion|spotlight|account_[A-Za-z_]*|channel_switcher|watch_videos|create_channel"
)

# Anchored to a YouTube host, so a non-YouTube URL that merely contains
# "youtube.com/" is not a channel. music.youtube.com is accepted for the prefixed
# forms only: its own pages are bare paths too (/explore, /library), and
# _YT_RESERVED_PATHS only lists www.youtube.com's. Group 1 is the canonical path segment:
# channel/UC…, c/name, user/name, @handle, or a bare legacy name. The extension
# rebuilds the channel URL from it, as canonical_channel_url does here.
# The extension carries exact copies in content/content.js and popup/popup.js;
# tests/crawler/test_models.py fails if either drifts from this one.
YT_CHANNEL_RE = re.compile(
    r'^https?://(?:(?:www|m|music)\.)?youtube\.com/'
    r'(channel/UC[A-Za-z0-9_-]+|(?:c|user)/[^/?#]+|@[^/?#]+'
    r'|(?<!music\.youtube\.com/)'
    rf'(?!(?:{_YT_RESERVED_PATHS})(?:[/?#]|$))[A-Za-z0-9_-]+(?=[/?#]|$))'
)


def canonical_channel_url(url: str) -> str | None:
    """`url` reduced to https://www.youtube.com/<canonical segment>, dropping any
    /videos-style suffix and query string; None if it is not a channel URL.
    The Python twin of the extension's channelUrlFrom."""
    m = YT_CHANNEL_RE.search(url)
    return f"https://www.youtube.com/{m.group(1)}" if m else None


def normalize_handle(handle: str | None) -> str | None:
    """The one form a channel @handle is stored and compared in: percent-decoded
    (a browser's link.href encodes non-ASCII handles) and case-folded (YouTube's
    links keep the channel's own capitalization, yt-dlp may not, and SQLite's NOCASE
    only folds ASCII). None for an empty or missing handle."""
    return unquote(handle).casefold() if handle else None


def bookmarked_channel_match(url: str) -> tuple[str, tuple]:
    """SQL condition and parameters for "`url` names a channel the user bookmarked".

    A row counts only with a source_url: every channel has a channel_url, including
    the ones created only because one of their videos was saved, and only a
    bookmark sets source_url. Within those, it matches the channel/UC… URL, the
    URL it was bookmarked under, or, for an @handle address, the stored handle
    (both sides in normalize_handle's form, so case and percent-encoding don't matter).
    For an @handle address the bookmark URL only counts while no handle is stored:
    after a rename the old handle is released and another channel can claim it, so
    the stored handle, which refresh keeps current, decides.
    Shared by the webapp's status/add lookup and the crawler's ingest skip, so the
    two layers cannot disagree about what "bookmarked" means.
    """
    canon = canonical_channel_url(url) or url
    segment = canon.removeprefix("https://www.youtube.com/")
    handle = normalize_handle(segment) if segment.startswith("@") else None
    return (
        "source_url IS NOT NULL AND (channel_url = ? OR handle = ? "
        "OR (source_url = ? AND (handle IS NULL OR ? IS NULL)))",
        (canon, handle, canon, handle),
    )


def extract_video_id(url: str | None) -> str | None:
    """Return the 11-character YouTube video ID in `url`, or None if there isn't one.

    Anything that is not a string — None, or a JSON body sending `{"url": 123}` —
    yields None rather than raising, so a malformed request reaches the caller's
    400 instead of a 500.
    """
    if not isinstance(url, str):
        return None
    m = YT_ID_RE.search(url)
    return m.group(1) if m else None


@dataclass
class Bookmark:
    url: str
    title: str
    date_added: datetime | None = None

    @property
    def youtube_video_id(self) -> str | None:
        m = YT_ID_RE.search(self.url)
        return m.group(1) if m else None

    @property
    def youtube_channel_url(self) -> str | None:
        return self.url if YT_CHANNEL_RE.search(self.url) else None


@dataclass
class VideoMetadata:
    video_id: str
    url: str
    title: str | None = None
    description: str | None = None
    channel_name: str | None = None
    channel_id: str | None = None
    yt_view_count: int | None = None
    duration_seconds: int | None = None
    thumbnail_url: str | None = None
    date_published: datetime | None = None
    yt_categories: list[str] = field(default_factory=list)
    yt_tags: list[str] = field(default_factory=list)
    fetch_status: FetchStatus = FetchStatus.PENDING
    fetch_error: str | None = None
    # The channel's @handle as yt-dlp reports it; refresh uses it to keep the
    # channel row's stored handle current after a rename.
    channel_handle: str | None = None

    def __post_init__(self) -> None:
        if self.yt_view_count is not None and self.yt_view_count < 0:
            raise ValueError("yt_view_count must be non-negative")


@dataclass
class ChannelMetadata:
    channel_id: str
    channel_name: str
    channel_url: str
    description: str | None = None
    subscriber_count: int | None = None
    thumbnail_url: str | None = None
    fetch_status: FetchStatus = FetchStatus.OK
    fetch_error: str | None = None
    handle: str | None = None
