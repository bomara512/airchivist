import sqlite3
from contextlib import closing

import pytest

from webapp import llm_tagger
from webapp.app import create_app

MUSIC, FOOD = 10, 11
ODD = "100% \"é\" _a/b's <b>🍞?&#"


@pytest.fixture
def client(app):
    with closing(sqlite3.connect(app.config["DATABASE"])) as c:
        c.executescript("""
            INSERT INTO tags (id, name, is_canonical) VALUES (10, 'music', 1), (11, 'food', 1), (12, 'chords', 0);
            INSERT INTO video_tags VALUES (1, 12), (3, 12);
            INSERT INTO tag_aliases (pattern, canonical_tag_id) VALUES ('guitar', 10);
            INSERT INTO tag_groups (id, name) VALUES (1, 'hobbies');
        """)
        c.execute("INSERT INTO tags (id, name) VALUES (13, ?)", (ODD.lower(),))
        c.commit()
    with app.test_client() as c:
        yield c


@pytest.fixture
def ai(monkeypatch):
    """Stands in for the AI and records what it was asked; no test may reach the real one."""
    calls = []

    def answer(kind, reply):
        def fake(*args):
            calls.append((kind, *args))
            if isinstance(reply["value"], Exception):
                raise reply["value"]
            return reply["value"]
        return fake

    calls_reply = {"value": []}
    monkeypatch.setattr(llm_tagger, "suggest_for", answer("tags", calls_reply))
    monkeypatch.setattr(llm_tagger, "suggest_group_assignments", answer("groups", calls_reply))
    calls_reply["calls"] = calls
    return calls_reply


def post(client, path, body=None, **headers):
    return client.post(path, json={} if body is None else body,
                       headers={"Origin": "http://localhost", **headers})


def act(client, action, names=(), **rest):
    return post(client, "/tags/act", {"action": action, "names": list(names), **rest})


def included(client, tag):
    return [r["name"] for r in client.get(f"/tags/{tag}/list?view=included").json]


POSTS = [
    ("/tags/act", {"action": "ignore", "names": ["chords"]}), ("/tags/undo", {"undo": {}}),
    ("/tags/new", {"name": "fresh"}), ("/tags/10/rename", {"name": "tunes"}),
    ("/tags/10/merge", {"into": 11}), ("/tags/10/delete", {}), ("/tags/groups", {"name": "fresh"}),
    ("/tags/groups/1/rename", {"name": "fresh"}), ("/tags/groups/1/delete", {}),
    ("/tags/groups/suggest", {}), ("/tags/suggest", {}),
    ("/videos/aaaaaaaaaa1/tags/add", {"name": "food"}), ("/videos/aaaaaaaaaa1/tags/remove", {"tag_id": 10}),
]


class TestOnlyAirchivistsOwnPage:
    def _contents(self, client):
        with closing(sqlite3.connect(client.application.config["DATABASE"])) as c:
            return list(c.iterdump())

    def test_every_post_is_listed_here(self, client):
        rules = {r.rule for r in client.application.url_map.iter_rules()
                 if r.endpoint.startswith("tags.") and "POST" in r.methods}
        assert len(rules) == len(POSTS)

    @pytest.mark.parametrize("path, body", POSTS)
    @pytest.mark.parametrize("headers", [
        {"Origin": "http://evil.example"}, {"Origin": "null"}, {"Origin": "http://localhost:9999"},
        {"Origin": "http://localhost.evil.example"}, {"Origin": ""},
        # A site that points its own domain at this machine: the two agree, but aren't us.
        {"Origin": "http://evil.example", "Host": "evil.example"},
    ])
    def test_others_are_refused(self, client, ai, path, body, headers):
        before = self._contents(client)
        assert post(client, path, body, **headers).status_code == 403
        assert client.post(path, json=body).status_code == 403  # no Origin at all
        assert ai["calls"] == [] and self._contents(client) == before

    @pytest.mark.parametrize("path, body", POSTS)
    def test_a_form_is_refused(self, client, ai, path, body):
        resp = client.post(path, data={"name": "x"}, headers={"Origin": "http://localhost"})
        assert resp.status_code == 415 and ai["calls"] == []

    @pytest.mark.parametrize("host", ["localhost:8080", "127.0.0.1:8080", "[::1]:8080", "192.168.1.20:8080"])
    def test_our_own_addresses_work(self, client, host):
        assert post(client, "/tags/new", {"name": "fresh"}, Origin=f"http://{host}", Host=host).status_code == 200

    def test_the_name_given_to_host_works(self, app, tmp_path):
        named = create_app(app.config["DATABASE"], host="den.local")
        with named.test_client() as c:
            assert post(c, "/tags/new", {"name": "x"}, Origin="http://den.local", Host="den.local").status_code == 200


