# Airchivist — Browser Extension

How the Firefox extension works today and why. How it was first built is in git history.

## What it does

- **The toolbar popup** saves the video or channel on the current tab, and changes one already saved.
- **On YouTube itself**, it colors the names of videos and channels that are in the library.

It only talks to Airchivist, at `http://localhost:8080` unless `airchivistUrl` is set in its storage.
There is no options page.

## File Structure

```
extension/
├── manifest.json
├── background.js        # asks Airchivist on behalf of the content script
├── content/content.js   # colors names on YouTube pages
├── popup/               # popup.html, popup.js, popup.css
└── icons/icon.svg
```

Plain JavaScript with no build step.

## Manifest (V2)

MV2, which Firefox still supports. Chrome compatibility is not a goal.

| Permission | Why |
|---|---|
| `bookmarks` | Create Firefox bookmarks |
| `activeTab` | Read the current tab's URL and title without a broad host permission |
| `storage` | Remember the bookmark folder and the Airchivist address |

No permission is needed to call Airchivist: the calls are ordinary cross-origin requests, answered with CORS headers. (`http://localhost:*/*` was listed until 2026-12-24, but Firefox allows no port in such an address and ignored it.) The server accepts the extension by its `moz-extension://` origin and refuses other websites; a route the extension starts using must be marked `@open_to(Caller.EXTENSION)` in `webapp/routes.py`.

---

## The popup

The icon is always active. `run()` reads the tab's address and shows one of three things: a video's state, a channel's state (see `docs/architecture/webapp.md`, "Extension Popup"), or "Not a YouTube video or channel."

For a video, it asks `/api/status` first and nothing is saved until a button is clicked:

- **Not saved**: Add, with optional "Add to Watch Later" and "Mark as favorite" boxes.
- **Saved**: Archive, and toggles for Watch Later and favorite.
- **Archived**: Restore, or Delete permanently. Delete asks for a second click, for videos and channels alike (`onSecondClick`), and a double-click counts as one.

Add (`doAdd`) creates the Firefox bookmark and calls `/api/add` in parallel, on purpose: a video Airchivist can't fetch is still worth a browser bookmark. If only one works, the popup says which. Adding a channel is different and waits for the server's answer first.

Bookmarks go in an "Airchivist" folder. `getOrCreateFolder()` remembers its ID and finds or makes the folder again if it was deleted. The popup closes itself 1.5 s after a success and stays open on an error.

**Decided against**
- *Saving every bookmark made with Ctrl+D* (`browser.bookmarks.onCreated`): it would add videos the user never chose to put in Airchivist.
- *System notifications instead of a popup*: another permission, and harder to dismiss.

---

## Popup internals

