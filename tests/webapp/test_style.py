"""The stylesheet's own rules: readable text, and colors and sizes from one place."""

import re
from pathlib import Path

import pytest

CSS = (Path(__file__).parents[2] / "webapp/static/style.css").read_text()
ROOT, REST = re.match(r"(.*?:root \{.*?\n\})(.*)", CSS, re.S).groups()
TOKENS = dict(re.findall(r"(--[\w-]+):\s*(.+?);", ROOT))


def _color(token: str, theme: str) -> tuple[float, ...]:
    pair = re.fullmatch(r"light-dark\((#\w{6}), (#\w{6})\)", TOKENS[token])
    assert pair, f"{token}: {TOKENS[token]}"
    value = pair[1 if theme == "light" else 2]
    return tuple(int(value[i:i + 2], 16) / 255 for i in (1, 3, 5))


def _brightness(color) -> float:
    red, green, blue = (c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in color)
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


@pytest.mark.parametrize("theme", ["light", "dark"])
@pytest.mark.parametrize("text, behind", [
    *((text, behind) for text in ("--text", "--text-muted")
      for behind in ("--bg", "--bg-elevated", "--bg-recessed", "--bg-hover", "--panel")),
    *(("--accent", behind) for behind in ("--bg", "--bg-elevated", "--panel", "--accent-soft")),
    ("--on-accent", "--accent"), ("--on-accent", "--accent-hover"),
    ("--on-danger", "--danger"), ("--danger", "--bg-elevated"), ("--danger", "--bg"),
])
def test_text_is_readable(theme, text, behind):
    light, dark = sorted((_brightness(_color(t, theme)) for t in (text, behind)), reverse=True)
    assert (light + 0.05) / (dark + 0.05) >= 4.5


def test_colors_and_sizes_come_from_tokens():
    literal = re.compile(r"#[0-9a-fA-F]{3,8}\b|rgba?\(|font-size:\s*[\d.]|font-weight:\s*\d")
    without_ids = re.sub(r"#[\w-]+(?=[^{};]*\{)", "", REST)  # an ID in a selector isn't a color
    found = [line for line in without_ids.splitlines() if literal.search(line) and "/* fixed:" not in line]
    assert found == []


def test_every_token_used_exists():
    assert set(re.findall(r"var\((--[\w-]+)", CSS)) - set(re.findall(r"(--[\w-]+):", CSS)) == set()


def test_every_token_is_used():
    assert {t for t in TOKENS if f"var({t})" not in CSS} == set()
