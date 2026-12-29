import sqlite3
from contextlib import closing

import pytest

from crawler import metadata_fetcher
from webapp.api import cors_json
from webapp.app import create_app
from webapp.callers import Caller, current_caller, open_to

EXTENSION_ORIGIN = "moz-extension://0c5e1d7a-1111-4222-8333-444455556666"


@pytest.mark.parametrize("origin, host, caller", [
    ("http://localhost:8080", "localhost:8080", Caller.OWN_PAGE),
    ("http://127.0.0.1:8080", "127.0.0.1:8080", Caller.OWN_PAGE),
    ("http://[::1]:8080", "[::1]:8080", Caller.OWN_PAGE),
    ("http://localhost:9999", "localhost:8080", Caller.OTHER),
    # A site that points its own domain at this machine: the two agree, but aren't us.
    ("http://evil.example", "evil.example", Caller.OTHER),
    (EXTENSION_ORIGIN, "localhost:8080", Caller.EXTENSION),
    ("https://www.youtube.com", "localhost:8080", Caller.YOUTUBE),
    ("https://m.youtube.com", "localhost:8080", Caller.YOUTUBE),
    ("https://youtube.com", "localhost:8080", Caller.YOUTUBE),
    ("http://www.youtube.com", "localhost:8080", Caller.OTHER),
    ("https://www.youtube.com:444", "localhost:8080", Caller.OTHER),
    ("https://notyoutube.com", "localhost:8080", Caller.OTHER),
    ("https://youtube.com.evil.example", "localhost:8080", Caller.OTHER),
    ("https://evil.example/.youtube.com", "localhost:8080", Caller.OTHER),
    ("https://a@b.youtube.com", "localhost:8080", Caller.OTHER),
    ("https://evil.example,https://www.youtube.com", "localhost:8080", Caller.OTHER),
    (f"{EXTENSION_ORIGIN},https://evil.example", "localhost:8080", Caller.OTHER),
    ("null", "localhost:8080", Caller.OTHER),
    ("", "localhost:8080", Caller.OTHER),
    ("http://[", "localhost:8080", Caller.OTHER),
    ("http://localhost:99999", "localhost:8080", Caller.OTHER),
    ("http://localhost:99999", "localhost:99999", Caller.OTHER),
])
def test_current_caller(app, origin, host, caller):
    with app.test_request_context(headers={"Origin": origin, "Host": host}):
        assert current_caller() is caller


def test_no_origin_is_nobody_we_know(app):
    with app.test_request_context():
        assert current_caller() is Caller.OTHER


def test_the_host_name_is_ours_whatever_its_capitals(app):
    named = create_app(app.config["DATABASE"], host="MyMac.local")
    with named.test_request_context(headers={"Origin": "http://mymac.local", "Host": "mymac.local"}):
        assert current_caller() is Caller.OWN_PAGE


def test_open_to_survives_the_api_decorators():
    for view in (open_to(Caller.EXTENSION)(cors_json(dict)), cors_json(open_to(Caller.EXTENSION)(lambda: {}))):
        assert view._open_to == {Caller.EXTENSION}


EXTENSION, YOUTUBE = Caller.EXTENSION, Caller.YOUTUBE
OPEN = {  # route -> who besides our own pages may use it
    "/api/add": {EXTENSION, YOUTUBE}, "/api/status": {EXTENSION}, "/api/status/batch": {EXTENSION},
    "/api/hide": {EXTENSION}, "/api/channel/status": {EXTENSION}, "/api/channel/add": {EXTENSION},
    "/api/watch-later/add": {EXTENSION}, "/api/watch-later/remove": {EXTENSION},
    "/api/watch-later/status": {EXTENSION}, "/api/favorite/add": {EXTENSION},
    "/api/favorite/remove": {EXTENSION}, "/api/favorite/status": {EXTENSION},
    "/videos/<video_id>/unhide": {EXTENSION}, "/videos/<video_id>/delete": {EXTENSION},
    "/api/channel/favorite/add": {EXTENSION}, "/api/channel/favorite/remove": {EXTENSION},
    "/api/channel/favorite/status": {EXTENSION}, "/api/channel/hide": {EXTENSION},
    "/api/channel/unhide": {EXTENSION}, "/api/channel/delete": {EXTENSION},
}
ORIGINS = {
    Caller.OWN_PAGE: "http://localhost", EXTENSION: EXTENSION_ORIGIN, YOUTUBE: "https://www.youtube.com",
    Caller.OTHER: "https://evil.example", None: None,
}
VIDEO = {"url": "https://www.youtube.com/watch?v=aaaaaaaaaa1"}


