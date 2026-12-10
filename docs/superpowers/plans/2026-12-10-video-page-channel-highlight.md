# Video Page Channel Highlight Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** On a YouTube watch page, color the channel name under the title green when that channel is bookmarked in Airchivist.

**Architecture:** One new content-script function, `checkCurrentVideoChannel()`, run from `run()` beside `checkCurrentVideo()`. It reads the owner block's channel link, normalizes it with the existing `YT_CHANNEL_RE`/`channelUrlFrom`, and asks the existing `fetchChannelStatus` background action, the same lookup the channel page uses. No server or background-script change.

**Tech Stack:** Firefox MV2 content script (plain JS), Jest + jsdom.

**Spec:** `docs/superpowers/specs/2026-12-10-video-page-channel-highlight-design.md`

## Global Constraints

- Bookmarked channels only: color only on `{status: 'exists'}` from `fetchChannelStatus`. No red state.
- Color is `TITLE_COLOR.exists` (`#388e3c`), the same constant the title and channel page use.
- An unreachable Airchivist leaves the page untouched: no thrown error, no color change.
- US English in code, comments and docs.

## Review Focus

1. In-page navigation to a video from a different channel while the lookup is in flight: the new video's channel name must not turn green on the previous channel's answer.
2. Navigation from a bookmarked channel's video to an unbookmarked channel's video: the green from the previous video must be cleared.
3. An owner link in `/channel/UC…` form rather than `/@handle`: it must be sent through `channelUrlFrom` like any other form.
4. A watch page whose owner block never renders (premiere, layout change): the function gives up after the `waitFor` timeout without calling the background.
5. The title check and channel check run independently: a `fetchStatus` failure must not stop the channel check, and vice versa.

---

### Task 1: `checkCurrentVideoChannel()` and its wiring

**Files:**
- Modify: `extension/content/content.js` (new constant beside `CHANNEL_TITLE_SELECTOR`; new function after `checkCurrentChannel`; `run()`; `module.exports`)
- Test: `tests/extension/content.test.js` (new `describe('checkCurrentVideoChannel')`; one new `run` test; add the name to the exports test)
- Docs: `plan-extension.md` (new "Phase 3c" section after Phase 3b), `CHANGELOG.md` (2026-12-10 entry), `docs/feature-sheet.html` (line ~399 bullet and the stat line if the count changes), `TODO.md` (new open item for the sidebar follow-on)

**Interfaces:**
- Consumes: `YT_CHANNEL_RE`, `channelUrlFrom(match)`, `extractId(url)`, `waitFor(selector, root, timeout)`, `TITLE_COLOR`; background action `{action: 'fetchChannelStatus', url}` → `{status: 'exists' | 'not_found' | 'error'}`.
- Produces: `VIDEO_CHANNEL_LINK_SELECTOR` (string constant, exported) = `'#above-the-fold ytd-video-owner-renderer ytd-channel-name a'`; `async function checkCurrentVideoChannel(): Promise<void>` (exported).

- [ ] **Step 1: Write the failing tests** in `describe('checkCurrentVideoChannel')`, with a helper that renders
  `<div id="above-the-fold"><ytd-video-owner-renderer><ytd-channel-name><a href="${href}">Some Channel</a></ytd-channel-name></ytd-video-owner-renderer></div>` and `setLocation('https://www.youtube.com/watch?v=aaaaaaaaaa1')`:
  - `tints the channel name green when the channel is bookmarked`: `{status: 'exists'}` → link `style.color === 'rgb(56, 142, 60)'`.
  - `sends the canonical channel URL from the owner link`: href `/@someone/videos` → `sendMessage` called with `{action: 'fetchChannelStatus', url: 'https://www.youtube.com/@someone'}`.
  - `handles an owner link in channel/UC form`: href `/channel/UCabcdefghijklmnopqrstuv` → called with `url: 'https://www.youtube.com/channel/UCabcdefghijklmnopqrstuv'`.
  - `leaves the name alone when the channel is not bookmarked`: `{status: 'not_found'}` → `''`.
  - `clears a stale color from the previous video before checking`: preset `rgb(56, 142, 60)`, `{status: 'not_found'}` → `''`.
  - `does not tint if navigation moved to another video mid-flight`: `sendMessage` changes location to `?v=zzzzzzzzzz9` then resolves `exists` → `''`.
  - `does not tint if the owner link now points at a different channel`: `sendMessage` rewrites the link's href to `/@other` then resolves `exists` → `''`.
  - `an unreachable Airchivist leaves the page untouched`: rejected promise → resolves `undefined`, `''`.
  - `does nothing when the page is not a watch page`: location `/feed/subscriptions` → `sendMessage` not called.
  - `gives up quietly when no owner link ever appears`: empty body, `jest.advanceTimersByTime(5000)` (same pattern as the `checkCurrentChannel` test) → resolves `undefined`, `sendMessage` not called.
  - In `describe('run')`: `on a watch page, also checks the channel`: render title + owner link → `sendMessage` called with `objectContaining({action: 'fetchChannelStatus'})` and with `objectContaining({action: 'fetchStatus'})`.
  - Add `'checkCurrentVideoChannel'` to the `module exports` test's name list.

