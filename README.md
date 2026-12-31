# Airchivist (AI-rchivist)

This is my little playground for getting better at AI-assisted development — practicing prompt engineering, learning Claude Code's skill/plugin ecosystem
well, and building a true feel for working with an AI pair-programmer on a long-lived,
real codebase.

**Airchivist** is a personal video bookmark manager that scratches a long-running itch for me. I have a decade-plus of
YouTube bookmarks that pretty much became invisible the moment they were saved. Airchivist ingests, tags,
and actively resurfaces what I've forgotten about. (YouTube probably does the same thing with an account :-), 
but that's not how I've used it over the years. Just bookmarked interesting videos.)

The [original prompt](prompt.md) that kicked this off spells things out by hand — "use a
test-driven approach, write the test first, make sure it fails, then implement," "create a
separate plan for each component." Now, that kind of process guidance lives in reusable skills (e.g.
[superpowers](https://github.com/obra/superpowers), a Claude Code plugin) so that TDD, structured planning, and code review are things I invoke, not things I re-explain. 

Expect the commit history and docs to reflect this ongoing learning process.

## Features

<!-- showcase: made by scripts/update_readme.py from docs/showcase.toml. Don't edit it here. -->
### Brings back what you forgot

Twenty videos you haven't touched in months, picked fresh each week, above a library you can search and filter.

![Brings back what you forgot](demo-screenshots/library.jpg)

### Your tags, not YouTube's

Sort the many tags YouTube gives your videos into a few of your own. A tag then follows onto every video it fits, including new ones.

![Your tags, not YouTube's](demo-screenshots/tags.jpg)

### Channels worth keeping

Favorite the ones you love, and let Explore bring back the ones you saved and never returned to.

![Channels worth keeping](demo-screenshots/channels.jpg)

**Also:** search and filters, a Watch Later queue you can drag into order, a Firefox extension that saves videos and channels and marks them on YouTube, and optional AI help with sorting tags. Every page works from the keyboard.
<!-- /showcase -->

## Prerequisites

- Python 3.12+
- A Firefox bookmarks export (JSON or HTML) containing YouTube links — export via
  Firefox's Bookmarks Manager (`Ctrl+Shift+O` / `Cmd+Shift+O`) → *Import and Backup* →
  *Backup...* (JSON) or *Export Bookmarks to HTML...*
- (Optional) Node.js 22.22+, 24.15+ or 26+, only needed for the JavaScript tests

## Setup

```bash
git clone https://github.com/bomara512/airchivist.git
cd airchivist
pip install -e .
```

## Try it with sample data

Want to see it running before pointing it at your own bookmarks? This seeds a database with
44 real, public YouTube videos across a mix of topics (coding tutorials, cooking, guitar
lessons, science explainers, and more) — real titles/thumbnails/view counts, but the
favorites/watch-later/tags/watch-history are all fabricated demo data, not anyone's real
activity.

```bash
./demo.sh
```

Open http://localhost:8080. To reset back to a clean demo state:

```bash
python scripts/seed_demo_db.py --output demo.db --force
```

## Ingest your bookmarks

```bash
airchivist-crawler -i path/to/bookmarks.json -o airchivist.db
```

This fetches metadata (title, description, view count, duration, thumbnail, channel) for
every YouTube video and channel link found, via `yt-dlp`. It's polite by default (a delay
between requests) and safe to re-run — already-fetched videos are skipped unless you pass
`--force-refresh`. Run `airchivist-crawler --help` for all options.

The bare `-i`/`-o` form above is unchanged and keeps working exactly as shown. It's shorthand
for the explicit `ingest` subcommand, which takes the same flags:

```bash
airchivist-crawler ingest -i path/to/bookmarks.json -o airchivist.db
```

## Refresh existing videos

Once a library is ingested, re-fetch metadata for the videos most overdue for a check
(view counts drift, videos get deleted or go private) without re-parsing a bookmarks file:

```bash
airchivist-crawler refresh --db airchivist.db
```

Each run refreshes the 200 least recently refreshed videos, starting with any that have
never been refreshed. At the default 1.5-second pause between videos that takes about
10 minutes. A 3,000-video library is fully covered after about 15 runs, so how current it
stays depends on how often you run this. Nothing runs it automatically.

- `--limit N` refreshes N videos instead of 200.
- `--delay SECONDS` changes the pause between videos. Going much lower risks YouTube
  rate-limiting the run.

All output goes to stdout: one `WARNING` line for each video that could not be fetched,
saying why, then a summary line:

```
WARNING crawler.metadata_fetcher: deleted dQw4w9WgXcQ: ERROR: [youtube] dQw4w9WgXcQ: This video is unavailable
refreshed 200 of 2958 (196 ok, 3 deleted, 1 private) in 10m02s
```

To keep a record, redirect it to a file. `>>` appends, so the file collects every run:

```bash
airchivist-crawler refresh --db airchivist.db >> refresh.log
```

A video that fails only because of a network problem is retried the next time its turn
comes round. Run `airchivist-crawler refresh --help` for all options.

## Fill in channel handles

The browser extension recognizes a bookmarked channel on YouTube by its `@handle`,
because that is how YouTube links to channels from video pages. A channel bookmark
records its handle when it is made. For channels bookmarked before that existed, fetch
the handles once:

```bash
airchivist-crawler backfill-handles --db airchivist.db >> backfill-handles.log
```

It fetches each bookmarked channel that has no handle yet, about 11 seconds each at the
default `--delay`, so roughly 2.5–3 hours for 900 channels. It prints a progress line per
channel and ends with `filled N of M handles`. A channel that fails is left as it was,
and is tried again the next time you run it. `--limit N` does only the first N.

Channels rename their handles. `airchivist-crawler refresh` picks up the new handle for any
channel you have saved videos from. For the rest, run `backfill-handles --all` now and then:
it re-fetches every bookmarked channel, not only those without a handle. Ctrl-C stops either
form safely; progress is saved channel by channel.

## Run the app

```bash
airchivist-web --db airchivist.db --port 8080
```

Open http://localhost:8080. The database schema (tags, watch-later, favorites, etc.) is
created and migrated automatically on first run.

Changes are accepted only from Airchivist's own pages, the extension and the bookmarklet. If
you open it by a machine name such as `mymac.local`, start it with `--host mymac.local`, or
you can look but not change anything. That also makes Airchivist listen at that name instead of
localhost, so the bookmarklet stops working, and other computers on your network may be able to
open it; there is no sign-in. Opening it at localhost is simpler.

The database runs in SQLite's WAL mode, so a background metadata refresh never
blocks a page load. SQLite keeps two sidecar files next to it,
`airchivist.db-wal` and `airchivist.db-shm`. Recent changes can be in those files, so
use the commands below rather than copying `airchivist.db` yourself.

## Backing up and restoring

```bash
airchivist-web --db airchivist.db --backup
```

This saves a dated copy in a `backups` folder beside the library and checks that it is good.
Name a folder after `--backup` to put it elsewhere, such as another disk. Old backups are never
deleted for you.

To go back to one, use the file name that `--backup` printed:

```bash
airchivist-web --db airchivist.db --restore backups/airchivist-2026-01-31-090000.db
```

It says what the backup holds and asks before doing anything. The library being replaced is kept
in `backups` too, so a restore can be undone the same way. Both commands work while the webapp is
open; reload its pages after a restore. Don't restore while the crawler is running.

## Browser extension (optional)

1. In Firefox, go to `about:debugging#/runtime/this-firefox`
2. Click **Load Temporary Add-on...** and select `extension/manifest.json`
3. That's it — the extension defaults to `http://localhost:8080`, so it works out of the box
   if you ran the webapp on the default port above. No configuration needed unless you're
   using a different host/port, in which case set it via the extension's storage (see
   `extension/popup/popup.js` for the `airchivistUrl` key).

