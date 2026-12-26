# Airchivist — Browser Extension Plan

## Goal

A Firefox extension that, with one toolbar button click on a YouTube video page:

1. Creates a Firefox bookmark for the current video (title + URL)
2. Posts the URL to Airchivist's `/api/add` endpoint

The extension replaces the need for both the manual Ctrl+D bookmark and the existing bookmarklet. It surfaces as a toolbar icon that is active only on YouTube video pages.

---

## Approach

**Toolbar button with auto-run popup.** Clicking the button opens a small popup that immediately initiates both saves (no second "Save" click). The popup shows status while the requests are in-flight, then a success or error message. It auto-closes on success.

### Why not intercept normal bookmarks?

`browser.bookmarks.onCreated` fires whenever any bookmark is created, including ones from Ctrl+D, the star button, and other extensions. Listening on this event would silently add every YouTube bookmark to Airchivist, which is likely desirable but also surprising. It could be added as an option later ("Also watch for bookmarks made with Ctrl+D") but should not be the default.

### Why not a notification instead of a popup?

Firefox notifications (`browser.notifications`) require the `notifications` permission and produce a system notification, which is heavier and harder to dismiss. A popup is lighter, stays on screen only while open, and can show incremental status without any extra OS chrome.

---

## File Structure

```
airchivist-extension/
├── manifest.json
├── background.js           # optional: bookmark-watcher feature (future)
├── popup/
│   ├── popup.html
│   ├── popup.js            # core logic: create bookmark + call api/add
│   └── popup.css
└── options/
    ├── options.html        # settings page: Airchivist URL, bookmark folder
    └── options.js
```

No build step. All plain JavaScript. The extension can be loaded via `about:debugging` → "Load Temporary Add-on" during development, and signed/packaged via `web-ext` for distribution.

---

## Manifest (V2)

Firefox supports both MV2 and MV3; MV2 is used here because Firefox's MV3 support is still catching up (no `declarativeNetRequest` equivalents for some APIs). This is a local-only extension so Chrome compatibility is not a goal.

```json
{
  "manifest_version": 2,
  "name": "Airchivist",
  "version": "1.0",
  "description": "Bookmark YouTube videos to Firefox and Airchivist in one click",
  "permissions": [
    "bookmarks",
    "activeTab",
    "storage"
  ],
  "browser_action": {
    "default_icon": {
      "48": "icons/icon-48.png"
    },
    "default_popup": "popup/popup.html",
    "default_title": "Save to Airchivist"
  },
  "options_ui": {
    "page": "options/options.html",
    "browser_style": true
  }
}
```

**Permissions rationale:**

| Permission | Why |
|---|---|
| `bookmarks` | Create Firefox bookmarks via `browser.bookmarks.create` |
| `activeTab` | Read the current tab's URL and title without a broad host permission |
| `storage` | Persist user settings (Airchivist URL, target bookmark folder) |

`activeTab` grants temporary access to the current page URL. No permission is needed to call Airchivist: the calls are ordinary cross-origin requests, answered with CORS headers. (`http://localhost:*/*` was listed until 2026-12-24, but Firefox allows no port in such an address and ignored it.) The server accepts the extension by its `moz-extension://` origin and refuses other websites; a route the extension starts using must be marked `@open_to(Caller.EXTENSION)` in `webapp/routes.py`.

---

## Core Flow

```
User on youtube.com/watch?v=... → clicks toolbar button
  → popup opens
  → popup.js reads tab URL + title via browser.tabs.query
  → validate: is this a YouTube video URL? (check yt ID regex)
       if not: show "Not a YouTube video" and stop
  → read settings from browser.storage.local
       (airchivistUrl, bookmarkFolderId)
  → in parallel:
       browser.bookmarks.create({ title, url, parentId })
       fetch(airchivistUrl + '/api/add', { method: 'POST', body: {url} })
  → on both resolved:
       show "✓ Saved: <title>" for 1.5 s, then close popup
  → on any error:
       show error message, leave popup open so user can read it
```

Both saves run in parallel (`Promise.all`) so the popup is responsive even if one is slow. If Airchivist's `/api/add` returns `"status": "exists"`, that is treated as success (video was already saved; `record_visit` is called server-side to log the re-visit).

---

## Options Page

Two settings, persisted via `browser.storage.local`:

| Setting | Default | Notes |
|---|---|---|
| Airchivist URL | `http://localhost:8080` | Displayed as a text input; no trailing slash |
| Bookmark folder | "Airchivist" (auto-created) | Shown as a folder picker or text input; if blank, saves to Bookmarks Toolbar |