class TestReading:
    @pytest.mark.parametrize("path", [
        "/tags", "/tags?tag=10&view=could", "/tags?box=ignored", "/tags/data", "/tags/10/data",
        "/tags/10/list?view=could&search=x", "/tags/youtube?name=guitar&tag=10", "/tags/ignored",
        "/tags/preview?new=x", "/tags/preview?merge=10&into=11", "/videos/aaaaaaaaaa1/tags"])
    def test_works_without_the_ai_or_cors(self, client, ai, path):
        resp = client.get(path)
        assert resp.status_code == 200 and ai["calls"] == []
        assert "Access-Control-Allow-Origin" not in resp.headers

    @pytest.mark.parametrize("path, status", [
        ("/tags/1/data", 404), ("/tags/99/list?view=included", 404), ("/tags/10/list?view=nope", 400),
        ("/tags/youtube?name=nope", 404), ("/tags/preview", 400), ("/tags/preview?merge=10&into=99", 409),
        ("/videos/nope/tags", 404)])
    def test_unknown(self, client, path, status):
        resp = client.get(path)
        assert resp.status_code == status and resp.json["error"]

    def test_data(self, client):
        data = client.get("/tags/data").json
        assert data["sidebar"]["unsorted"] == 2 and data["ai"] is False
        assert [r["name"] for r in data["unsorted"]] == ["chords", "thai food"]


class TestActing:
    def test_each_action_and_undo(self, client):
        for action, rest in [("include", {"tag_id": MUSIC}), ("exclude", {"tag_id": MUSIC}), ("ignore", {}),
                             ("new", {"new_name": "strings", "group_id": 1})]:
            resp = act(client, action, ["chords"], **rest)
            assert resp.status_code == 200 and resp.json["names"] == ["chords"], action
            assert post(client, "/tags/undo", {"undo": resp.json["undo"]}).status_code == 200
            assert "chords" in [r["name"] for r in client.get("/tags/data").json["unsorted"]]
        assert act(client, "move", tag_id=MUSIC, group_id=1).status_code == 200
        assert client.get("/tags/10/data").json["group_id"] == 1

    def test_an_odd_name(self, client):
        act(client, "include", [ODD], tag_id=MUSIC)
        assert ODD.lower() in included(client, MUSIC)
        yt = client.get("/tags/youtube", query_string={"name": ODD, "tag": MUSIC})
        assert yt.json["included"] is True

    def test_undo_that_no_longer_applies(self, client):
        undo = act(client, "ignore", ["chords"]).json["undo"]
        act(client, "unignore", ["chords"])
        resp = post(client, "/tags/undo", {"undo": undo})
        assert resp.status_code == 409 and "changed since" in resp.json["error"]

    @pytest.mark.parametrize("body, status", [
        ({}, 400), ([], 400), ({"action": "explode", "names": ["chords"]}, 400),
        ({"action": "ignore", "names": []}, 409), ({"action": "ignore", "names": "chords"}, 400),
        ({"action": "ignore", "names": [1]}, 400), ({"action": "include", "names": ["chords"]}, 400),
        ({"action": "include", "names": ["chords"], "tag_id": "10"}, 400),
        ({"action": "include", "names": ["chords"], "tag_id": True}, 400),
        ({"action": "include", "names": ["chords"], "tag_id": 99}, 409),
        ({"action": "ignore", "names": ["nope"]}, 409),
        ({"action": "new", "names": ["chords"], "new_name": "music"}, 409)])
    def test_bad_requests_say_why(self, client, body, status):
        resp = post(client, "/tags/act", body)
        assert resp.status_code == status and resp.json["error"]


