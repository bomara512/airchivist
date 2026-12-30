from collections.abc import Collection
from datetime import datetime
from typing import Any

from flask import Blueprint, abort, g, jsonify, redirect, render_template, request, url_for

from crawler.models import YT_CHANNEL_RE, FetchStatus, canonical_channel_url, extract_video_id
from webapp import db as _db
from webapp.api import ApiStatus, channel_api_route, cors_json, form_or_extension, video_api_route
from webapp.callers import Caller, open_to, started_by_another_site
from webapp.filters import shelf_expires_label
from webapp.pagination import pagination_context, requested_page
from webapp.video_filters import CHOICES, SORTS, GroupBy, VideoListFilters, group_videos

bp = Blueprint("main", __name__)

PAGE_SIZE = 100


@bp.route("/")
def index():
    try:
        filters = VideoListFilters.from_args(request.args)
    except ValueError:
        abort(400)
    is_fragment = bool(request.headers.get("HX-Request"))
    # `kept` stays when everything else is cleared; `clear_url` is None when nothing is on.
    kept = dict(favorites=int(filters.favorites_only) or None,
                sort=filters.sort if filters.sort != "newest" else None, group=filters.group)
    on = filters.active()

    template_vars: dict[str, Any] = dict(
        filters=filters,
        is_fragment=is_fragment,
        clear_url=url_for("main.index", **kept) if on or filters.search else None,
    )
    if is_fragment and request.args.get("append") == "1":
        shown = request.headers.get("Shown-Videos", "").split(",")
        return render_template("_load_more.html", appending=True, **template_vars, **_more_videos(filters, shown))

    total = _db.count_videos(g.db, filters)
    template_vars |= dict(
        total=total,
        out_of=_db.count_videos(g.db, VideoListFilters(
            favorites_only=filters.favorites_only, fetch_status=filters.fetch_status)),
        filter_state=dict(
            counts=_db.count_choices(g.db, filters),
            active=len(on),
            values={name: getattr(filters, name) or "" for name in ("search", "tag", "channel", *CHOICES, "sort", "group")},
        ),
    )
    if is_fragment and request.args.get("part") == "filters":
        return render_template("_filter_line.html", **template_vars)

    if filters.group in tuple(GroupBy):
        page = requested_page(request.args)
        videos = _db.get_all_videos(g.db, filters, limit=PAGE_SIZE, offset=(page - 1) * PAGE_SIZE)
        template_vars |= dict(
            groups=group_videos(videos, filters.group),
            **pagination_context("main.index", requested_page=page, total=total, page_size=PAGE_SIZE))
    else:
        template_vars |= _more_videos(filters)
    if is_fragment:
        return render_template("_video_container.html", **template_vars)

    if not filters.favorites_only:
        template_vars |= _rediscover(_db.get_current_rediscover_shelf(g.db))
    return render_template(
        "index.html",
        channel_choices=_db.get_video_channel_names(g.db),
        tag_choices=_db.get_canonical_tags_for_filter_grouped(g.db),
        choices=CHOICES,
        sorts=SORTS,
        **template_vars,
    )


def _rediscover(shelf: dict) -> dict[str, Any]:
    return dict(shelf=shelf, expires_label=shelf_expires_label(shelf.get("expires_at")))


def _more_videos(filters: VideoListFilters, shown: Collection[str] = ()) -> dict[str, Any]:
    """The next videos that aren't already on the page, and where to ask for those after them."""
    videos = _db.get_all_videos(g.db, filters, limit=PAGE_SIZE + 1, without=shown)
    kept: dict[str, Any] = {k: v for k, v in request.args.items() if k not in ("append", "page", "part")}
    return dict(videos=videos[:PAGE_SIZE],
                more_url=url_for("main.index", **kept, append=1) if len(videos) > PAGE_SIZE else None)


_CHANNEL_SORTS = {  # the direction, and what the page calls it
    "video_count": ("desc", "Most saved videos"),
    "subscriber_count": ("desc", "Most subscribers"),
    "channel_name": ("asc", "Name, A to Z"),
    "date_added": ("desc", "Newest saved"),
}