## Upgrading a library from before 2026-12-23

A video's tags used to be stored as copies and are now worked out from your tag rules.
Convert an existing library once, right after updating and **before adding videos or
changing any tag or rule**. Stop the webapp and back up the library first (see above).

```bash
airchivist-web --db airchivist.db --migrate-computed-tags           # shows what it would do
airchivist-web --db airchivist.db --migrate-computed-tags --apply
```

It checks that every video keeps exactly the tags it showed, and changes nothing if any
would not. Optionally, `--review-tag-overlaps` then walks through tags whose name is also a
rule of another tag, and merges or separates each pair. New libraries need neither.

Updating to the tag page of 2026-12-24 needs no command: the first start updates the
database. Back it up first; AI suggestions stored by older versions are dropped.

## Optional: AI-assisted tag suggestions

Install the extra package once, then set an Anthropic API key before starting the webapp to get a **Suggest Tags** button on the
Tags page. It sends your tag and group names with how many videos
each tag is on, never titles or links, and only when clicked:

```bash
pip install -e ".[ai]"
export ANTHROPIC_API_KEY=sk-ant-...
```

Without it, tagging still works fully — just manually rather than with suggestions.

## Running tests

`pip install -e .` only installs runtime dependencies. Test and lint tooling
(pytest and friends, ruff, mypy, pre-commit — or Jest for the extension) isn't
installed by the Setup steps above — install it first, then run the suites:

```bash
pip install -e ".[dev]"
python -m pytest -q   # backend (Python)

npm install
npm test               # extension (Jest) — requires Node.js
```

The Python tests never use the network; one that tries fails.

A warning from either suite counts as a failure here, not as cleanup for
later — see `CLAUDE.md`.

GitHub runs both suites, and the checks below, on every push. It starts from a clean Linux setup, on
Python 3.12 (the oldest supported) and 3.14. The result is beside each commit, and the settings are in
`.github/workflows/tests.yml`.

## Updating the Features section

One command builds the sample library, takes the pictures and rewrites the section from
`docs/showcase.toml`. It needs Playwright and its browser (about 210 MB), once:

```bash
pip install -e ".[screenshots]"
playwright install --only-shell chromium

python scripts/update_readme.py
```

Add `--review FOLDER` to save every page there instead, light and dark, at desktop and phone width.

## Linting and type checking

`ruff` is the linter and `mypy` the type checker, both configured in
`pyproject.toml`. They come from the same `pip install -e ".[dev]"` above:

```bash
ruff check .          # report
ruff check --fix .    # fix what's auto-fixable
mypy                  # type-check webapp/ and crawler/ (scope is in pyproject.toml)
```

`mypy` runs with three warnings enabled rather than `--strict`, so it flags real
type confusion without demanding that every function be annotated. It must print
`Success` with no notes — a note means it silently skipped a function body.

Pre-commit hooks run both on commit. Installing them is a one-time step per
clone (`pre-commit` itself comes from the dev extras):

```bash
pre-commit install
```

Each hook's `rev` must match the version pinned in the `dev` extras; a test
enforces it, because a hook running a different version than the local command
disagrees with it.
