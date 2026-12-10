# Video page: highlight the channel name when the channel is bookmarked

## Intent

On a YouTube video page, the channel name under the title should turn green when
that channel is bookmarked in Airchivist, matching how the video title turns green
for a saved video and how a channel page's header turns green for a bookmarked
channel. Today the video page only checks the title.

## Goals

- The channel name under the title on a watch page turns `TITLE_COLOR.exists`
  green when the channel is bookmarked.
- The video page and the channel page agree: a channel lights up on one exactly
  when it lights up on the other.
- Works independently of the title: a bookmarked channel lights up whether or not
  the video itself is saved.

## Non-goals

- Channels you have saved videos from but never bookmarked (the ~1,041 rows created
  automatically at ingest, stored only under `channel/UC…`). Decided 2026-12-10:
  bookmarked only. Lighting those up would need a new server-side lookup by channel
  ID and a matching change to the channel page.
- Channel names on related-video cards in the sidebar.
- Any red/hidden state: channels have no hidden state, same as the channel page.

## Anti-goals

- A stale green channel name left over from the previous video after YouTube's
  in-page navigation to a video from a different channel.
- Any visible error on YouTube when Airchivist is unreachable.

## Approaches

1. **Reuse the channel page's check (picked).** Read the channel link under the
   title, normalize it with the existing `YT_CHANNEL_RE` / `channelUrlFrom`, and ask
   the existing `fetchChannelStatus` background action (`GET /api/channel/status`).
   Extension-only; no server change. Same lookup as the channel page, so the two
   cannot disagree.
2. **Any channel in the library.** Rejected by the user: twice the coverage but needs
   a new channel-ID lookup on the server and a matching channel-page change.

## Design

- New `checkCurrentVideoChannel()` in `extension/content/content.js`, called from
  `run()` alongside `checkCurrentVideo()` on watch pages. It mirrors
  `checkCurrentChannel()`: clear any previous color first, wait for the owner link,
  call `fetchChannelStatus`, and color it only if the status is `exists`.
- The element is the channel-name link in the video owner block under the title
  (`ytd-video-owner-renderer` → `ytd-channel-name` link). The exact selector is to be
  confirmed against the live YouTube DOM and kept in one named constant, like
  `CHANNEL_TITLE_SELECTOR`.
- Stale-state guard: after each `await`, bail if the page's video ID has changed.
  Also re-read the owner link before coloring and only color it if it still points
  at the channel that was looked up. YouTube reuses the owner block across in-page
  navigation, so its link can briefly still point at the previous video's channel.
- Owner links in `/@handle` or `/channel/UC…` form both resolve through the existing
  lookup (bookmarked channels store the URL they were bookmarked under as
  `source_url`, and every channel stores its `channel/UC…` URL as `channel_url`).

## Left to the builder

- The exact selector, verified against the live page.
- Jest tests in `tests/extension/content.test.js`: lights up when `exists`, stays
  default when `not_found` or unreachable, clears on navigation, and does not color
  a stale link after a channel change.
- Docs: `plan-extension.md`, `CHANGELOG.md`, `docs/feature-sheet.html`.

## Known limitation

The same one the channel page has: a channel bookmarked under one URL form (say,
an old `/c/name` URL) will not light up if the video page links to it by a form that
was never stored. That is a missing signal, not a false positive.
