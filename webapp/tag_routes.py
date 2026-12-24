"""The tag page, and the Tag menus on video cards.

Routes only read the request, call the database layer and answer. What an action does is
decided in webapp/db/tag_actions.py. These answer Airchivist's own pages, not the extension,
so they don't go through webapp/api.py and never send its CORS headers.
"""

import ipaddress
from typing import Any
from urllib.parse import urlsplit

from flask import Blueprint, abort, current_app, g, jsonify, make_response, render_template, request
from werkzeug.exceptions import HTTPException

from webapp import db as _db
from webapp import llm_tagger as _llm
from webapp.db import tag_actions as _act
from webapp.db import tag_page as _page
from webapp.db import tag_suggestions as _suggestions
from webapp.db.errors import TagActionError, TagNameTaken
from webapp.db.tags import third_tag_with_name

bp = Blueprint("tags", __name__)

# Never the exception's own text, which could hold anything.
_LLM_MESSAGES = {
    _llm.LLMUnavailableError: "The AI isn't set up: check that the anthropic package is installed "
                              "and ANTHROPIC_API_KEY is set.",
    _llm.LLMRequestError: "Couldn't reach the AI. It may have timed out or be busy; try again in a minute.",
    _llm.LLMResponseError: "The AI's answer was unusable. Try again.",
}


def _is_our_address(host: str) -> bool:
    """Whether `host` is an address of this server, not a name someone pointed at it. No
    website can have a bare IP address or localhost as its name."""
    name = urlsplit(f"//{host}").hostname or ""
    if name in ("localhost", current_app.config["SERVER_HOST"].lower()):
        return True
    try:
        ipaddress.ip_address(name)
    except ValueError:
        return False
    return True


@bp.before_request
def _only_from_our_own_page() -> None:
    """Any website open in the browser can send requests here. Only Airchivist's own pages
    may change Tags or spend the API key."""
    if request.method != "POST":
        return
    if urlsplit(request.headers.get("Origin", "")).netloc != request.host or not _is_our_address(request.host):
        abort(403, "Tags can only be changed from Airchivist's own page, opened at localhost or its IP address")
    if request.mimetype != "application/json":
        abort(415, "Expected JSON")


@bp.errorhandler(HTTPException)
def _http_error(exc: HTTPException):
    return jsonify(error=exc.description), exc.code


@bp.errorhandler(TagActionError)
def _refused(exc: TagActionError):
    return jsonify(error=str(exc), **({"tag_id": exc.tag_id} if isinstance(exc, TagNameTaken) else {})), 409


@bp.errorhandler(_llm.LLMError)
def _llm_failed(exc: _llm.LLMError):
    current_app.logger.warning("AI request failed", exc_info=exc)
    message = next((m for cls, m in _LLM_MESSAGES.items() if isinstance(exc, cls)),
                   "The AI request failed. The server log has the details.")
    return jsonify(error=message), 502


def _field(key: str, kind: type, *, optional: bool = False) -> Any:
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        abort(400, "Expected a JSON object")
    value = body.get(key)
    if value is None and optional:
        return None
    if type(value) is not kind:  # not isinstance: True is an int
        abort(400, f"Missing or wrong: {key}")
    return value


def _names(key: str = "names") -> list[str]:
    names = _field(key, list)
    if not all(isinstance(n, str) for n in names):
        abort(400, f"Missing or wrong: {key}")
    return names


def _seen() -> dict:
    """What the page showed, so that a stale one can't undo another tab's work; see tag_actions."""
    seen = _field("seen", dict, optional=True) or {}
    if not all(isinstance(s, dict) and isinstance(s.get("in"), list) and all(isinstance(t, str) for t in s["in"])
               for s in seen.values()):
        abort(400, "Missing or wrong: seen")
    return seen


def _tell_first(name: str, *, not_news: str | None = None) -> None:
    """Making a Tag of a name in use puts it on other videos, and may take it from another
    Tag. Refuse until the request repeats those facts, which shows the user was told."""
    found = _act.preview_new_tag(g.db, name)
    facts = {"videos": found["videos"], "taken_from": found["taken_from"]}
    if any(facts.values()) and facts["taken_from"] != not_news and _field("told", dict, optional=True) != facts:
        abort(make_response(jsonify(error=f"“{_act.clean_name(name)}” is already in use", tell=facts), 409))


# --- The page ---

