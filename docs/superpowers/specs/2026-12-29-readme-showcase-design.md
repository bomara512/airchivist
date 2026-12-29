# README showcase, built by one command

Status: approved 2026-12-29.

## Why

The README's three pictures were taken by hand in August and no longer match the app. Its features and its
pictures are separate lists, so nothing ties one to the other. A UI design review is planned next, which will
make the pictures out of date again and needs every page captured the same way.

## Goals

- One command rebuilds the README's Features section, words and pictures, from the app as it is now.
- The section is a short showcase: three pictures, a line about why each matters, and one line for the rest.
- Pictures use the sample library only, never the user's.
- The same tool captures every page for the design review.

## Not included

- Running it on GitHub. A person should look at the pictures before they are published.
- A picture of the extension. Its popup only opens in Firefox, on a real YouTube page.
- A test that fails when a picture is out of date. It would fail on every small style change.
- Polishing how the section looks. That waits for the design review.

## Approaches

- **A. Playwright, run by hand (chosen).** Made for this, so little code. Adds a developer tool and a one-time
  browser download.
- **B. The Chrome already installed.** Nothing to install, but more code to maintain, and pictures vary with
  Chrome's version.
- **C. A, run by GitHub after each push.** Never forgotten, but it needs permission to change the repository,
  and nobody looks at the pictures first.

## The command

`python scripts/update_readme.py`

1. Builds the sample library in a temporary folder and starts Airchivist on it, on a free port.
2. Opens each listed page in Playwright's browser and waits for its images.
3. Saves the pictures in `demo-screenshots/`, and rewrites the README between two marker comments.

`--review FOLDER` instead saves every page, light and dark, at desktop and phone width, into that folder and
leaves the README alone.

It stops, changing nothing, if a page fails to load, reports an error, or has a picture that didn't load. It
needs the internet, because thumbnails come from YouTube.

## The list

`docs/showcase.toml` holds, for each picture: its title, its line of text, the page, and anything to click
first. It also holds the "Also" line. To change what the README shows, edit this file and run the command.

| Picture | Page |
|---|---|
| Library | `/`, with Rediscover open |
| Tags | `/tags`, with one Tag open |
| Channels | `/channels`, with Explore open |

The Favorites picture goes, since it is the Library with a filter on.

## Sample library

- Rediscover picks at random, so the command fixes its choice. Explore shows every sample channel it can, in a
  fixed order, so it needs nothing.
- The sample Tags are all recorded as added by hand. Their pages would show no YouTube tags, which is the point of
  the picture. They will include YouTube tags instead, as in a real library. This also improves `demo.sh`.
- Dates are relative to today, so they move a little on each run.

## Details that are the builder's call

- Dark theme, 1280 wide, JPEG. The current PNGs total 5.7 MB.
- Playwright goes in its own `screenshots` extra, so neither `.[dev]` nor GitHub's test run installs it.
- Tests run without a browser: the section is built correctly, the README matches the list, and every picture it
  names exists.
- `CLAUDE.md` gets a rule: when a change alters a pictured page, run the command and look at the result.