On first run (no `bookmarkFolderId` in storage), the extension creates a "Airchivist" folder in Other Bookmarks and saves its ID. Subsequent bookmarks go into that folder, keeping Airchivist saves distinct from regular browser bookmarks.

---

## YouTube Page Detection

The toolbar icon should only be fully active on YouTube video pages. Two options:

**Option A — Validate in popup.** Always show the popup; display an error if the URL is not a YouTube video. Simpler to implement but the icon looks the same on all pages.

**Option B — `content_scripts` + `pageAction`.** A content script detects YouTube video pages and shows/hides a `pageAction` button (shows only on matching pages). Cleaner UX but more complexity; `pageAction` is deprecated in MV3.

**Recommendation: Option A for Phase 1.** The icon is always visible, but the popup shows "Not a YouTube video" clearly. If the always-visible icon is annoying, add Option B in Phase 2.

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
| Not a YouTube video URL | Popup shows "Not a YouTube video" |
| Airchivist not running (fetch fails) | Popup shows "Airchivist unreachable — is it running at `<url>`?". Firefox bookmark is still created. |
| Airchivist returns `status: error` | Popup shows the error message from the response |
| Bookmark creation fails (duplicate?) | `browser.bookmarks.create` does not deduplicate; a second bookmark is created. This is Firefox's default behavior. |
| Settings not yet configured | Uses defaults (`localhost:8080`, auto-created folder) |

---

## Implementation Phases

### Phase 1 — Core (working extension) ✅ IMPLEMENTED (2026-05-29)

Files in `extension/`:
- `manifest.json` — MV2, permissions: `bookmarks`, `activeTab`, `storage`
- `icons/icon.svg` — red rounded square with white V stroke
- `popup/popup.html` — minimal shell, status div, loads popup.js
- `popup/popup.css` — dark theme matching Airchivist; `.success` (green), `.partial` (orange), `.error` (red)
- `popup/popup.js`:
  - `getOrCreateFolder()` — finds or creates "Airchivist" bookmark folder; caches ID in `browser.storage.local`; validates cached ID still exists on each open
  - `run()` — validates YouTube URL (`/(?:v=|youtu\.be\/)([A-Za-z0-9_-]{11})/`); loads folder + settings in parallel; runs `browser.bookmarks.create` and `fetch /api/add` in parallel via `Promise.allSettled`; shows per-action status on partial failure; auto-closes after 1.5 s on full success
  - Airchivist `status: "exists"` treated as success (visit is still recorded server-side)

### Phase 2 — Options

- `options/options.html` + `options.js`
  - Airchivist URL field
  - Bookmark folder picker (lists existing bookmark folders)
  - "Test connection" button that POSTs a dummy request and shows the response

### Phase 3 — In-page status indicators ✅ IMPLEMENTED (2026-06-11)

Content script (`extension/content/content.js`) injected on `youtube.com/watch*`:

**Current video badge** — after the video title (`#above-the-fold #title`), a colored pill shows:
- `✓ In Airchivist` (green) if the video is saved
- `⊘ Hidden in Airchivist` (red) if it's hidden
- Nothing if not found (no noise for unsaved videos)

**Related video badges** — for each `ytd-compact-video-renderer` in the side panel, a smaller version of the same badge is prepended into the `#meta` text area (below the video title in the card). A `MutationObserver` on `#secondary` catches cards loading after the initial page render.