- [ ] **Step 2: Run to verify they fail**

Run: `npx jest tests/extension/content.test.js`
Expected: the new tests FAIL (`content.checkCurrentVideoChannel is not a function`); existing tests pass.

- [ ] **Step 3: Implement** `VIDEO_CHANNEL_LINK_SELECTOR` and `checkCurrentVideoChannel()` in `extension/content/content.js`, structured like `checkCurrentChannel()`: clear the previous link's color; bail if `extractId(location.href)` is null; `waitFor(VIDEO_CHANNEL_LINK_SELECTOR)`; bail on null or a changed video ID; derive `channelUrl` from the link's `href` via `YT_CHANNEL_RE` + `channelUrlFrom` (bail if no match); `sendMessage({action: 'fetchChannelStatus', url: channelUrl})`; color only when status is `exists`, the video ID is unchanged, and the re-queried link still resolves to the same `channelUrl`; swallow errors. Call it from `run()`'s watch-page branch after `checkCurrentVideo()`, unawaited, so the two checks are independent. Export both names.

- [ ] **Step 4: Run to verify they pass**

Run: `npm test`
Expected: all suites pass; no warnings or "did not exit" notice.

- [ ] **Step 5: Docs**
  - `plan-extension.md`: "Phase 3c — Video page channel name ✅ IMPLEMENTED (2026-12-10)": what it colors, bookmarked-only (decided 2026-12-10, with the reason: same lookup as the channel page so they cannot disagree; ~1,041 auto-added channels excluded), the stale-link guard, and the selector as the first thing to check after a YouTube layout change.
  - `CHANGELOG.md`: 2026-12-10 entry with at least one pro and one con (con: channels you saved videos from but never bookmarked stay uncolored).
  - `docs/feature-sheet.html`: extend the color-coding bullet to say the channel name under a video's title is colored too when you've bookmarked the channel. Recount the stat line.
  - `TODO.md`: open item "Highlight bookmarked channels' names on sidebar related-video cards", noting the two open questions from 2026-12-10: whether current sidebar cards carry a channel link or only the name as text (name-only matching risks false positives on shared names), and that it needs a batch channel-status endpoint like `/api/status/batch`.

- [ ] **Step 6: Commit** (only when the user asks)

```bash
git add extension/content/content.js tests/extension/content.test.js plan-extension.md CHANGELOG.md docs/feature-sheet.html TODO.md docs/superpowers/specs/2026-12-10-video-page-channel-highlight-design.md docs/superpowers/plans/2026-12-10-video-page-channel-highlight.md
git commit -m "feat: highlight a bookmarked channel's name on the video page"
```

### Task 2: Confirm the selector against live YouTube

**Files:**
- Possibly modify: `extension/content/content.js` (`VIDEO_CHANNEL_LINK_SELECTOR`) and the test helper's markup, if the live DOM differs.

- [ ] **Step 1:** In the user's Chrome, open a new tab on any YouTube watch page and run `document.querySelector('#above-the-fold ytd-video-owner-renderer ytd-channel-name a')` via the page's JS. Expected: the channel-name link under the title, with `href` `/@handle` or `/channel/UC…`.
- [ ] **Step 2:** Check that setting that element's `style.color` visibly recolors the name (YouTube may color an inner element instead). If either check fails, adjust the selector and the test fixture to match, then rerun `npm test`.
- [ ] **Step 3:** Ask the user to reload the extension in Firefox and confirm the name turns green on a video from a bookmarked channel.