class TestTags:
    def test_new_rename_merge_delete(self, client):
        new = post(client, "/tags/new", {"name": "Strings", "group_id": 1}).json["tag_id"]
        renamed = post(client, f"/tags/{new}/rename", {"name": "tunes"}).json["tag_id"]
        assert post(client, f"/tags/{MUSIC}/merge", {"into": renamed}).status_code == 200
        assert included(client, renamed) == ["tunes", "guitar", "music", "strings"]
        assert post(client, f"/tags/{renamed}/delete").status_code == 200
        assert client.get(f"/tags/{renamed}/data").status_code == 404
        assert post(client, f"/tags/{renamed}/delete").status_code == 409

    @pytest.mark.parametrize("path", ["/tags/new", f"/tags/{MUSIC}/rename"])
    def test_a_taken_name_says_whose(self, client, path):
        resp = post(client, path, {"name": "FOOD"})
        assert resp.status_code == 409 and resp.json["tag_id"] == FOOD

    def test_a_rename_preview_names_the_tag_that_would_give_up_the_old_name(self, client):
        with closing(sqlite3.connect(client.application.config["DATABASE"])) as c:
            c.execute("INSERT INTO tag_aliases (pattern, canonical_tag_id) VALUES ('Music', 11)")
            c.commit()
        assert client.get("/tags/preview?new=tunes&rename=10").json["third_tag"] == "food"
        assert post(client, "/tags/10/rename", {"name": "tunes"}).status_code == 409
        assert post(client, "/tags/10/rename", {"name": "tunes", "take_name": True}).status_code == 200

    def test_a_comma_is_refused(self, client):
        """Cards join a video's Tags with commas."""
        assert post(client, "/tags/new", {"name": "salt, pepper"}).status_code == 409


class TestGroups:
    def test_create_rename_delete(self, client):
        group = post(client, "/tags/groups", {"name": "Kitchen"}).json["group_id"]
        assert post(client, "/tags/groups", {"name": "kitchen"}).status_code == 409
        assert post(client, f"/tags/groups/{group}/rename", {"name": "hobbies"}).status_code == 409
        assert post(client, f"/tags/groups/{group}/rename", {"name": "Pantry"}).status_code == 200
        assert post(client, f"/tags/groups/{group}/delete").status_code == 200
        assert [g["name"] for g in client.get("/tags/data").json["sidebar"]["groups"]] == ["hobbies"]

    def test_suggested_groups_apply_and_undo_together(self, client, ai):
        ai["value"] = [{"canonical_id": t, "group_id": 1} for t in (MUSIC, FOOD)]
        resp = post(client, "/tags/groups/suggest")
        assert resp.json["moved"] == 2
        assert client.get("/tags/data").json["sidebar"]["ungrouped"] == []
        post(client, "/tags/undo", {"undo": resp.json["undo"]})
        assert len(client.get("/tags/data").json["sidebar"]["ungrouped"]) == 2

    def test_nothing_to_group_asks_nothing(self, client, ai):
        for tag in (MUSIC, FOOD):
            act(client, "move", tag_id=tag, group_id=1)
        assert post(client, "/tags/groups/suggest").json == {"moved": 0, "undo": None}
        assert ai["calls"] == []


class TestSuggest:
    def test_asks_once(self, client, ai):
        ai["value"] = [{"name": "chords", "kind": "tag", "tag": "music", "new_name": None}]
        rows = post(client, "/tags/suggest").json["unsorted"]
        assert rows[0]["suggestion"] == {"kind": "tag", "tag_id": MUSIC, "name": "music"}
        assert rows[1] == {"name": "thai food", "videos": 2, "suggestion": None, "asked": True}
        kind, names, tags = ai["calls"][0]
        assert names == ["chords", "thai food"] and {"name": "music", "videos": 2} in tags
        post(client, "/tags/suggest")
        assert len(ai["calls"]) == 1
        post(client, "/tags/suggest", {"retry_none": True})
        assert ai["calls"][1][1] == ["thai food"]

    @pytest.mark.parametrize("error, says", [
        (llm_tagger.LLMUnavailableError("sk-secret"), "ANTHROPIC_API_KEY"),
        (llm_tagger.LLMRequestError("sk-secret"), "try again"),
        (llm_tagger.LLMResponseError("sk-secret"), "unusable"),
        (llm_tagger.LLMError("sk-secret"), "server log")])
    @pytest.mark.parametrize("path", ["/tags/suggest", "/tags/groups/suggest"])
    def test_failure(self, client, ai, path, error, says):
        ai["value"] = error
        resp = post(client, path)
        assert resp.status_code == 502 and says in resp.json["error"] and "secret" not in resp.json["error"]
        assert client.get("/tags/data").json["unsorted"][0]["asked"] is False

    def test_anything_else_is_not_hidden(self, client, ai):
        ai["value"] = RuntimeError("bug")
        with pytest.raises(RuntimeError):
            post(client, "/tags/suggest")