**Navigation** — YouTube is a SPA; the script re-runs on every `yt-navigate-finish` event (YouTube's own navigation hook). Fallback `DOMContentLoaded` listener handles initial page load.

**Batch endpoint** — `POST /api/status/batch` (server-side) accepts `{"ids": [...]}` (max 50), returns `{"videoId": "exists"|"hidden"|"not_found"}` in a single SQL query. Used by the related-video scan.

**Manifest changes:**
- Version bumped to `1.1`
- Added `content_scripts` block

**Known limitation:** YouTube's DOM element names change occasionally; if selectors break after a YouTube update, `ytd-compact-video-renderer a#thumbnail` and `#above-the-fold #title` are the ones to re-check.

### Phase 3b — Channel page green title ✅ IMPLEMENTED (2026-08-07)

The content script injects on every YouTube page: `content_scripts.matches` in `manifest.json` is `https://www.youtube.com/*`, and `run()` decides what the page is. It used to list `/watch*`, `/@*`, `/channel/*`, `/c/*` and `/user/*`, but a bare legacy channel address (`youtube.com/OldStyleName`, see below) can be any top-level path, so no narrower pattern can cover it. Widened 2026-12-10.

**Current channel title** — on a channel page, the header title (`CHANNEL_TITLE_SELECTOR`, a comma-separated list of known YouTube channel-header selectors) is colored green (`TITLE_COLOR.exists`) if the channel is bookmarked in Airchivist (see "Bookmarked channels only" under Phase 3c). Unlike video titles, there is no red/hidden case — channels have no "hidden" state, so the title is either green or left at its default color.

`content.js` gained `YT_CHANNEL_RE` (an exact copy of `crawler/models.py`'s `YT_CHANNEL_RE`, as is the one in `popup.js`; `tests/crawler/test_models.py` fails if either copy drifts) and `channelUrlFrom()` to derive the canonical channel URL, plus `checkCurrentChannel()` which mirrors `checkCurrentVideo()`'s structure: it re-checks the URL after each `await` so a fast SPA navigation away from the channel (or to a different channel) can't leave a stale green title behind.

`run()` now branches on the URL: video-ID URLs still take the existing `checkCurrentVideo`/`watchRelated` path unchanged; otherwise, if the URL matches `YT_CHANNEL_RE`, `checkCurrentChannel()` runs instead. The existing `yt-navigate-finish`/`DOMContentLoaded` wiring re-triggers `run()` automatically, so it re-branches correctly when navigating between video and channel pages.

**New background action** — `fetchChannelStatus` (in `background.js`, sibling to `fetchStatus`/`fetchStatusBatch`) calls the existing `GET /api/channel/status?url=<canonicalChannelUrl>` and returns `{status: "exists", channel_name}` | `{status: "not_found"}` | `{status: "error"}`. No backend changes were needed.

**Known limitation:** `CHANNEL_TITLE_SELECTOR` is a best-effort list of selectors covering known YouTube channel-header DOM shapes as of this writing; like the video-title selectors above, it is DOM-version-dependent and is the first thing to check/extend if the green title stops appearing after a YouTube layout change. The status lookup finds a bookmarked channel by its `channel/UC…` URL, by the URL it was bookmarked under, or by its `@handle` ignoring case (see "Matching by @handle" under Phase 3c), so every address YouTube itself links to is covered.

**Channel address forms.** `YT_CHANNEL_RE` accepts `channel/UC…`, `c/<name>`, `user/<name>`, `@<handle>`, and, since 2026-12-10, a bare legacy name (`youtube.com/OldStyleName`). YouTube still serves these old-style custom URLs and redirects some `@handles` to them. A bare name is any top-level path made of letters, digits, `_` and `-` that is not one of YouTube's own pages (`watch`, `feed`, `results`, `playlist`, `shorts`, `premium`, …; the list lives in `crawler/models.py` as `_YT_RESERVED_PATHS`). The list also covers families such as `account_*`, `channel_switcher`, `watch_videos` and `create_channel`. A YouTube page still missing from it is mistaken for a channel: the content script gets "not found" and colors nothing, and the popup offers "Add channel". Choosing it fails with yt-dlp's "Unsupported URL" and creates nothing: since 2026-12-23 `doAddChannel` creates the Firefox bookmark only after the server answers "added" (before, it ran both in parallel and left a stray bookmark in the Airchivist folder). The pattern is also anchored to a YouTube host (`www.`, `m.` or none; `music.` too for the prefixed forms, but not bare names, since YouTube Music's own pages are bare paths), so a non-YouTube URL that merely contains `youtube.com/` is not a channel.

### Phase 3c — Video page channel name ✅ IMPLEMENTED (2026-12-10)

On a watch page, the channel name under the video title is colored green (`TITLE_COLOR.exists`) when that channel is bookmarked in Airchivist, the same signal the channel page's header gives. `checkCurrentVideoChannel()` runs from `run()`'s watch-page branch beside `checkCurrentVideo()`, unawaited, so the title check and the channel check succeed or fail independently and a bookmarked channel lights up whether or not the video itself is saved.

It reads the owner block's channel link (`VIDEO_CHANNEL_LINK_SELECTOR`), normalizes the link's URL with the same `YT_CHANNEL_RE`/`channelUrlFrom` the channel page uses, and asks the existing `fetchChannelStatus` background action. No backend or background-script change: the video page and the channel page use one lookup, so a channel can never light up on one and not the other.

**Bookmarked channels only, by decision (2026-12-10).** About 1,041 channels exist in the database only because a video of theirs was saved; they have a `channel/UC…` URL but no `source_url`, and are not bookmarked. They stay uncolored on both the video page and the channel page. This was not true when Phase 3c shipped: the status lookup matched `channel_url` for any row, so such a channel lit up when its link or page used the `channel/UC…` form. It was made strictly bookmarked-only the same day (`bookmarked_channel_match` in `crawler/models.py`; see `plan-webapp.md`).

**Matching by @handle (2026-12-10).** YouTube's owner link under a video title points at `/@handle` for any channel that has one, whatever address the channel was bookmarked under. Until handles were stored, the lookup compared exact URLs only, so 457 of the user's 890 bookmarked channels (everything bookmarked by `channel/UC…`, `c/`, `user/`, a bare legacy name, or a URL with a `/videos`-style suffix) could never light up on a video page, or on their channel page when reached by a YouTube link. The case that surfaced it was a channel bookmarked from its bare legacy address, whose video pages link to its `@handle`. The lookup now also matches the stored `channels.handle`, with both sides in `normalize_handle`'s form: percent-decoded, because a browser's `link.href` encodes a non-ASCII handle (`/@%C3%A7…`), and case-folded in Python, because YouTube's links keep the channel's own capitalization while yt-dlp may not, and SQLite's `NOCASE`/`LOWER()` only fold ASCII. Handles are stored in that form, and the lookup normalizes its input the same way. Handles are recorded when a channel is bookmarked, kept current by the video refresh, and filled in for older bookmarks by `airchivist-crawler backfill-handles` (see `plan-crawler.md`, which also explains why an old `@` bookmark address stops matching once the channel has a different handle).

**Stale-link guard.** YouTube reuses the owner block across in-page navigation, so its link can still point at the previous video's channel for a moment. Like `checkCurrentVideo`, the function clears the previous color first and bails if the video ID changes while it waits. Before coloring, it also re-reads the link and only colors it if it still points at the channel the answer was about. And because YouTube can point the owner block at the new channel even after the name has been colored for the old one (by changing the link's `href`, or by replacing the link element), a `MutationObserver` watches the whole `ytd-video-owner-renderer` (subtree, child list and `href`). When the linked channel differs from the one just checked, it starts a fresh check, which clears a stale green or lights up a newly linked bookmarked channel. An `href` that changes but still points at the same channel (`/@a` → `/@a/videos`) causes no new lookup and no flicker. Each check replaces the previous observer, so there is never more than one.

**Known limitation:** `VIDEO_CHANNEL_LINK_SELECTOR` is DOM-version-dependent, like `CHANNEL_TITLE_SELECTOR`, and is the first thing to check if the channel name stops lighting up after a YouTube layout change. Channel names on the related-video cards in the sidebar are not colored; that is an open TODO item.

### Phase 4 — Bookmark watcher (optional)

- `background.js` listens to `browser.bookmarks.onCreated`
- When a new bookmark's URL matches a YouTube video, post it to Airchivist automatically
- Guarded by a toggle in the options page (off by default to avoid surprises)

---

## Testing

Jest + jsdom, run with `npm test` from the project root (`npm install` first —
Jest is a devDependency, not part of `pip install -e ".[dev]"`). 123 tests across
three suites, ~97% line coverage of `extension/`.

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
- jsdom's `location` is not writable, so `content.test.js` replaces
  `window.location` with a `new URL(...)` per test rather than trying to assign to
  it.

Not covered: there is no linter for extension JS (ruff and mypy cover only Python).

## Development Workflow

```bash
# Install web-ext (Mozilla's official tool)
npm install -g web-ext

# Run in Firefox with auto-reload
cd airchivist-extension
web-ext run --firefox=/Applications/Firefox.app/Contents/MacOS/firefox

# Build a signed .xpi for permanent installation
web-ext build
web-ext sign --api-key=... --api-secret=...   # requires AMO developer account
```

For local use without signing, Firefox Developer Edition or Nightly allow unsigned extensions via `about:config → xpinstall.signatures.required = false`.

---

## Open Questions

1. **Should the Firefox bookmark be created even when Airchivist fails?** Current plan: yes — the bookmark is the "ground truth" fallback. Airchivist is bonus metadata.
2. **Bookmark folder hierarchy**: Should saves go into a date-organized subfolder (e.g. `Airchivist/2026-05`)? Probably overkill; a flat "Airchivist" folder is fine at personal-library scale.
3. **What if the user is watching a YouTube short or channel page?** The URL regex will reject non-video URLs cleanly. Shorts URLs (`/shorts/<id>`) should probably be supported — the same regex can be extended.
4. **Icon design**: A simple red "V" or the YouTube play-button shape with a red accent would signal the extension's purpose clearly.
