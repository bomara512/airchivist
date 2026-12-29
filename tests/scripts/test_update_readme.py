import re
import sqlite3
from pathlib import Path

import pytest

from scripts import update_readme
from scripts.seed_demo_db import run as seed
from webapp.app import create_app

ROOT = Path(__file__).resolve().parents[2]

SHOWCASE = {
    "also": "Everything else",
    "pictures": [
        {"file": "one.jpg", "title": "First", "text": "Why it matters.", "page": "/"},
        {"file": "two.jpg", "title": "Second", "text": "More.", "page": "/tags"},
    ],
}


@pytest.fixture
def client(tmp_path):
    seed(["--output", str(tmp_path / "demo.db")])
    return create_app(str(tmp_path / "demo.db")).test_client()


class TestSection:
    def test_shows_each_picture_with_its_words_in_order(self):
        section = update_readme.render(SHOWCASE)
        parts = ["### First", "Why it matters.", "![First](demo-screenshots/one.jpg)",
                 "### Second", "More.", "![Second](demo-screenshots/two.jpg)", "Everything else"]
        positions = [section.index(part) for part in parts]
        assert positions == sorted(positions)

    def test_replaces_only_what_is_between_the_markers(self):
        readme = f"before\n{update_readme.START}\nold\n{update_readme.END}\nafter\n"
        got = update_readme.replace_section(readme, "new")
        assert got == f"before\n{update_readme.START}\nnew\n{update_readme.END}\nafter\n"
        assert update_readme.replace_section(got, "new") == got

    def test_a_readme_without_markers_is_an_error(self):
        with pytest.raises(update_readme.CannotUpdate, match="markers"):
            update_readme.replace_section("nothing here", "new")


class TestTheRealReadme:
    def test_matches_the_list(self):
        """If this fails, run: python scripts/update_readme.py"""
        readme = (ROOT / "README.md").read_text()
        assert update_readme.replace_section(readme, update_readme.render(update_readme.load())) == readme

    def test_every_picture_exists_and_none_is_left_over(self):
        listed = {picture["file"] for picture in update_readme.load()["pictures"]}
        assert {p.name for p in (ROOT / "demo-screenshots").iterdir() if p.name[0] != "."} == listed
        assert set(re.findall(r"demo-screenshots/([\w.-]+)", (ROOT / "README.md").read_text())) == listed


class TestPages:
    def test_every_listed_page_opens(self, client):
        for picture in update_readme.load()["pictures"]:
            assert client.get(picture["page"]).status_code == 200

    def test_a_review_covers_every_page_of_the_app(self, client):
        pages = set()
        for rule in client.application.url_map.iter_rules():
            if "GET" in rule.methods and not rule.arguments:
                response = client.get(rule.rule)
                if response.status_code == 200 and response.mimetype == "text/html":
                    pages.add(rule.rule)
        assert len(pages) >= 7
        assert pages <= {page.partition("?")[0] for page, _ in update_readme.REVIEW_PAGES.values()}


def test_rediscover_shows_the_same_videos_every_time(tmp_path):
    shelves = []
    for name in ("a.db", "b.db"):
        update_readme.sample_library(tmp_path / name)
        with sqlite3.connect(tmp_path / name) as conn:
            shelves.append(conn.execute("SELECT video_ids FROM rediscover_shelf").fetchall())
        conn.close()
    assert len(shelves[0]) == 1
    assert shelves[0] == shelves[1]


def test_when_a_page_fails_nothing_is_changed(tmp_path, monkeypatch):
    readme, pictures = tmp_path / "README.md", tmp_path / "pictures"
    before = f"{update_readme.START}\nold\n{update_readme.END}\n"
    readme.write_text(before)
    pictures.mkdir()
    (pictures / "old.jpg").write_bytes(b"old")
    monkeypatch.setattr(update_readme, "README", readme)
    monkeypatch.setattr(update_readme, "PICTURES", pictures)

    def take(browser, url, click, path, **options):
        if url.endswith("/channels"):  # the last one
            raise update_readme.CannotUpdate("404")
        path.write_bytes(b"new")
    monkeypatch.setattr(update_readme, "_take", take)
    with pytest.raises(update_readme.CannotUpdate):
        update_readme.update(None, "http://localhost", tmp_path)
    assert readme.read_text() == before
    assert [p.name for p in pictures.iterdir()] == ["old.jpg"]


def test_without_playwright_it_says_what_to_install(monkeypatch, capsys):
    monkeypatch.setitem(__import__("sys").modules, "playwright.sync_api", None)
    with pytest.raises(SystemExit) as exc:
        update_readme.main([])
    assert exc.value.code == 1
    assert ".[screenshots]" in capsys.readouterr().err