@bp.route("/channels")
def channels():
    sort = request.args.get("sort", "video_count")
    if sort not in _CHANNEL_SORTS:
        abort(400)
    search = request.args.get("search") or None
    has_videos = request.args.get("has_videos") == "1"
    favorites = request.args.get("favorites") == "1"
    is_fragment = bool(request.headers.get("HX-Request"))
    filters = dict(search=search, has_videos=has_videos, favorites_only=favorites)
    is_search = bool(search or has_videos or favorites)

    # "Load more" says how many are already in the list, rather than which page it wants:
    # archiving takes channels out, and page 2 would then skip as many.
    total = _db.count_channels(g.db, **filters)
    offset = min(max(request.args.get("offset", 0, type=int), 0), total)
    template_vars = dict(
        channels=_db.get_channels_page(g.db, sort_by=sort, sort_dir=_CHANNEL_SORTS[sort][0], **filters,
                                       offset=offset, page_size=PAGE_SIZE),
        more_url=url_for("main.channels", sort=sort, search=search, has_videos=int(has_videos) or None,
                         favorites=int(favorites) or None, append=1)
        if offset + PAGE_SIZE < total else None,
        current_sort=sort,
        sorts={name: label for name, (_, label) in _CHANNEL_SORTS.items()},
        current_search=search,
        has_videos=has_videos,
        favorites_only=favorites,
        is_search=is_search,
        is_fragment=is_fragment,
        place="favorites" if favorites else "list",
    )
    if is_fragment and request.args.get("append") == "1":
        return render_template("_channels_load_more.html", **template_vars)

    template_vars["channel_count"] = total
    template_vars["explore"] = _db.get_explore(g.db, new_visit=not is_fragment)
    if is_fragment and request.args.get("part") == "top":
        return render_template("_channels_above.html", **template_vars)
    return render_template("_channels_container.html" if is_fragment else "channels.html", **template_vars)


@bp.route("/channels/explore/refresh", methods=["POST"])
def channels_explore_refresh():
    _db.refresh_explore(g.db)
    return "", 204


@bp.route("/channels/<channel_id>/explore/remove", methods=["POST"])
def channel_skip_explore(channel_id):
    if _db.get_channel(g.db, channel_id) is None:
        abort(404)
    return jsonify(was=_db.skip_explore(g.db, channel_id))


def _is_date(value) -> bool:
    try:
        return value is None or bool(datetime.fromisoformat(value))
    except (TypeError, ValueError):
        return False


@bp.route("/channels/<channel_id>/put-back", methods=["POST"])
def channel_put_back(channel_id):
    data = request.get_json(silent=True)
    was = data.get("was") if isinstance(data, dict) else None
    if (not isinstance(was, dict) or set(was) not in ({"date_hidden"}, {"explore_since", "date_last_explored"})
            or not all(map(_is_date, was.values()))):
        abort(400)
    if _db.get_channel(g.db, channel_id) is None:
        abort(404)
    _db.put_channel_back(g.db, channel_id, was)
    return "", 204


@bp.route("/channels/archived")
def channels_archived():
    page = requested_page(request.args)
    total = _db.count_channels(g.db, archived=True)
    pagination = pagination_context(
        "main.channels_archived", requested_page=page, total=total, page_size=PAGE_SIZE)
    return render_template(
        "channels-archived.html",
        channels=_db.get_channels_page(g.db, sort_by="date_hidden", archived=True,
                                       offset=(pagination["page"] - 1) * PAGE_SIZE, page_size=PAGE_SIZE),
        **pagination,
    )


@bp.route("/channels/<channel_id>/visit")
def channel_visit(channel_id):
    channel = _db.get_channel(g.db, channel_id)
    if channel is None:
        abort(404)
    if not started_by_another_site():
        _db.record_channel_opened(g.db, channel_id)
    return redirect(channel["channel_url"])


@bp.route("/visit/<video_id>")
def visit(video_id):
    row = _db.get_video_by_id(g.db, video_id)
    if row is None:
        abort(404)
    if not started_by_another_site():
        _db.record_visit(g.db, video_id)
    return redirect(row["url"])


