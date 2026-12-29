#!/usr/bin/env python3
"""Rebuild the README's Features section, words and pictures, from docs/showcase.toml.

    python scripts/update_readme.py                  # update the README
    python scripts/update_readme.py --review FOLDER  # every page, for looking over the design

Pictures show the sample library, never a real one. Needs the internet, for thumbnails.
"""
import argparse
import os
import random
import shutil
import sqlite3
import sys
import tempfile
import threading
import tomllib
from collections.abc import Iterator
from contextlib import closing, contextmanager
from pathlib import Path

from werkzeug.serving import make_server

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))  # as in seed_demo_db.py

from scripts import seed_demo_db
from webapp.app import create_app
from webapp.db import refresh_rediscover_shelf

README = ROOT / "README.md"
PICTURES = ROOT / "demo-screenshots"
START = "<!-- showcase: made by scripts/update_readme.py from docs/showcase.toml. Don't edit it here. -->"
END = "<!-- /showcase -->"

DESKTOP, PHONE = {"width": 1280, "height": 800}, {"width": 390, "height": 844}

# name -> (page, what to click first)
REVIEW_PAGES: dict[str, tuple[str, list[str]]] = {
    "library": ("/", []),
    "library-search": ("/?search=guitar", []),
    "library-no-results": ("/?search=nothing-matches-this", []),
    "watch-later": ("/watch-later", []),
    "tags": ("/tags", []),
    "tags-one-tag": ("/tags", [".tag-side-item:has-text('beginner-guitar')"]),
    "channels": ("/channels", []),
    "archived-videos": ("/hidden", []),
    "archived-channels": ("/channels/archived", []),
    "install": ("/install", []),
}


class CannotUpdate(Exception):
    """Nothing was changed. The message is shown to the user."""


def load() -> dict:
    return tomllib.loads((ROOT / "docs" / "showcase.toml").read_text())


def render(showcase: dict) -> str:
    parts = [f"### {p['title']}\n\n{p['text']}\n\n![{p['title']}]({PICTURES.name}/{p['file']})"
             for p in showcase["pictures"]]
    return "\n\n".join([*parts, showcase["also"]])


def replace_section(readme: str, section: str) -> str:
    if readme.count(START) != 1 or readme.count(END) != 1:
        raise CannotUpdate("the README's showcase markers are missing")
    before, rest = readme.split(START)
    return f"{before}{START}\n{section}\n{END}{rest.split(END)[1]}"


def sample_library(path: Path) -> None:
    seed_demo_db.run(["--output", str(path)])
    random.seed(1)  # Rediscover picks at random; this way a new picture means a new design
    with closing(sqlite3.connect(path)) as conn:
        conn.row_factory = sqlite3.Row
        refresh_rediscover_shelf(conn)


@contextmanager
def _airchivist(folder: Path) -> Iterator[str]:
    """Airchivist on the sample library, on a free port. Gives its address."""
    os.environ.pop("ANTHROPIC_API_KEY", None)  # the same pictures whether or not there is a key
    sample_library(folder / "sample.db")
    server = make_server("127.0.0.1", 0, create_app(str(folder / "sample.db")), threaded=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()


def _take(browser, url: str, click: list[str], path: Path, *, size: dict, theme: str,
          whole_page: bool = False, scale: int = 1) -> None:
    problems: list[str] = []
    with closing(browser.new_context(viewport=size, color_scheme=theme, device_scale_factor=scale)) as context:
        page = context.new_page()
        page.on("pageerror", lambda error: problems.append(f"script error: {error}"))
        page.on("response", lambda r: r.status >= 400 and problems.append(f"{r.status} for {r.url}"))
        page.on("requestfailed", lambda r: problems.append(f"couldn't load {r.url}"))
        page.goto(url, wait_until="networkidle")
        for selector in click:
            page.click(selector)
        if whole_page:  # pictures further down load only when scrolled to
            for y in range(0, page.evaluate("document.body.scrollHeight"), size["height"]):
                page.evaluate("y => scrollTo(0, y)", y)
                page.wait_for_timeout(100)
            page.evaluate("scrollTo(0, 0)")
        page.wait_for_load_state("networkidle")
        page.mouse.move(0, 0)
        page.screenshot(path=path, type="jpeg", quality=85, full_page=whole_page, animations="disabled")
    if problems:
        raise CannotUpdate(f"{url} didn't load properly:\n  " + "\n  ".join(problems))


def update(browser, address: str, folder: Path) -> None:
    showcase = load()
    readme = replace_section(README.read_text(), render(showcase))
    for picture in showcase["pictures"]:
        _take(browser, address + picture["page"], picture.get("click", []), folder / picture["file"],
              size=DESKTOP, theme="dark", scale=2)
    # Only now that every picture is good.
    PICTURES.mkdir(exist_ok=True)
    for old in PICTURES.iterdir():
        old.unlink()
    for picture in showcase["pictures"]:
        shutil.copy(folder / picture["file"], PICTURES)
    README.write_text(readme)
    print(f"Updated the README and {len(showcase['pictures'])} pictures in {PICTURES.name}/. Look them over.")


def review(browser, address: str, folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    for name, (page, click) in REVIEW_PAGES.items():
        for width, size in (("desktop", DESKTOP), ("phone", PHONE)):
            for theme in ("dark", "light"):
                _take(browser, address + page, click, folder / f"{name}-{width}-{theme}.jpg",
                      size=size, theme=theme, whole_page=True)
    print(f"Saved {len(REVIEW_PAGES) * 4} pictures in {folder}")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Rebuild the README's Features section from the sample library.")
    parser.add_argument("--review", type=Path, metavar="FOLDER",
                        help="Instead, save every page there: light and dark, desktop and phone")
    args = parser.parse_args(argv)
    try:
        from playwright.sync_api import Error, sync_playwright
    except ImportError:
        print('Error: first run: pip install -e ".[screenshots]" && playwright install --only-shell chromium',
              file=sys.stderr)
        sys.exit(1)
    try:
        with (tempfile.TemporaryDirectory() as folder, _airchivist(Path(folder)) as address,
              sync_playwright() as playwright, closing(playwright.chromium.launch()) as browser):
            if args.review:
                review(browser, address, args.review)
            else:
                update(browser, address, Path(folder))
    except (CannotUpdate, Error) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
