"""Who sent a request, and what they may do.

Any website open in the browser can send requests to this server. Browsers say which page
a request came from in its Origin header, and a page can't change that.
"""

import ipaddress
import re
from collections.abc import Callable
from enum import StrEnum
from typing import Any, TypeVar
from urllib.parse import urlsplit

from flask import Response, abort, current_app, jsonify, request
from flask.typing import ResponseReturnValue

View = TypeVar("View", bound=Callable[..., Any])


class Caller(StrEnum):
    OWN_PAGE = "own page"
    EXTENSION = "extension"  # any installed one: each copy of ours has a random ID
    YOUTUBE = "YouTube"      # where the bookmarklet runs
    OTHER = "other"


def host_name(host: str) -> str:
    """`host` without its port, or "" if it isn't a valid address."""
    try:
        parts = urlsplit(f"//{host}")
        parts.port  # noqa: B018 - raises ValueError if it can't be a port
    except ValueError:
        return ""
    return parts.hostname or ""


def is_our_address(host: str) -> bool:
    """Whether `host` is an address of this server, not a name someone pointed at it. No
    website can have a bare IP address or localhost as its name."""
    name = host_name(host)
    if name and name in ("localhost", current_app.config["SERVER_HOST"].lower()):
        return True
    try:
        ipaddress.ip_address(name)
    except ValueError:
        return False
    return True


def current_caller() -> Caller:
    origin = request.headers.get("Origin", "")
    if re.fullmatch(r"moz-extension://[0-9a-f-]+", origin):
        return Caller.EXTENSION
    if re.fullmatch(r"https://([a-z0-9-]+\.)*youtube\.com", origin):
        return Caller.YOUTUBE
    scheme, _, address = origin.partition("://")
    if scheme in ("http", "https") and address == request.host and is_our_address(address):
        return Caller.OWN_PAGE
    return Caller.OTHER


def open_to(*callers: Caller) -> Callable[[View], View]:
    """Let these use a route too. Without it, only our own pages may change anything."""
    def mark(view: View) -> View:
        view._open_to = frozenset(callers)  # type: ignore[attr-defined]
        return view
    return mark


_REFUSED = ("Only Airchivist's own pages can do this. Open it at localhost, its IP address, "
            "or the name given to --host")


def refuse_other_websites() -> ResponseReturnValue | None:
    """The one check, run before every request. A route that changes something is for our own
    pages unless it is marked with `open_to`, so a new route starts out protected."""
    view = current_app.view_functions.get(request.endpoint or "")
    if view is None:
        return None  # a 404 or 405
    others = getattr(view, "_open_to", None)
    if others is None:
        if request.method in ("GET", "HEAD", "OPTIONS"):
            # Another site can't read the answer, but could tell a 404 from a page that loaded
            # by using it as an image or script. A link that opens the page is fine.
            if not started_by_another_site() or _is_link():
                return None
    elif request.method in ("GET", "HEAD") and "Origin" not in request.headers:
        return None  # our own page, or one that can't read the answer
    caller = current_caller()
    if caller is Caller.OWN_PAGE or caller in (others or ()):
        return None
    if request.path.startswith("/api/"):
        return jsonify(status="error", error=_REFUSED), 403
    abort(403, _REFUSED)


def started_by_another_site() -> bool:
    """For GETs, which often carry no Origin. Browsers only say this to localhost and https."""
    return request.headers.get("Sec-Fetch-Site") in ("cross-site", "same-site")


def _is_link() -> bool:
    return (request.headers.get("Sec-Fetch-Mode"), request.headers.get("Sec-Fetch-Dest")) == ("navigate", "document")


def refuse_framing(response: Response) -> Response:
    """In a hidden frame, a click meant for another site would land on one of our buttons."""
    response.headers["X-Frame-Options"] = "DENY"
    return response
