import re
import sqlite3

from flask import Flask, g, request

from webapp import filters as _filters
from webapp.callers import host_name, is_our_address, refuse_framing, refuse_other_websites
from webapp.db import get_stats, get_tag_names, get_watch_later_video_ids, init_webapp_tables


def _regexp(pattern, string):
    return bool(re.search(pattern, string or "", re.IGNORECASE))


def create_app(db_path: str, host: str = "localhost") -> Flask:
    """`host` is the name the server is started on; changes are accepted under it."""
    app = Flask(__name__)
    app.config["DATABASE"] = db_path
    app.config["SERVER_HOST"] = host
    init_webapp_tables(db_path)

    app.before_request(refuse_other_websites)
    app.after_request(refuse_framing)

    @app.after_request
    def cache_fragments_apart(response):
        """htmx fetches fragments from pages' own addresses. Without this, Back could show one."""
        if response.mimetype == "text/html":
            response.vary.add("HX-Request")
        return response

    @app.before_request
    def open_db():
        g.db = sqlite3.connect(app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
        g.db.create_function("regexp", 2, _regexp)

    @app.context_processor
    def inject_address():
        return {"own_address": is_our_address(request.host), "host_name": host_name(request.host)}

    @app.context_processor
    def inject_stats():
        db = g.get("db")
        if db is None:
            return {}
        return {"stats": get_stats(db)}

    @app.context_processor
    def inject_watch_later_ids():
        db = g.get("db")
        if db is None:
            return {"watch_later_ids": set()}
        return {"watch_later_ids": get_watch_later_video_ids(db)}

    @app.context_processor
    def inject_tag_names():
        db = g.get("db")
        if db is None:
            return {"tag_names": []}
        return {"tag_names": get_tag_names(db)}

    @app.teardown_appcontext
    def close_db(exc):
        db = g.pop("db", None)
        if db is not None:
            db.close()

    from webapp import routes, tag_routes
    app.register_blueprint(routes.bp)
    app.register_blueprint(tag_routes.bp)

    app.jinja_env.filters["view_count"] = _filters.format_view_count
    app.jinja_env.filters["date"] = _filters.format_date
    app.jinja_env.filters["duration"] = _filters.format_duration
    app.jinja_env.filters["card_picture"] = _filters.card_picture
    app.jinja_env.filters["shelf_reason"] = _filters.shelf_reason

    return app