class TestCards:
    V = "/videos/aaaaaaaaaa1/tags"

    def test_add_remove_put_back(self, client):
        pills = post(client, f"{self.V}/add", {"name": " Food"}).json["pills"]
        assert ">food</a>" in pills and ">+1</button>" in pills
        assert client.get(self.V).json["shown"][0]["by_hand"] is True
        pills = post(client, f"{self.V}/remove", {"tag_id": MUSIC}).json["pills"]
        assert ">food</a>" in pills and "+1" not in pills
        assert client.get(self.V).json["removed"] == [{"id": MUSIC, "name": "music"}]
        assert ">+1</button>" in post(client, f"{self.V}/add", {"name": "music"}).json["pills"]
        assert client.get(self.V).json["removed"] == []

    def test_put_back_works_where_nothing_includes_it_now(self, client):
        post(client, f"{self.V}/remove", {"tag_id": MUSIC})
        act(client, "exclude", ["guitar"], tag_id=MUSIC)
        assert ">music</a>" in post(client, f"{self.V}/add", {"name": "music"}).json["pills"]

    def test_an_unknown_name_needs_create(self, client):
        resp = post(client, f"{self.V}/add", {"name": "muisc"})
        assert resp.status_code == 409 and resp.json["new"] is True
        assert client.get("/tags/preview?new=muisc").json["existing_tag_id"] is None
        assert "muisc" in post(client, f"{self.V}/add", {"name": "muisc", "create": True}).json["pills"]

    @pytest.mark.parametrize("path, body, status", [
        ("/videos/nope/tags/add", {"name": "food"}, 404), ("/videos/nope/tags/remove", {"tag_id": 10}, 404),
        ("/videos/aaaaaaaaaa1/tags/add", {"name": " "}, 409), ("/videos/aaaaaaaaaa1/tags/add", {}, 400),
        ("/videos/aaaaaaaaaa1/tags/remove", {}, 400), ("/videos/aaaaaaaaaa1/tags/remove", {"tag_id": 99}, 409)])
    def test_bad_requests(self, client, path, body, status):
        assert post(client, path, body).status_code == status


class TestAStalePage:
    """`seen` is what the page showed for each YouTube tag; another tab may have changed it."""

    UNSORTED = {"chords": {"in": [], "ignored": False}}

    def test_acting_on_what_another_tab_changed_is_refused(self, client):
        act(client, "include", ["chords"], tag_id=MUSIC)
        for action, rest in (("ignore", {}), ("include", {"tag_id": FOOD}), ("exclude", {"tag_id": MUSIC}),
                             ("new", {"new_name": "strings"})):
            resp = act(client, action, ["chords"], seen=self.UNSORTED, **rest)
            assert resp.status_code == 409 and "changed" in resp.json["error"]
        assert "chords" in included(client, MUSIC)

    def test_ignored_elsewhere_is_a_change_too(self, client):
        act(client, "ignore", ["chords"])
        assert act(client, "include", ["chords"], tag_id=MUSIC, seen=self.UNSORTED).status_code == 409

    def test_what_is_still_true_goes_through(self, client):
        assert act(client, "ignore", ["chords"], seen=self.UNSORTED).status_code == 200
        assert act(client, "exclude", ["guitar"], tag_id=MUSIC, seen={"guitar": {"in": ["music"]}}).status_code == 200

    @pytest.mark.parametrize("seen", [{"chords": 1}, {"chords": {}}, {"chords": {"in": 3}}])
    def test_nonsense(self, client, seen):
        assert act(client, "ignore", ["chords"], seen=seen).status_code == 400


class TestTellingFirst:
    """Making a Tag of a name that is already in use changes other videos, so the page must
    have shown that before it is done."""

    TOLD = {"videos": 2, "taken_from": "music"}  # 'guitar'

    @pytest.mark.parametrize("path, body", [
        ("/tags/act", {"action": "new", "names": ["chords"], "new_name": "guitar"}),
        ("/tags/new", {"name": "guitar"}),
        ("/tags/11/rename", {"name": "Guitar"}),
        ("/videos/aaaaaaaaaa1/tags/add", {"name": "guitar", "create": True})])
    def test_refused_until_told(self, client, path, body):
        for told in (None, {"videos": 1, "taken_from": None}):
            resp = post(client, path, {**body, "told": told})
            assert (resp.status_code, resp.json["tell"]) == (409, self.TOLD)
        assert included(client, MUSIC) == ["music", "guitar"]
        assert post(client, path, {**body, "told": self.TOLD}).status_code == 200
        assert included(client, MUSIC) == ["music"]

    def test_nothing_to_tell(self, client):
        assert post(client, "/tags/new", {"name": "fresh"}).status_code == 200
        # The selection's own videos are no surprise, nor is a name the Tag already includes.
        assert act(client, "new", ["chords"], new_name="chords").status_code == 200
        assert post(client, "/tags/10/rename", {"name": "guitar"}).status_code == 200


