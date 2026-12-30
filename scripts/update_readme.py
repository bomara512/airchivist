#!/usr/bin/env python3
"""Rebuild the README's Features section, words and pictures, from docs/showcase.toml.

    python scripts/update_readme.py                  # update the README
    python scripts/update_readme.py --review FOLDER  # every page, to look over, and an accessibility check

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
    "library-filters": ("/", ["#filters-button"]),
    "library-menu": ("/", ["#video-grid .more-btn"]),
    "library-edit-tags": ("/", ["#video-grid .more-btn", "role=menuitem[name='Edit tags']"]),
    "library-by-channel": ("/?group=channel", []),
    "library-no-results": ("/?search=nothing-matches-this", []),
    "favorites": ("/?favorites=1", []),
    "watch-later": ("/watch-later", []),
    "tags": ("/tags", []),
    "tags-one-tag": ("/tags", [".tag-side-item:has-text('beginner-guitar')"]),
    "channels": ("/channels", []),
    "archived-videos": ("/hidden", []),
    "archived-delete": ("/hidden", [".more-btn", "role=menuitem[name='Delete permanently']"]),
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


# For each kind of element, its first problem of each sort. Opacity is ignored, so that what shows only
# when pointed at is checked too.
_FIND_PROBLEMS = r"""() => {
  const found = new Map();
  const report = (kind, detail, el, words = '') => {
    const name = el.tagName.toLowerCase() + (el.classList.length ? '.' + el.classList[0] : '');
    if (!found.has(kind + name)) found.set(kind + name, `${kind}${detail}: ${name}${words && ` “${words.slice(0, 40)}”`}`);
  };
  const text = el => el.textContent.replace(/\s+/g, ' ').trim();
  const visible = el => el.checkVisibility({ visibilityProperty: true }) && !el.closest('[inert], [aria-hidden=true]');
  const reachable = el => visible(el) && (!document.querySelector('dialog:modal') || el.closest('dialog:modal'));

  const canvas = new OffscreenCanvas(1, 1).getContext('2d', { willReadFrequently: true });
  const rgba = color => {
    canvas.clearRect(0, 0, 1, 1);
    canvas.fillStyle = color;
    canvas.fillRect(0, 0, 1, 1);
    const [r, g, b, a] = canvas.getImageData(0, 0, 1, 1).data;
    return [r, g, b, a / 255];
  };
  const over = ([r, g, b, a], behind) => [r, g, b].map((c, i) => c * a + behind[i] * (1 - a));
  const behindText = el => {
    const layers = [];
    for (; el; el = el.parentElement) layers.push(rgba(getComputedStyle(el).backgroundColor));
    return layers.reverse().reduce((under, layer) => over(layer, under), rgba('Canvas').slice(0, 3));
  };
  const brightness = color => {
    const [r, g, b] = color.map(c => (c /= 255) <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4);
    return 0.2126 * r + 0.7152 * g + 0.0722 * b;
  };

  for (const el of document.querySelectorAll('body *')) {
    const words = [...el.childNodes].filter(n => n.nodeType === 3).map(n => n.data).join(' ').replace(/\s+/g, ' ').trim();
    if (!words || !visible(el) || el.matches('option, script, style, :disabled, :disabled *')) continue;
    const behind = behindText(el), [a, b] = [brightness(over(rgba(getComputedStyle(el).color), behind)), brightness(behind)];
    const contrast = (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
    if (contrast < 4.5) report('faint text', ` (${contrast.toFixed(1)} to 1)`, el, words);
  }

  for (const el of document.querySelectorAll('a[href], button, input:not([type=hidden]), select, textarea, summary, [role=menuitem]')) {
    if (!reachable(el)) continue;
    const named = (el.getAttribute('aria-labelledby') ?? '').split(' ').map(id => id && document.getElementById(id));
    const name = el.ariaLabel || [...named, ...(el.labels ?? [])].filter(Boolean).map(text).join('')
      || (el.matches('input, select, textarea') ? '' : text(el)) || el.querySelector('img[alt]')?.alt || el.title;
    if (!name) report('no name', '', el);
    const inSentence = getComputedStyle(el).display.startsWith('inline')
      && [...el.parentElement.childNodes].some(n => n.nodeType === 3 && n.data.trim());
    // A click on its label counts, and so does one on what a script has marked with data-hit.
    const box = (el.closest('[data-hit]') ?? (el.labels?.[0]?.contains(el) ? el.labels[0] : el)).getBoundingClientRect();
    if (!inSentence && !el.disabled && Math.min(box.width, box.height) < 23.5) {
      report('small target', ` (${Math.round(box.width)} × ${Math.round(box.height)})`, el, text(el));
    }
  }
  if (document.documentElement.scrollWidth > innerWidth) found.set('wide', 'scrolls sideways');
  return [...found.values()];
}"""


def check_page(page) -> list[str]:
    """What on the page is hard to read, to name or to hit. Not a full accessibility check."""
    return page.evaluate(_FIND_PROBLEMS)


def _take(browser, url: str, click: list[str], path: Path, *, size: dict, theme: str,
          whole_page: bool = False, scale: int = 1) -> list[str]:
    """Take a picture of a page, and give what `check_page` finds on it."""
    problems: list[str] = []
    with closing(browser.new_context(viewport=size, color_scheme=theme, device_scale_factor=scale)) as context:
        page = context.new_page()
        page.on("pageerror", lambda error: problems.append(f"script error: {error}"))
        page.on("response", lambda r: r.status >= 400 and problems.append(f"{r.status} for {r.url}"))
        page.on("requestfailed", lambda r: problems.append(f"couldn't load {r.url}"))
        page.goto(url, wait_until="networkidle")
        if whole_page:  # pictures further down load only when scrolled to
            for y in range(0, page.evaluate("document.body.scrollHeight"), size["height"]):
                page.evaluate("y => scrollTo(0, y)", y)
                page.wait_for_timeout(100)
            page.evaluate("scrollTo(0, 0)")
            page.wait_for_timeout(100)
        for selector in click:
            page.locator(selector).first.scroll_into_view_if_needed()
            page.wait_for_timeout(100)  # or the scrolling closes the menu this opens
            page.click(selector)
        if click:
            page.wait_for_timeout(500)  # for what it asks the server for
        page.wait_for_load_state("networkidle")
        page.mouse.move(0, 0)
        found = check_page(page)
        page.screenshot(path=path, type="jpeg", quality=85, full_page=whole_page and page.evaluate("scrollY === 0"), animations="disabled")
    if problems:
        raise CannotUpdate(f"{url} didn't load properly:\n  " + "\n  ".join(problems))
    return found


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


def review(browser, address: str, folder: Path) -> bool:
    """Save every page's picture and list what `check_page` finds. False if there is something to fix."""
    folder.mkdir(parents=True, exist_ok=True)
    found: dict[str, list[str]] = {}
    for name, (page, click) in REVIEW_PAGES.items():
        for width, size in (("desktop", DESKTOP), ("phone", PHONE)):
            for theme in ("dark", "light"):
                shot = f"{name}-{width}-{theme}"
                for problem in _take(browser, address + page, click, folder / f"{shot}.jpg",
                                     size=size, theme=theme, whole_page=True):
                    if width == "phone" and problem == "scrolls sideways":
                        problem += " on a phone (to fix with phone support)"
                    found.setdefault(problem, []).append(shot)
    print(f"Saved {len(REVIEW_PAGES) * 4} pictures in {folder}")
    for problem, shots in found.items():
        print(f"- {problem}\n    {', '.join(shots[:3])}{f' and {len(shots) - 3} more' if len(shots) > 3 else ''}")
    return all("on a phone" in problem for problem in found)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Rebuild the README's Features section from the sample library.")
    parser.add_argument("--review", type=Path, metavar="FOLDER",
                        help="Instead, save every page there: light and dark, desktop and phone, and list what is hard to read or hit")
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
                if not review(browser, address, args.review):
                    sys.exit(1)
            else:
                update(browser, address, Path(folder))
    except (CannotUpdate, Error) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