def _page_data() -> dict:
    return {"sidebar": _page.get_sidebar(g.db), "unsorted": _page.get_unsorted(g.db), "ai": _llm.is_available()}


@bp.get("/tags")
def page():
    return render_template("tags.html", data=_page_data())


@bp.get("/tags/data")
def data():
    return jsonify(_page_data())


@bp.get("/tags/<int:tag_id>/data")
def tag_data(tag_id: int):
    return jsonify(_page.get_tag(g.db, tag_id) or abort(404, "That Tag no longer exists"))


@bp.get("/tags/<int:tag_id>/list")
def tag_list(tag_id: int):
    view = request.args.get("view")
    if view not in _page.VIEWS:
        abort(400, "Unknown view")
    if _page.get_tag_name(g.db, tag_id) is None:
        abort(404, "That Tag no longer exists")
    return jsonify(_page.get_tag_list(g.db, tag_id, view, request.args.get("search", "")))


@bp.get("/tags/youtube")
def youtube_tag():
    found = _page.get_youtube_tag(g.db, request.args.get("name", ""), request.args.get("tag", type=int))
    return jsonify(found or abort(404, "No YouTube tag has that name"))


@bp.get("/tags/videos")
def videos():
    tag_id, name = request.args.get("tag", type=int), request.args.get("name")
    if tag_id is None and name is None:
        abort(400, "Which videos?")
    if tag_id is not None and _page.get_tag_name(g.db, tag_id) is None:
        abort(404, "That Tag no longer exists")
    return jsonify(_page.get_videos(g.db, tag_id, name))


@bp.get("/tags/ignored")
def ignored():
    return jsonify(_page.get_ignored(g.db, request.args.get("search", "")))


@bp.get("/tags/preview")
def preview():
    source, target = request.args.get("merge", type=int), request.args.get("into", type=int)
    if source is not None and target is not None:
        return jsonify(_act.preview_merge(g.db, source, target))
    found = _act.preview_new_tag(g.db, request.args.get("new") or abort(400, "Nothing to preview"))
    renaming = request.args.get("rename", type=int)
    if renaming is not None:  # renaming merges the old name into the new; see rename_tag
        found["third_tag"] = third_tag_with_name(g.db, renaming, -1)
    return jsonify(found)


@bp.post("/tags/act")
def act():
    action = _field("action", str)
    if action == "include":
        result = _act.include(g.db, _field("tag_id", int), _names(), _seen())
    elif action == "exclude":
        result = _act.exclude(g.db, _field("tag_id", int), _names(), _seen())
    elif action == "ignore":
        result = _act.ignore(g.db, _names(), _seen())
    elif action == "unignore":
        result = _act.unignore(g.db, _names(), _seen())
    elif action == "new":
        new_name, names = _field("new_name", str), _names()
        if _act.clean_name(new_name) not in names:
            _tell_first(new_name)
        result = _act.include_in_new_tag(g.db, new_name, names, _field("group_id", int, optional=True), _seen())
    elif action == "move":
        result = _act.move_tag(g.db, _field("tag_id", int), _field("group_id", int, optional=True))
    elif action == "remove_from_videos":
        result = _act.remove_from_videos(g.db, _field("tag_id", int), _names("videos"))
    elif action == "put_back_on_videos":
        result = _act.put_back_on_videos(g.db, _field("tag_id", int), _names("videos"))
    elif action == "forget_edits":
        result = _act.forget_edits(g.db, _field("tag_id", int), _names("videos"))
    else:
        abort(400, "Unknown action")
    # Excluded, and in no other Tag: the page offers to ignore these too.
    unsorted = {r["name"] for r in _page.get_unsorted(g.db)} if action == "exclude" else set()
    return jsonify(names=result.names, tag_id=result.tag_id, undo=result.undo, changed=result.changed,
                   unsorted=[n for n in result.names if n in unsorted])


@bp.post("/tags/undo")
def undo():
    _act.undo_action(g.db, _field("undo", dict))
    return jsonify({})


# --- Tags and groups ---

@bp.post("/tags/new")
def new():
    _tell_first(_field("name", str))
    return jsonify(tag_id=_act.new_tag(g.db, _field("name", str), _field("group_id", int, optional=True)))