@pytest.fixture
def anyone(app, monkeypatch):
    """A client that sends no Origin unless told to. Nothing reaches YouTube or the AI."""
    def unreachable(*args, **kwargs):
        raise RuntimeError("no network in tests")
    for name in ("fetch_metadata", "fetch_channel_metadata"):
        monkeypatch.setattr(metadata_fetcher, name, unreachable)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    app.config["PROPAGATE_EXCEPTIONS"] = False
    with app.test_client() as c:
        yield c


def _from(origin):
    return {"Origin": origin} if origin else {}


def _contents(client):
    with closing(sqlite3.connect(client.application.config["DATABASE"])) as c:
        return list(c.iterdump())


def _changing_rules(app):
    return sorted(r.rule for r in app.url_map.iter_rules() if r.methods - {"GET", "HEAD", "OPTIONS"})


def test_only_these_routes_are_open(app):
    marked = {r.rule: getattr(app.view_functions[r.endpoint], "_open_to", None) for r in app.url_map.iter_rules()}
    assert {rule: who for rule, who in marked.items() if who} == OPEN


@pytest.mark.parametrize("caller", ORIGINS)
def test_who_may_change_things(anyone, caller):
    rules = _changing_rules(anyone.application)
    assert len(rules) > 30
    for rule in rules:
        path = rule.replace("<video_id>", "aaaaaaaaaa1").replace("<channel_id>", "UCa").replace("<int:tag_id>", "1").replace("<int:group_id>", "1")
        assert "<" not in path, rule
        before = _contents(anyone)
        resp = anyone.post(path, json=VIDEO, headers=_from(ORIGINS[caller]))
        allowed = caller is Caller.OWN_PAGE or caller in OPEN.get(rule, ())
        assert (resp.status_code != 403) is allowed, (rule, resp.status_code)
        if not allowed:
            assert _contents(anyone) == before, rule
            assert "Access-Control-Allow-Origin" not in resp.headers
            assert "localhost" in (resp.json["error"] if resp.is_json else resp.text)
            assert resp.is_json is rule.startswith(("/api/", "/tags")) or "/tags" in rule


@pytest.mark.parametrize("path", ["/api/status", "/api/channel/status"])
def test_status_is_not_told_to_other_sites(anyone, path):
    url = "https://www.youtube.com/@somebody" if "channel" in path else VIDEO["url"]
    for caller in (Caller.OTHER, YOUTUBE):
        resp = anyone.get(path, query_string={"url": url}, headers=_from(ORIGINS[caller]))
        assert resp.status_code == 403 and resp.json["status"] == "error"
        assert "Access-Control-Allow-Origin" not in resp.headers
    # Browsers leave Origin out of a page's own GETs. No other site can read this answer.
    resp = anyone.get(path, query_string={"url": url})
    assert resp.status_code == 200 and "Access-Control-Allow-Origin" not in resp.headers


def test_cors_names_the_caller(anyone):
    headers = {**_from(EXTENSION_ORIGIN), "Access-Control-Request-Method": "POST"}
    for resp in (anyone.post("/api/favorite/status", json=VIDEO, headers=headers),
                 anyone.options("/api/favorite/status", headers=headers)):
        assert resp.status_code in (200, 204)
        assert resp.headers["Access-Control-Allow-Origin"] == EXTENSION_ORIGIN
        assert "Origin" in resp.vary