@bp.route("/api/add", methods=["POST", "OPTIONS"])
@open_to(Caller.EXTENSION, Caller.YOUTUBE)
@cors_json
def api_add():
    video_id = extract_video_id((request.get_json(silent=True) or {}).get("url"))
    if video_id is None:
        return {"status": ApiStatus.ERROR, "error": "Not a YouTube video URL"}, 400

    existing = _db.get_video_by_id(g.db, video_id)
    if existing and existing.get("fetch_status") == FetchStatus.OK:
        if existing.get("is_hidden"):
            return {"status": ApiStatus.HIDDEN, "title": existing.get("title")}
        _db.record_visit(g.db, video_id)
        return {"status": ApiStatus.EXISTS, "title": existing.get("title")}

    # Imported locally so tests can monkeypatch crawler.metadata_fetcher.fetch_metadata.
    from crawler.metadata_fetcher import fetch_metadata
    meta = fetch_metadata(video_id, delay=0)
    _db.add_video(
        g.db,
        video_id=meta.video_id,
        url=meta.url,
        title=meta.title,
        description=meta.description,
        channel_name=meta.channel_name,
        channel_id=meta.channel_id,
        yt_view_count=meta.yt_view_count,
        duration_seconds=meta.duration_seconds,
        thumbnail_url=meta.thumbnail_url,
        date_published=meta.date_published.isoformat() if meta.date_published else None,
        fetch_status=meta.fetch_status,
        fetch_error=meta.fetch_error,
        yt_tags=[*meta.yt_categories, *meta.yt_tags],
    )

    # A failed fetch is reported with HTTP 200: the row was still written, and
    # the extension shows the error text rather than treating it as a transport
    # failure.
    if meta.fetch_status != FetchStatus.OK:
        return {"status": ApiStatus.ERROR, "error": meta.fetch_error or "fetch failed"}

    _db.update_channel_from_video(g.db, meta.channel_id, meta.channel_name, meta.channel_handle)
    _db.record_visit(g.db, video_id)
    return {"status": ApiStatus.ADDED, "title": meta.title}


def _channel_status(channel: dict) -> dict:
    status = ApiStatus.HIDDEN if channel["is_hidden"] else ApiStatus.EXISTS
    # channel_url: the extension's page may be at an address the later actions wouldn't recognize
    return {"status": status, "channel_name": channel["channel_name"], "channel_url": channel["channel_url"]}


@bp.route("/api/channel/status", methods=["GET", "OPTIONS"])
@open_to(Caller.EXTENSION)
@cors_json
def api_channel_status():
    url = (request.args.get("url") or "").strip()
    if not YT_CHANNEL_RE.search(url):
        return {"status": ApiStatus.ERROR, "error": "Not a YouTube channel URL"}, 400

    existing = _db.get_bookmarked_channel(g.db, url)
    return _channel_status(existing) if existing else {"status": ApiStatus.NOT_FOUND}


@bp.route("/api/channel/add", methods=["POST", "OPTIONS"])
@open_to(Caller.EXTENSION)
@cors_json
def api_channel_add():
    data = request.get_json(silent=True) or {}
    url = (data.get("url") or "").strip()
    if not YT_CHANNEL_RE.search(url):
        return {"status": ApiStatus.ERROR, "error": "Not a YouTube channel URL"}, 400

    existing = _db.get_bookmarked_channel(g.db, url)
    if existing:
        return _channel_status(existing)

    # Imported locally so tests can monkeypatch crawler.metadata_fetcher.fetch_channel_metadata.
    from crawler.metadata_fetcher import fetch_channel_metadata
    meta = fetch_channel_metadata(url, delay=0)
    # HTTP 200 on a failed fetch, as in api_add: the caller shows the message.
    if meta.fetch_status != FetchStatus.OK:
        return {"status": ApiStatus.ERROR, "error": meta.fetch_error or "fetch failed"}

    # The pre-check misses a bookmarked channel when this page's address is a form it
    # was not bookmarked under; the fetch has now resolved its channel ID. Still
    # upsert, to refresh its details (and handle); the first bookmark address is kept.
    known = _db.get_channel(g.db, meta.channel_id)
    _db.upsert_channel(g.db, meta, source_url=canonical_channel_url(url))
    if known and known["source_url"]:
        return _channel_status({**known, "channel_name": meta.channel_name})
    return {"status": ApiStatus.ADDED, "channel_name": meta.channel_name}


@bp.route("/api/channel/favorite/add", methods=["POST", "OPTIONS"])
@open_to(Caller.EXTENSION)
@channel_api_route
def api_channel_favorite_add(channel):
    _db.set_channel_favorite(g.db, channel["channel_id"], True)
    return {"status": ApiStatus.ADDED}