- `postJson(url, body)` is the single place a JSON POST is built. Every route the
  popup POSTs a JSON body to goes through it. Three `fetch` calls deliberately do
  not: `/api/status` is a GET with the URL in the query string, and
  `/videos/<id>/unhide` and `/videos/<id>/delete` take no body and answer with a
  bare status rather than JSON (Airchivist's own forms get a redirect from the same routes). Each carries a one-line comment saying so, so the
  next pass doesn't "finish the job" and break them.
- `initToggle(config)` drives any checkbox that mirrors a server-side boolean:
  it reads the current value, enables the checkbox, and on `change` calls the add
  or remove endpoint, reverting the checkbox and showing an inline error if the
  call fails. `initWatchLaterToggle` and `initFavoriteToggle` are three-line
  wrappers supplying the paths, the status key (`in_queue` / `is_favorite`), and
  which `status` values count as success — watch-later accepts two (`added` and
  `already_in_queue`, since re-adding a queued video is not an error), favorites
  one. The two were ~90% identical line for line until 2026-09-25.
- A checkbox whose status fetch fails stays **disabled**: an unknown state has no
  safe toggle direction.
- `.popup-check-label` in `popup.css` styles the five opt-in checkbox labels. Its
  values are literals rather than design tokens on purpose — the popup is a
  separate document and does not load the webapp's `style.css`, so none of its
  custom properties are in scope.

## Error Handling

| Scenario | Behavior |
|---|---|
| Not a YouTube video or channel | Popup says so |
| Airchivist not running (fetch fails) | Popup shows "Airchivist unreachable" and the address it tried. Nothing can be added, because the status check comes first. |
| Airchivist returns `status: error` | Popup shows the error message from the response |
| Bookmark creation fails (duplicate?) | `browser.bookmarks.create` does not deduplicate; a second bookmark is created. This is Firefox's default behavior. |
| Settings not yet configured | Uses defaults (`localhost:8080`, auto-created folder) |

---

## On YouTube pages

### Video titles

`content/content.js` colors titles in place: green (`TITLE_COLOR.exists`) for a saved video, red (`TITLE_COLOR.hidden`) for an archived one, nothing otherwise.

- **The video being watched**: `checkCurrentVideo()` asks through the background script's `fetchStatus`.
- **Related videos in the sidebar**: `scanRelated()` asks about all new cards in one `POST /api/status/batch` (at most 50 IDs, one query). A `MutationObserver` on the sidebar catches cards that load later.
- **Navigation**: YouTube changes pages without reloading, so the script runs again on every `yt-navigate-finish`, with `DOMContentLoaded` for the first page.

**Known limitation:** YouTube's element names change now and then. If colors stop appearing, check the selectors in `_titleH1()` and `scanRelated()` first.

### Channel page title

The content script injects on every YouTube page: `content_scripts.matches` in `manifest.json` is `https://www.youtube.com/*`, and `run()` decides what the page is. It used to list `/watch*`, `/@*`, `/channel/*`, `/c/*` and `/user/*`, but a bare legacy channel address (`youtube.com/OldStyleName`, see below) can be any top-level path, so no narrower pattern can cover it. Widened 2026-12-10.

**Current channel title** — on a channel page, the header title (`CHANNEL_TITLE_SELECTOR`, a comma-separated list of known YouTube channel-header selectors) is colored green (`TITLE_COLOR.exists`) if the channel is bookmarked in Airchivist (see "Bookmarked channels only" under "Channel name on a video page"). An archived channel's title is red (`TITLE_COLOR.hidden`), as an archived video's is.

`content.js` gained `YT_CHANNEL_RE` (an exact copy of `crawler/models.py`'s `YT_CHANNEL_RE`, as is the one in `popup.js`; `tests/crawler/test_models.py` fails if either copy drifts) and `channelUrlFrom()` to derive the canonical channel URL, plus `checkCurrentChannel()` which mirrors `checkCurrentVideo()`'s structure: it re-checks the URL after each `await` so a fast SPA navigation away from the channel (or to a different channel) can't leave a stale green title behind.

`run()` now branches on the URL: video-ID URLs still take the existing `checkCurrentVideo`/`watchRelated` path unchanged; otherwise, if the URL matches `YT_CHANNEL_RE`, `checkCurrentChannel()` runs instead. The existing `yt-navigate-finish`/`DOMContentLoaded` wiring re-triggers `run()` automatically, so it re-branches correctly when navigating between video and channel pages.

**New background action** — `fetchChannelStatus` (in `background.js`, sibling to `fetchStatus`/`fetchStatusBatch`) calls the existing `GET /api/channel/status?url=<canonicalChannelUrl>` and returns `{status: "exists" | "hidden", channel_name, channel_url}` | `{status: "not_found"}` | `{status: "error"}`.

**Known limitation:** `CHANNEL_TITLE_SELECTOR` is a best-effort list of selectors covering known YouTube channel-header DOM shapes as of this writing; like the video-title selectors above, it is DOM-version-dependent and is the first thing to check/extend if the green title stops appearing after a YouTube layout change. The status lookup finds a bookmarked channel by its `channel/UC…` URL, by the URL it was bookmarked under, or by its `@handle` ignoring case (see "Matching by @handle" under "Channel name on a video page"), so every address YouTube itself links to is covered.

**Channel address forms.** `YT_CHANNEL_RE` accepts `channel/UC…`, `c/<name>`, `user/<name>`, `@<handle>`, and, since 2026-12-10, a bare legacy name (`youtube.com/OldStyleName`). YouTube still serves these old-style custom URLs and redirects some `@handles` to them. A bare name is any top-level path made of letters, digits, `_` and `-` that is not one of YouTube's own pages (`watch`, `feed`, `results`, `playlist`, `shorts`, `premium`, …; the list lives in `crawler/models.py` as `_YT_RESERVED_PATHS`). The list also covers families such as `account_*`, `channel_switcher`, `watch_videos` and `create_channel`. A YouTube page still missing from it is mistaken for a channel: the content script gets "not found" and colors nothing, and the popup offers "Add channel". Choosing it fails with yt-dlp's "Unsupported URL" and creates nothing: since 2026-12-23 `doAddChannel` creates the Firefox bookmark only after the server answers "added" (before, it ran both in parallel and left a stray bookmark in the Airchivist folder). The pattern is also anchored to a YouTube host (`www.`, `m.` or none; `music.` too for the prefixed forms, but not bare names, since YouTube Music's own pages are bare paths), so a non-YouTube URL that merely contains `youtube.com/` is not a channel.

### Channel name on a video page

On a watch page, the channel name under the video title is colored green (`TITLE_COLOR.exists`) when that channel is bookmarked in Airchivist, and red when it is archived, the same signals the channel page's header gives. `checkCurrentVideoChannel()` runs from `run()`'s watch-page branch beside `checkCurrentVideo()`, unawaited, so the title check and the channel check succeed or fail independently and a bookmarked channel lights up whether or not the video itself is saved.

It reads the owner block's channel link (`VIDEO_CHANNEL_LINK_SELECTOR`), normalizes the link's URL with the same `YT_CHANNEL_RE`/`channelUrlFrom` the channel page uses, and asks the existing `fetchChannelStatus` background action. No backend or background-script change: the video page and the channel page use one lookup, so a channel can never light up on one and not the other.

**Bookmarked channels only, by decision (2026-12-10).** Until 2026-12-28 saving a video also stored its channel, and an older library may still hold such rows; they have a `channel/UC…` URL but no `source_url`, and are not bookmarked. They stay uncolored on both the video page and the channel page. This was not true when Phase 3c shipped: the status lookup matched `channel_url` for any row, so such a channel lit up when its link or page used the `channel/UC…` form. It was made strictly bookmarked-only the same day (`bookmarked_channel_match` in `crawler/models.py`; see `docs/architecture/webapp.md`).

**Matching by @handle (2026-12-10).** YouTube's owner link under a video title points at `/@handle` for any channel that has one, whatever address the channel was bookmarked under. Until handles were stored, the lookup compared exact URLs only, so 457 of the user's 890 bookmarked channels (everything bookmarked by `channel/UC…`, `c/`, `user/`, a bare legacy name, or a URL with a `/videos`-style suffix) could never light up on a video page, or on their channel page when reached by a YouTube link. The case that surfaced it was a channel bookmarked from its bare legacy address, whose video pages link to its `@handle`. The lookup now also matches the stored `channels.handle`, with both sides in `normalize_handle`'s form: percent-decoded, because a browser's `link.href` encodes a non-ASCII handle (`/@%C3%A7…`), and case-folded in Python, because YouTube's links keep the channel's own capitalization while yt-dlp may not, and SQLite's `NOCASE`/`LOWER()` only fold ASCII. Handles are stored in that form, and the lookup normalizes its input the same way. Handles are recorded when a channel is bookmarked, kept current by the video refresh, and filled in for older bookmarks by `airchivist-crawler backfill-handles` (see `docs/architecture/crawler.md`, which also explains why an old `@` bookmark address stops matching once the channel has a different handle).

**Stale-link guard.** YouTube reuses the owner block across in-page navigation, so its link can still point at the previous video's channel for a moment. Like `checkCurrentVideo`, the function clears the previous color first and bails if the video ID changes while it waits. Before coloring, it also re-reads the link and only colors it if it still points at the channel the answer was about. And because YouTube can point the owner block at the new channel even after the name has been colored for the old one (by changing the link's `href`, or by replacing the link element), a `MutationObserver` watches the whole `ytd-video-owner-renderer` (subtree, child list and `href`). When the linked channel differs from the one just checked, it starts a fresh check, which clears a stale green or lights up a newly linked bookmarked channel. An `href` that changes but still points at the same channel (`/@a` → `/@a/videos`) causes no new lookup and no flicker. Each check replaces the previous observer, so there is never more than one.

**Known limitation:** `VIDEO_CHANNEL_LINK_SELECTOR` is DOM-version-dependent, like `CHANNEL_TITLE_SELECTOR`, and is the first thing to check if the channel name stops lighting up after a YouTube layout change. Channel names on the related-video cards in the sidebar are not colored; that is an open TODO item.

---

## Testing

Jest + jsdom, run with `npm test` from the project root (`npm install` first —
Jest is a devDependency, not part of `pip install -e ".[dev]"`). The web app's
page scripts are tested the same way, in `tests/static/`.

All three scripts end with the same guard:

```js
if (typeof module === 'undefined') {
  // extension runtime: register listeners, run
} else {
  module.exports = { ... };
}
```

This is what makes them testable at all. Without it, `require`-ing `content.js`
would call `run()` at import time — before the test has set up the page — and leave
navigation listeners on the shared jsdom document; `background.js` would register a
message listener on a stub that is about to be replaced. The uncovered lines in the
coverage report are exactly these three extension-runtime branches, which `require`
cannot reach by design.

- `tests/extension/jest.setup.js` is registered via `setupFilesAfterEnv` and owns
  all test-lifecycle state: fake timers and the `setImmediate` polyfill. Nothing
  sets those up inline — see CLAUDE.md for why.
- Its `afterEach` **runs pending timers before clearing them**. `waitFor` in
  `content.js` disconnects its `MutationObserver` from inside a `setTimeout`, so a
  test that starts an async lookup without awaiting it (any test calling `run()` on
  a page with no related-videos sidebar) would otherwise strand a live observer on
  the shared document — which then fires into a later test's DOM and drives the
  previous module instance. That leak made `watchRelated`'s tests pass in isolation
  and fail in suite.
- `tests/extension/setup.js` holds the helpers tests import by hand:
  `makeBrowserStub`, `jsonResponse`, `mockFetchRouter`, `flushPromises`.
- `content.test.js` starts on youtube.com (the `@jest-environment-options` line at its top) and changes page with
  `history.replaceState`, as YouTube does. jsdom's `location` can't be replaced.
- `tests/jsdom-environment.js` lets us choose the jsdom version. The ready-made `jest-environment-jsdom` is tied
  to an old one with a known vulnerability.

Not covered: there is no linter for extension JS (ruff and mypy cover only Python).

## Development Workflow

```bash
# Install web-ext (Mozilla's official tool)
npm install -g web-ext

# Run in Firefox with auto-reload
cd extension
web-ext run --firefox=/Applications/Firefox.app/Contents/MacOS/firefox

# Build a signed .xpi for permanent installation
web-ext build
web-ext sign --api-key=... --api-secret=...   # requires AMO developer account
```

For local use without signing, Firefox Developer Edition or Nightly allow unsigned extensions via `about:config → xpinstall.signatures.required = false`.