def test_groups_answered_after_other_changes(client, ai, monkeypatch):
    def meanwhile(*_):
        with closing(sqlite3.connect(client.application.config["DATABASE"])) as c:
            c.execute("INSERT INTO tag_group_members VALUES (1, 10)")
            c.commit()
        gone = 2
        return [{"canonical_id": MUSIC, "group_id": 1}, {"canonical_id": FOOD, "group_id": gone},
                {"canonical_id": 999, "group_id": 1}]
    monkeypatch.setattr(llm_tagger, "suggest_group_assignments", meanwhile)
    assert post(client, "/tags/groups/suggest").json == {"moved": 0, "undo": None}
    assert client.get("/tags/10/data").json["group_id"] == 1


def test_a_host_name_with_capitals(tmp_path, app):
    named = create_app(app.config["DATABASE"], host="MyMac.local")
    with named.test_client() as c:
        resp = c.post("/tags/groups", json={"name": "x"}, base_url="http://mymac.local",
                      headers={"Origin": "http://mymac.local"})
    assert resp.status_code == 200


def test_videos_of_a_tag(client):
    videos = client.get("/tags/videos?tag=10").json
    assert [v["via"] for v in videos] == [["guitar"], ["guitar"]]
    ids = [v["video_id"] for v in videos]
    resp = post(client, "/tags/act", {"action": "remove_from_videos", "tag_id": MUSIC, "videos": ids})
    assert resp.json["changed"] == 2 and client.get("/tags/videos?tag=10").json == []
    assert [v["edit"] for v in client.get("/tags/videos?tag=10&name=guitar").json] == ["removed"] * 2
    assert post(client, "/tags/act", {"action": "put_back_on_videos", "tag_id": MUSIC, "videos": ids}).status_code == 200
    assert len(client.get("/tags/videos?tag=10").json) == 2
    assert len(client.get("/tags/videos?name=chords").json) == 2


def test_videos_refusals(client):
    assert client.get("/tags/videos").status_code == 400
    assert client.get("/tags/videos?tag=999").status_code == 404
    for videos in (None, "aaaaaaaaaa1", [1]):
        assert post(client, "/tags/act", {"action": "remove_from_videos", "tag_id": MUSIC, "videos": videos}).status_code == 400


def test_excluding_says_what_went_back_to_unsorted(client):
    act(client, "include", ["chords"], tag_id=MUSIC)
    resp = act(client, "exclude", ["chords", ODD.lower()], tag_id=MUSIC)
    assert resp.json["unsorted"] == ["chords"]  # the odd one is on no video
    with closing(sqlite3.connect(client.application.config["DATABASE"])) as c:
        c.execute("INSERT INTO tag_aliases (pattern, canonical_tag_id) VALUES ('Guitar', 11)")
        c.commit()
    assert act(client, "exclude", ["guitar"], tag_id=MUSIC).json["unsorted"] == []  # food still has it


def test_one_undo_for_exclude_then_ignore(client):
    """The page merges the two undos; this is that merge."""
    act(client, "include", ["chords"], tag_id=MUSIC)
    before = client.get("/tags/data").json, included(client, MUSIC)
    first = act(client, "exclude", ["chords", "guitar"], tag_id=MUSIC).json["undo"]
    second = act(client, "ignore", ["chords"]).json["undo"]
    assert second["before"]["chords"] == first["after"]["chords"]
    merged = {"before": {**second["before"], **first["before"]}, "after": {**first["after"], **second["after"]}}
    assert post(client, "/tags/undo", {"undo": merged}).status_code == 200
    assert (client.get("/tags/data").json, included(client, MUSIC)) == before


def test_forget_edits(client):
    video = client.get("/tags/videos?tag=10").json[0]["video_id"]
    post(client, "/tags/act", {"action": "remove_from_videos", "tag_id": MUSIC, "videos": [video]})
    assert post(client, "/tags/act", {"action": "forget_edits", "tag_id": MUSIC, "videos": [video]}).json["changed"] == 1
    assert len(client.get("/tags/videos?tag=10").json) == 2