@bp.route("/api/channel/favorite/remove", methods=["POST", "OPTIONS"])
@open_to(Caller.EXTENSION)
@channel_api_route
def api_channel_favorite_remove(channel):
    _db.set_channel_favorite(g.db, channel["channel_id"], False)
    return {"status": ApiStatus.REMOVED}


@bp.route("/api/channel/favorite/status", methods=["POST", "OPTIONS"])
@open_to(Caller.EXTENSION)
@channel_api_route
def api_channel_favorite_status(channel):
    return {"is_favorite": bool(channel["is_favorite"])}


@bp.route("/api/channel/hide", methods=["POST", "OPTIONS"])
@open_to(Caller.EXTENSION)
@channel_api_route
def api_channel_hide(channel):
    _db.archive_channel(g.db, channel["channel_id"])
    return _channel_status({**channel, "is_hidden": True})


@bp.route("/api/channel/unhide", methods=["POST", "OPTIONS"])
@open_to(Caller.EXTENSION)
@channel_api_route
def api_channel_unhide(channel):
    _db.restore_channel(g.db, channel["channel_id"])
    return _channel_status({**channel, "is_hidden": False})


@bp.route("/api/channel/delete", methods=["POST", "OPTIONS"])
@open_to(Caller.EXTENSION)
@channel_api_route
def api_channel_delete(channel):
    if not _db.delete_channel(g.db, channel["channel_id"]):
        return {"status": ApiStatus.ERROR, "error": "Archive the channel before deleting it"}, 409
    return {"status": ApiStatus.REMOVED}


@bp.route("/counts")
def counts():
    """For the left menu, after something on the page changed."""
    return jsonify(_db.get_counts(g.db))


@bp.route("/install")
def install():
    return render_template("install.html")


@bp.route("/watch-later")
def watch_later():
    queue = _db.get_watch_later_queue(g.db)
    return render_template(
        "watch-later.html",
        queue=queue,
    )


@bp.route("/videos/<video_id>/change", methods=["POST"])
def video_change(video_id):
    """Everything a video's menu does. Answers with what `put_back` needs to undo it."""
    data = request.get_json(silent=True)
    change = data.get("change") if isinstance(data, dict) else None
    if not isinstance(change, str) or change not in set(_db.VideoChange):
        abort(400)
    was = _db.change_video(g.db, video_id, _db.VideoChange(change))
    if was is None:
        abort(404)
    return jsonify(was=was)


def _is_place(value) -> bool:
    return type(value) is int and value >= 1


_WAS_FIELDS = {
    "favorite": lambda v: isinstance(v, bool),
    "archived": lambda v: isinstance(v, bool),
    "archived_at": lambda v: v is None or isinstance(v, str),
    "queue": lambda v: v is None or _is_place(v),
    "queued_at": lambda v: isinstance(v, str),
    "shelf": _is_place,
    "shelf_set": lambda v: isinstance(v, str),
}


@bp.route("/videos/<video_id>/put-back", methods=["POST"])
def video_put_back(video_id):
    data = request.get_json(silent=True)
    was = data.get("was") if isinstance(data, dict) else None
    if (not isinstance(was, dict) or not was or ("shelf" in was) != ("shelf_set" in was)
            or not all(name in _WAS_FIELDS and _WAS_FIELDS[name](value) for name, value in was.items())):
        abort(400)
    if not _db.get_video_by_id(g.db, video_id):
        abort(404)
    _db.put_back(g.db, video_id, was)
    return "", 204


@bp.route("/videos/<video_id>/unhide", methods=["POST"])
@open_to(Caller.EXTENSION)
@form_or_extension
def video_unhide(video_id):
    if not _db.get_video_by_id(g.db, video_id):
        abort(404)
    _db.unhide_video(g.db, video_id)
    return redirect(url_for("main.hidden"))


@bp.route("/videos/<video_id>/watch-later/reorder", methods=["POST"])
def watch_later_reorder(video_id):
    data = request.get_json(silent=True) or {}
    position = data.get("position")
    if not isinstance(position, int):
        abort(400)
    moved = _db.reorder_watch_later(g.db, video_id, position)
    if not moved:
        abort(404)
    return "", 204


@bp.route("/videos/<video_id>/delete", methods=["POST"])
@open_to(Caller.EXTENSION)
@form_or_extension
def video_delete(video_id):
    if not _db.get_video_by_id(g.db, video_id):
        abort(404)
    _db.delete_video(g.db, video_id)
    return redirect(url_for("main.hidden"))


