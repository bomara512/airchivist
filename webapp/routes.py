
from flask import Blueprint, abort, g, jsonify, redirect, render_template, request, url_for

from crawler.models import YT_CHANNEL_RE, FetchStatus, canonical_channel_url, extract_video_id
from webapp import db as _db
from webapp.api import ApiStatus, channel_api_route, cors_json, form_or_extension, video_api_route
from webapp.callers import Caller, open_to, started_by_another_site
from webapp.filters import shelf_expires_label
from webapp.pagination import pagination_context, requested_page
from webapp.video_filters import VideoListFilters, group_videos

bp = Blueprint("main", __name__)

PAGE_SIZE = 100


@bp.route("/")
def index():
    filters = VideoListFilters.from_args(request.args)
    append = request.args.get("append") == "1"
    page = requested_page(request.args)

    try:
        total = _db.count_videos(g.db, **filters.db_kwargs())
        videos = _db.get_all_videos(
            g.db,
            sort_by=filters.sort_by, sort_dir=filters.sort_dir,
            group=filters.group, unwatched_first=filters.unwatched_first,
            page=page, page_size=PAGE_SIZE,
            **filters.db_kwargs(),
        )
    except ValueError:
        abort(400)

    template_vars = dict(
        videos=videos,
        channels=_db.get_video_channel_names(g.db),
        canonical_tags=_db.get_canonical_tags_for_filter_grouped(g.db),
        groups=group_videos(videos, filters.group),
        sort_by=filters.sort_by,
        sort_dir=filters.sort_dir,
        current_channel=filters.channel,
        current_tag=filters.tag,
        current_search=filters.search,
        group=filters.group,
        favorites_only=filters.favorites_only,
        watch_status=filters.watch_status,
        current_duration=filters.duration,
        current_added_within=filters.added_within,
        current_fetch_status=filters.fetch_status,
        active_filter_count=filters.active_count,
        **pagination_context("main.index", requested_page=page, total=total, page_size=PAGE_SIZE),
    )

    if request.headers.get("HX-Request"):
        if append:
            return render_template("_load_more.html", **template_vars)
        return render_template("_video_container.html", **template_vars)

    shelf = _db.get_current_rediscover_shelf(g.db)
    template_vars["shelf"] = shelf
    template_vars["expires_label"] = shelf_expires_label(shelf.get("expires_at"))
    return render_template("index.html", **template_vars)


_CHANNEL_SORT_PRESETS = {
    "video_count": ("video_count", "desc"),
    "subscriber_count": ("subscriber_count", "desc"),
    "channel_name": ("channel_name", "asc"),
    "date_added": ("date_added", "desc"),
}


@bp.route("/channels")
def channels():
    sort = request.args.get("sort", "video_count")
    if sort not in _CHANNEL_SORT_PRESETS:
        abort(400)
    sort_by, sort_dir = _CHANNEL_SORT_PRESETS[sort]
    search = request.args.get("search") or None
    has_videos = request.args.get("has_videos") == "1"
    is_fragment = bool(request.headers.get("HX-Request"))
    # A search is one list of results. Otherwise starred channels have their own section,
    # so the list below leaves them out.
    filters = dict(search=search, has_videos=has_videos)
    is_search = bool(search or has_videos)
    listed = dict(**filters, starred=None if is_search else False)

    # "Load more" says how many are already in the list, rather than which page it wants:
    # archiving and starring take channels out, and page 2 would then skip as many.
    total = _db.count_channels(g.db, **listed)
    offset = min(max(request.args.get("offset", 0, type=int), 0), total)
    template_vars = dict(
        channels=_db.get_channels_page(g.db, sort_by=sort_by, sort_dir=sort_dir, **listed,
                                       offset=offset, page_size=PAGE_SIZE),
        more_url=url_for("main.channels", sort=sort, search=search, has_videos=int(has_videos) or None, append=1)
        if offset + PAGE_SIZE < total else None,
        current_sort=sort,
        current_search=search,
        has_videos=has_videos,
        is_search=is_search,
    )
    if is_fragment and request.args.get("append") == "1":
        return render_template("_channels_load_more.html", **template_vars)

    template_vars["channel_count"] = _db.count_channels(g.db, **filters)
    template_vars["archived_count"] = _db.count_channels(g.db, archived=True)
    if not is_search:
        template_vars["starred"] = _db.get_channels_page(
            g.db, sort_by=sort_by, sort_dir=sort_dir, starred=True, page_size=None)
        template_vars["explore"] = _db.get_explore(g.db, new_visit=not is_fragment)
    if is_fragment and request.args.get("part") == "top":
        return render_template("_channels_top.html", **template_vars)
    return render_template("_channels_container.html" if is_fragment else "channels.html",
                           is_fragment=is_fragment, **template_vars)


