import logging
import re
import time
from datetime import datetime

import yt_dlp

from crawler.models import ChannelMetadata, FetchStatus, VideoMetadata

logger = logging.getLogger(__name__)


class _YtDlpLogger:
    """Demotes everything yt-dlp would print to DEBUG.

    Without a `logger`, yt-dlp writes its "ERROR:" lines straight to stderr, so one
    run's output is split across two streams. Every error it prints also raises a
    `DownloadError`, which the fetch functions below log themselves, so nothing is
    lost at the default level.
    """

    _log = logging.getLogger(f"{__name__}.yt_dlp")

    def debug(self, msg):
        self._log.debug(msg)

    info = warning = error = debug


_YDL_OPTS = {
    "quiet": True,
    "skip_download": True,
    "logger": _YtDlpLogger(),
}


def _parse_upload_date(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.strptime(value, "%Y%m%d")
    except ValueError:
        return None


# yt-dlp colors "ERROR:" when stderr is a terminal, so a run in a terminal and a run
# redirected to a file would otherwise store different strings for the same failure.
_ANSI_ESCAPE = re.compile(r"\x1b\[[0-9;]*m")

# yt-dlp has said all three over time: "Video unavailable", "This video is
# unavailable", "This video is not available". A geo-block ("has not made this
# video available in your country") must not match — that video still exists.
_UNAVAILABLE = re.compile(r"video (is )?(unavailable|not available)")


def _clean_error_message(message: str) -> str:
    return _ANSI_ESCAPE.sub("", message)


def _classify_error(message: str) -> FetchStatus:
    lower = message.lower()
    if "private video" in lower:
        return FetchStatus.PRIVATE
    if "has been removed" in lower or _UNAVAILABLE.search(lower):
        return FetchStatus.DELETED
    return FetchStatus.ERROR


def fetch_metadata(video_id: str, delay: float = 1.5) -> VideoMetadata:
    url = f"https://www.youtube.com/watch?v={video_id}"
    try:
        with yt_dlp.YoutubeDL(_YDL_OPTS) as ydl:
            info = ydl.extract_info(url, download=False)

        return VideoMetadata(
            video_id=video_id,
            url=url,
            title=info.get("title"),
            description=info.get("description"),
            channel_name=info.get("uploader"),
            channel_id=info.get("channel_id"),
            yt_view_count=info.get("view_count"),
            duration_seconds=info.get("duration"),
            thumbnail_url=info.get("thumbnail"),
            date_published=_parse_upload_date(info.get("upload_date")),
            yt_categories=info.get("categories") or [],
            yt_tags=info.get("tags") or [],
            channel_handle=_handle_from(info),
            fetch_status=FetchStatus.OK,
        )
    except yt_dlp.utils.DownloadError as exc:
        message = _clean_error_message(str(exc))
        status = _classify_error(message)
        logger.warning("%s %s: %s", status, video_id, message)
        return VideoMetadata(
            video_id=video_id,
            url=url,
            fetch_status=status,
            fetch_error=message,
        )
    finally:
        if delay > 0:
            time.sleep(delay)


# extract_flat avoids iterating individual videos while still returning channel-level metadata
_CHANNEL_YDL_OPTS = {
    "quiet": True,
    "skip_download": True,
    "extract_flat": True,
    "logger": _YtDlpLogger(),
}


def _pick_channel_thumbnail(info: dict) -> str | None:
    """Return a channel avatar URL.

    yt-dlp does not populate the singular ``thumbnail`` field for channels; the
    avatar lives in the ``thumbnails`` list alongside the wide banner images.
    Prefer the explicit uncropped avatar, then the largest square thumbnail,
    then any thumbnail, so we never pick the banner over the avatar.
    """
    singular = info.get("thumbnail")
    if singular:
        return singular
    thumbs = info.get("thumbnails") or []
    for t in thumbs:
        if t.get("id") == "avatar_uncropped" and t.get("url"):
            return t["url"]
    squares = [t for t in thumbs
               if t.get("url") and t.get("width") and t.get("width") == t.get("height")]
    if squares:
        return max(squares, key=lambda t: t["width"])["url"]
    for t in reversed(thumbs):
        if t.get("url"):
            return t["url"]
    return None


def _handle_from(info: dict) -> str | None:
    """The channel's @handle, from yt-dlp's `uploader_id`. Older channels without a
    handle report their channel ID there instead, which is not a handle."""
    uploader_id = info.get("uploader_id")
    return uploader_id if isinstance(uploader_id, str) and uploader_id.startswith("@") else None


def fetch_channel_metadata(channel_url: str, delay: float = 1.5) -> ChannelMetadata:
    try:
        with yt_dlp.YoutubeDL(_CHANNEL_YDL_OPTS) as ydl:
            info = ydl.extract_info(channel_url, download=False)

        channel_id = info.get("channel_id") or info.get("id", "")
        channel_name = info.get("channel") or info.get("uploader") or info.get("title", "")
        url = info.get("channel_url") or info.get("webpage_url") or channel_url

        return ChannelMetadata(
            channel_id=channel_id,
            channel_name=channel_name,
            channel_url=url,
            description=info.get("description"),
            subscriber_count=info.get("channel_follower_count"),
            thumbnail_url=_pick_channel_thumbnail(info),
            handle=_handle_from(info),
            fetch_status=FetchStatus.OK,
        )
    except yt_dlp.utils.DownloadError as exc:
        message = _clean_error_message(str(exc))
        status = _classify_error(message)
        logger.warning("%s %s: %s", status, channel_url, message)
        return ChannelMetadata(
            channel_id="",
            channel_name="",
            channel_url=channel_url,
            fetch_status=status,
            fetch_error=message,
        )
    finally:
        if delay > 0:
            time.sleep(delay)