@bp.post("/tags/<int:tag_id>/rename")
def rename(tag_id: int):
    take_name = bool(_field("take_name", bool, optional=True))
    # A name this Tag already includes changes nothing on any video.
    _tell_first(_field("name", str), not_news=_act.require_tag(g.db, tag_id))
    return jsonify(tag_id=_act.rename_tag(g.db, tag_id, _field("name", str), take_name))


@bp.post("/tags/<int:tag_id>/merge")
def merge(tag_id: int):
    into = _field("into", int)
    _db.merge_tags(g.db, tag_id, into, take_name=bool(_field("take_name", bool, optional=True)))
    return jsonify(tag_id=into)


@bp.post("/tags/<int:tag_id>/delete")
def delete(tag_id: int):
    _act.require_tag(g.db, tag_id)
    _db.delete_tag(g.db, tag_id)
    return jsonify({})


@bp.post("/tags/groups")
def new_group():
    return jsonify(group_id=_db.new_tag_group(g.db, _field("name", str)))


@bp.post("/tags/groups/<int:group_id>/rename")
def rename_group(group_id: int):
    _db.rename_tag_group(g.db, group_id, _field("name", str))
    return jsonify({})


@bp.post("/tags/groups/<int:group_id>/delete")
def delete_group(group_id: int):
    _db.delete_tag_group(g.db, group_id)
    return jsonify({})


# --- The AI. Only ever called from a click; see the spec. ---

@bp.post("/tags/suggest")
def suggest():
    names = _suggestions.names_to_ask(g.db, retry_none=bool(_field("retry_none", bool, optional=True)))
    names = names[:_llm.MAX_NAMES]
    if names:
        side = _page.get_sidebar(g.db)
        tags = [t for group in side["groups"] for t in group["tags"]] + side["ungrouped"]
        answers = _llm.suggest_for(names, [{"name": t["name"], "videos": t["videos"]} for t in tags])
        _suggestions.save_suggestions(g.db, names, answers)
    return jsonify(asked=len(names), unsorted=_page.get_unsorted(g.db))


@bp.post("/tags/groups/suggest")
def suggest_groups():
    ungrouped, groups = _db.get_ungrouped_canonicals(g.db), _db.get_tag_groups(g.db)
    answers = _llm.suggest_group_assignments(ungrouped, groups) if ungrouped and groups else []
    # The user may have moved Tags or deleted groups while the AI was thinking.
    ungrouped, groups = _db.get_ungrouped_canonicals(g.db), _db.get_tag_groups(g.db)
    tag_ids, group_ids = {t["id"] for t in ungrouped}, {group["id"] for group in groups}
    moves = {a["canonical_id"]: a["group_id"] for a in answers
             if a["canonical_id"] in tag_ids and a["group_id"] in group_ids}
    if not moves:
        return jsonify(moved=0, undo=None)
    result = _act.move_tags(g.db, moves)
    return jsonify(moved=len(result.undo["moves"]), undo=result.undo)


# --- Video cards ---

def _require_video(video_id: str) -> None:
    if _db.get_video_by_id(g.db, video_id) is None:
        abort(404, "That video isn't in the library")


def _pills(video_id: str) -> str:
    tags = _db.get_canonical_tags_for_video(g.db, video_id)
    return render_template("_tag_pills.html", video={"video_id": video_id, "tags": ",".join(tags)})


@bp.get("/videos/<video_id>/tags")
def video_tags(video_id: str):
    return jsonify(_page.get_tag_reasons(g.db, video_id) or abort(404, "That video isn't in the library"))


@bp.post("/videos/<video_id>/tags/add")
def add_to_video(video_id: str):
    _require_video(video_id)
    name = _act.clean_name(_field("name", str))
    tag_id = _act.preview_new_tag(g.db, name)["existing_tag_id"]
    if tag_id is None and name and not _field("create", bool, optional=True):
        return jsonify(error=f"There is no Tag called “{name}”", new=True), 409
    if tag_id is None:
        _tell_first(name)
        tag_id = _act.new_tag(g.db, name, None)
    _db.add_video_tag(g.db, video_id, tag_id)
    return jsonify(pills=_pills(video_id))


@bp.post("/videos/<video_id>/tags/remove")
def remove_from_video(video_id: str):
    _require_video(video_id)
    tag_id = _field("tag_id", int)
    _act.require_tag(g.db, tag_id)
    _db.remove_video_tag(g.db, video_id, tag_id)
    return jsonify(pills=_pills(video_id))