@bp.route("/channels/explore/refresh", methods=["POST"])
def channels_explore_refresh():
    _db.refresh_explore(g.db)
    return "", 204


@bp.route("/channels/<channel_id>/explore/remove", methods=["POST"])
def channel_skip_explore(channel_id):
    _db.skip_explore(g.db, channel_id)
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


@bp.route("/api/channel/star/add", methods=["POST", "OPTIONS"])
@open_to(Caller.EXTENSION)
@channel_api_route
def api_channel_star_add(channel):
    _db.set_channel_starred(g.db, channel["channel_id"], True)
    return {"status": ApiStatus.ADDED}


@bp.route("/api/channel/star/remove", methods=["POST", "OPTIONS"])
@open_to(Caller.EXTENSION)
@channel_api_route
def api_channel_star_remove(channel):
    _db.set_channel_starred(g.db, channel["channel_id"], False)
    return {"status": ApiStatus.REMOVED}


@bp.route("/api/channel/star/status", methods=["POST", "OPTIONS"])
@open_to(Caller.EXTENSION)
@channel_api_route
def api_channel_star_status(channel):
    return {"is_starred": bool(channel["is_starred"])}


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


@bp.route("/install")
def install():
    return render_template("install.html")


@bp.route("/watch-later")
def watch_later():
    queue = _db.get_watch_later_queue(g.db)
    return render_template(
        "watch-later.html",
        queue=queue,
        queue_count=len(queue),
    )


@bp.route("/videos/<video_id>/favorite", methods=["POST"])
def video_toggle_favorite(video_id):
    video = _db.get_video_by_id(g.db, video_id)
    if not video:
        abort(404)
    new_value = not video.get("is_favorite")
    _db.set_favorite(g.db, video_id, new_value)
    return jsonify({"is_favorite": new_value})


@bp.route("/videos/<video_id>/watched", methods=["POST"])
def video_toggle_watched(video_id):
    video = _db.get_video_by_id(g.db, video_id)
    if not video:
        abort(404)
    new_value = not video.get("is_watched")
    _db.set_watched(g.db, video_id, new_value)
    return jsonify({"is_watched": new_value})


@bp.route("/videos/<video_id>/mark-watched", methods=["POST"])
def video_mark_watched(video_id):
    video = _db.get_video_by_id(g.db, video_id)
    if not video:
        abort(404)
    _db.record_visit(g.db, video_id)
    return "", 204


@bp.route("/videos/<video_id>/rediscover-shelf/remove", methods=["POST"])
def video_remove_from_rediscover_shelf(video_id):
    video = _db.get_video_by_id(g.db, video_id)
    if not video:
        abort(404)
    _db.remove_from_rediscover_shelf(g.db, video_id)
    return "", 204


@bp.route("/videos/<video_id>/hide", methods=["POST"])
def video_hide(video_id):
    if not _db.get_video_by_id(g.db, video_id):
        abort(404)
    _db.hide_video(g.db, video_id)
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
    sort_by = request.args.get("sort_by", "date_added")
    sort_dir = request.args.get("sort_dir", "desc")
    page = requested_page(request.args)
    total = _db.count_hidden_videos(g.db)
    try:
        videos = _db.get_hidden_videos(g.db, sort_by=sort_by, sort_dir=sort_dir, page=page, page_size=PAGE_SIZE)
    except ValueError:
        abort(400)

    return render_template(
        "hidden.html",
        videos=videos,
        sort_by=sort_by,
        sort_dir=sort_dir,
        **pagination_context("main.hidden", requested_page=page, total=total, page_size=PAGE_SIZE),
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
    shelf = _db.refresh_rediscover_shelf(g.db)
    return render_template("_shelf_cards.html", shelf=shelf)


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