@pytest.mark.parametrize("path, caller", [
    ("/api/add", Caller.OTHER), ("/api/hide", YOUTUBE), ("/videos/aaaaaaaaaa1/favorite", Caller.OTHER),
])
def test_a_refused_preflight_permits_nothing(anyone, path, caller):
    resp = anyone.options(path, headers={**_from(ORIGINS[caller]), "Access-Control-Request-Method": "POST"})
    assert not [h for h in resp.headers.keys() if h.startswith("Access-Control-Allow")]


def test_youtube_may_only_add(anyone):
    resp = anyone.options("/api/add", headers=_from(ORIGINS[YOUTUBE]))
    assert resp.headers["Access-Control-Allow-Origin"] == ORIGINS[YOUTUBE]
    assert anyone.post("/api/add", json=VIDEO, headers=_from(ORIGINS[YOUTUBE])).json["status"] == "exists"


@pytest.mark.parametrize("action", ["unhide", "delete"])
def test_forms_on_the_archived_page_work(client, action):
    assert client.post(f"/videos/aaaaaaaaaa1/{action}", data={}).status_code == 302


@pytest.mark.parametrize("site, counted", [
    ("cross-site", 0), ("same-site", 0), ("same-origin", 1), ("none", 1), (None, 1),
])
def test_a_visit_from_another_site_is_not_counted(anyone, site, counted):
    headers = {"Sec-Fetch-Site": site, "Sec-Fetch-Mode": "navigate", "Sec-Fetch-Dest": "document"} if site else {}
    resp = anyone.get("/visit/aaaaaaaaaa1", headers=headers)
    assert resp.status_code == 302 and resp.location == "https://youtube.com/watch?v=aaaaaaaaaa1"
    with closing(sqlite3.connect(anyone.application.config["DATABASE"])) as c:
        assert c.execute("SELECT personal_view_count FROM videos WHERE id = 1").fetchone()[0] == counted


@pytest.mark.parametrize("path", ["/", "/tags", "/hidden"])
def test_unknown_name_says_changes_are_off(anyone, path):
    assert "--host mymac.local." in anyone.get(path, headers={"Host": "mymac.local:8080"}).text
    assert "--host" not in anyone.get(path, headers={"Host": "localhost:8080"}).text


def test_unknown_paths_are_still_404(anyone):
    assert anyone.post("/no-such-page").status_code == 404
    assert anyone.post("/channels").status_code == 405


@pytest.mark.parametrize("path", [
    "/visit/aaaaaaaaaa1", "/visit/no-such-one", "/videos/aaaaaaaaaa1/tags", "/videos/no-such-one/tags", "/",
])
@pytest.mark.parametrize("mode, dest", [("no-cors", "image"), ("no-cors", "script"), ("navigate", "iframe")])
@pytest.mark.parametrize("site", ["cross-site", "same-site"])
def test_nothing_can_be_loaded_into_another_site(anyone, path, mode, dest, site):
    """Whether an image or script loads would tell the site which videos exist."""
    headers = {"Sec-Fetch-Site": site, "Sec-Fetch-Mode": mode, "Sec-Fetch-Dest": dest}
    assert anyone.get(path, headers=headers).status_code == 403


def test_a_link_from_another_site_opens(anyone):
    headers = {"Sec-Fetch-Site": "cross-site", "Sec-Fetch-Mode": "navigate", "Sec-Fetch-Dest": "document"}
    assert anyone.get("/", headers=headers).status_code == 200


@pytest.mark.parametrize("path, status", [("/", 200), ("/tags", 200), ("/no-such-page", 404), ("/api/status", 400)])
def test_no_page_can_be_framed(client, path, status):
    """Or a click on another site could land on one of our buttons."""
    resp = client.get(path)
    assert resp.status_code == status and resp.headers["X-Frame-Options"] == "DENY"


@pytest.mark.parametrize("action", ["unhide", "delete"])
def test_the_extension_can_read_how_restore_and_delete_went(anyone, action):
    """It can't follow the page's redirect: the page it leads to isn't open to it."""
    for video, status in (("aaaaaaaaaa1", 204), ("no-such-one", 404)):
        resp = anyone.post(f"/videos/{video}/{action}", headers=_from(EXTENSION_ORIGIN))
        assert resp.status_code == status and resp.headers["Access-Control-Allow-Origin"] == EXTENSION_ORIGIN