@bp.route("/hidden")
def hidden():
    sort = request.args.get("sort") or "newest"
    page = requested_page(request.args)
    try:
        videos = _db.get_hidden_videos(g.db, sort, limit=PAGE_SIZE, offset=(page - 1) * PAGE_SIZE)
    except ValueError:
        abort(400)

    return render_template(
        "hidden.html",
        videos=videos,
        sort=sort,
        sorts=SORTS,
        **pagination_context("main.hidden", requested_page=page, total=_db.count_hidden_videos(g.db), page_size=PAGE_SIZE),
    )


@bp.route("/api/status", methods=["GET", "OPTIONS"])
@open_to(Caller.EXTENSION)
@cors_json
def api_status():
    video_id = extract_video_id(request.args.get("url"))
    if video_id is None:
        return {"status": ApiStatus.ERROR, "error": "Not a YouTube URL"}, 400
    video = _db.get_video_by_id(g.db, video_id)
    if video is None:
        return {"status": ApiStatus.NOT_FOUND}
    status = ApiStatus.HIDDEN if video.get("is_hidden") else ApiStatus.EXISTS
    return {"status": status, "video_id": video_id, "title": video.get("title")}


@bp.route("/api/status/batch", methods=["POST", "OPTIONS"])
@open_to(Caller.EXTENSION)
@cors_json
def api_status_batch():
    data = request.get_json(silent=True) or {}
    raw_ids = data.get("ids") or []
    ids = [v.strip() for v in raw_ids if isinstance(v, str) and v.strip()][:50]
    found = _db.get_videos_status_batch(g.db, ids)
    # get_videos_status_batch returns raw strings (the DB layer has no business
    # knowing the API vocabulary); coerce at this boundary so the response is
    # uniformly ApiStatus-derived.
    return {vid: ApiStatus(found.get(vid, ApiStatus.NOT_FOUND)) for vid in ids}


@bp.route("/api/hide", methods=["POST", "OPTIONS"])
@open_to(Caller.EXTENSION)
@video_api_route
def api_hide(video):
    _db.hide_video(g.db, video["video_id"])
    return {"status": ApiStatus.HIDDEN, "title": video.get("title")}


@bp.route("/rediscover-shelf/refresh", methods=["POST"])
def rediscover_shelf_refresh():
    return render_template("_rediscover.html", **_rediscover(_db.refresh_rediscover_shelf(g.db)))


@bp.route("/api/watch-later/add", methods=["POST", "OPTIONS"])
@open_to(Caller.EXTENSION)
@video_api_route
def api_watch_later_add(video):
    if not _db.add_to_watch_later(g.db, video["video_id"]):
        return {"status": ApiStatus.ALREADY_IN_QUEUE}, 409
    return {"status": ApiStatus.ADDED}


@bp.route("/api/watch-later/remove", methods=["POST", "OPTIONS"])
@open_to(Caller.EXTENSION)
@video_api_route
def api_watch_later_remove(video):
    if not _db.remove_from_watch_later(g.db, video["video_id"]):
        return {"status": ApiStatus.ERROR, "error": "Not in queue"}, 404
    return {"status": ApiStatus.REMOVED}


@bp.route("/api/watch-later/status", methods=["POST", "OPTIONS"])
@open_to(Caller.EXTENSION)
@video_api_route
def api_watch_later_status(video):
    return {"in_queue": _db.is_in_watch_later(g.db, video["video_id"])}


@bp.route("/api/favorite/add", methods=["POST", "OPTIONS"])
@open_to(Caller.EXTENSION)
@video_api_route
def api_favorite_add(video):
    _db.set_favorite(g.db, video["video_id"], True)
    return {"status": ApiStatus.ADDED}


@bp.route("/api/favorite/remove", methods=["POST", "OPTIONS"])
@open_to(Caller.EXTENSION)
@video_api_route
def api_favorite_remove(video):
    _db.set_favorite(g.db, video["video_id"], False)
    return {"status": ApiStatus.REMOVED}


@bp.route("/api/favorite/status", methods=["POST", "OPTIONS"])
@open_to(Caller.EXTENSION)
@video_api_route
def api_favorite_status(video):
    return {"is_favorite": bool(video.get("is_favorite"))}
