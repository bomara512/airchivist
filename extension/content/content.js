const YT_ID_RE = /[?&]v=([A-Za-z0-9_-]{11})/;

// Channel-URL detection: an exact copy of crawler/models.py YT_CHANNEL_RE, which
// documents it. tests/crawler/test_models.py fails if the two drift apart.
const YT_CHANNEL_RE = /^https?:\/\/(?:(?:www|m|music)\.)?youtube\.com\/(channel\/UC[A-Za-z0-9_-]+|(?:c|user)\/[^\/?#]+|@[^\/?#]+|(?<!music\.youtube\.com\/)(?!(?:watch|results|feed|feeds|playlist|shorts|embed|live|channel|channels|c|user|premium|music|gaming|kids|ytkids|account|about|signin|login|logout|signup|redirect|attribution_link|hashtag|post|source|upload|new|trending|reporthistory|paid_memberships|playables|podcasts|courses|store|storefront|ads|creators|howyoutubeworks|t|yt|s|v|e|api|youtubei|iframe_api|oembed|get_video_info|subscription_manager|view_play_list|das_captcha|verify_age|supported_browsers|error|browse|index|tv|select_site|originals|movies|jobs|copyright|privacy|terms|live_chat|live_chat_replay|edit|my_videos|dashboard|analytics|comment|share|clip|history|library|you|show|shows|pair|activate|redeem|sports|news|learning|fashion|spotlight|account_[A-Za-z_]*|channel_switcher|watch_videos|create_channel)(?:[\/?#]|$))[A-Za-z0-9_-]+(?=[\/?#]|$))/;

const CHANNEL_TITLE_SELECTOR =
  'yt-page-header-renderer h1, .page-header-view-model-wiz__page-header-title, ' +
  '#channel-header #text, ytd-channel-name #text';

// The channel-name link under a watch page's title. DOM-version-dependent like
// CHANNEL_TITLE_SELECTOR: the first thing to check if it stops lighting up.
const VIDEO_CHANNEL_LINK_SELECTOR = '#above-the-fold ytd-video-owner-renderer ytd-channel-name a';

function channelUrlFrom(match) {
  // match[1] is the canonical path segment (@handle, channel/UC…, c/name, user/name,
  // or a bare legacy name).
  return `https://www.youtube.com/${match[1]}`;
}

function _channelTitle() {
  return document.querySelector(CHANNEL_TITLE_SELECTOR);
}

const TITLE_COLOR = { exists: '#388e3c', hidden: '#e53935' };

// ── Helpers ───────────────────────────────────────────────────────────────

function extractId(url) {
  const m = YT_ID_RE.exec(url);
  return m ? m[1] : null;
}

// Resolves when selector matches something in root, or null on timeout.
function waitFor(selector, root = document, timeout = 5000) {
  return new Promise(resolve => {
    const el = root.querySelector(selector);
    if (el) { resolve(el); return; }
    const obs = new MutationObserver(() => {
      const el = root.querySelector(selector);
      if (el) { obs.disconnect(); resolve(el); }
    });
    obs.observe(root, { childList: true, subtree: true });
    setTimeout(() => { obs.disconnect(); resolve(null); }, timeout);
  });
}

// ── Current video title ───────────────────────────────────────────────────

function _titleH1() {
  return document.querySelector('#above-the-fold > div:nth-child(1) h1');
}

async function checkCurrentVideo() {
  const prevH1 = _titleH1();
  if (prevH1) prevH1.style.color = '';

  const id = extractId(location.href);
  if (!id) return;

  await waitFor('#above-the-fold > div:nth-child(1) h1');
  if (extractId(location.href) !== id) return;

  try {
    const data = await browser.runtime.sendMessage({ action: 'fetchStatus', url: location.href });
    const color = TITLE_COLOR[data.status];
    if (!color) return;
    const h1 = _titleH1();
    if (h1 && extractId(location.href) === id) h1.style.color = color;
  } catch { /* Airchivist unreachable */ }
}

// ── Current channel title ─────────────────────────────────────────────────

async function checkCurrentChannel() {
  const prev = _channelTitle();
  if (prev) prev.style.color = '';

  const m = YT_CHANNEL_RE.exec(location.href);
  if (!m) return;
  const channelUrl = channelUrlFrom(m);

  const titleEl = await waitFor(CHANNEL_TITLE_SELECTOR);
  if (!titleEl) return;
  // Bail if SPA navigation moved to a different channel while we waited.
  const m2 = YT_CHANNEL_RE.exec(location.href);
  if (!m2 || channelUrlFrom(m2) !== channelUrl) return;

  try {
    const data = await browser.runtime.sendMessage({
      action: 'fetchChannelStatus', url: channelUrl,
    });
    const color = TITLE_COLOR[data.status];
    if (!color) return;
    const el = _channelTitle();
    const m3 = YT_CHANNEL_RE.exec(location.href);
    if (el && m3 && channelUrlFrom(m3) === channelUrl) {
      el.style.color = color;
    }
  } catch { /* Airchivist unreachable */ }
}

// ── Channel name under the current video's title ──────────────────────────

function _videoChannelLink() {
  return document.querySelector(VIDEO_CHANNEL_LINK_SELECTOR);
}

// The canonical channel URL the link points at, or null.
function _linkedChannelUrl(link) {
  const m = link && YT_CHANNEL_RE.exec(link.href);
  return m ? channelUrlFrom(m) : null;
}

let _ownerLinkObserver = null;

async function checkCurrentVideoChannel() {
  _ownerLinkObserver?.disconnect();
  _ownerLinkObserver = null;
  const prev = _videoChannelLink();
  if (prev) prev.style.color = '';

  const id = extractId(location.href);
  if (!id) return;

  const link = await waitFor(VIDEO_CHANNEL_LINK_SELECTOR);
  if (!link || extractId(location.href) !== id) return;
  const channelUrl = _linkedChannelUrl(link);
  // YouTube can point the owner block at the new video's channel after this check
  // has started, or even after it has colored the name for the old one, by changing
  // the link's href or by replacing the link element. Watch the whole owner block
  // and check again whenever the linked channel differs from the one checked here,
  // so neither answer outlives its channel.
  const owner = link.closest('ytd-video-owner-renderer') || link;
  _ownerLinkObserver = new MutationObserver(() => {
    if (_linkedChannelUrl(_videoChannelLink()) !== channelUrl) checkCurrentVideoChannel();
  });
  _ownerLinkObserver.observe(owner, {
    subtree: true, childList: true, attributes: true, attributeFilter: ['href'],
  });
  if (!channelUrl) return;

  try {
    const data = await browser.runtime.sendMessage({
      action: 'fetchChannelStatus', url: channelUrl,
    });
    const color = TITLE_COLOR[data.status];
    if (!color) return;
    // Only color the link if it still points at the channel this answer is about;
    // if it changed meanwhile, the observer above has started a fresh check.
    const el = _videoChannelLink();
    if (extractId(location.href) === id && _linkedChannelUrl(el) === channelUrl) {
      el.style.color = color;
    }
  } catch { /* Airchivist unreachable */ }
}

// ── Related video titles ──────────────────────────────────────────────────

let _relObserver = null;

async function scanRelated() {
  const cards = document.querySelectorAll(
    'yt-lockup-view-model, ytd-compact-video-renderer'
  );
  const toCheck = new Map(); // videoId → card element

  for (const card of cards) {
    if (card.dataset.vtChecked) continue;
    const link = card.querySelector('a[href*="watch?v="]');
    if (!link) continue;
    const id = extractId(link.href);
    if (!id) continue;
    toCheck.set(id, card);
  }
  if (toCheck.size === 0) return;

  try {
    const data = await browser.runtime.sendMessage({
      action: 'fetchStatusBatch',
      ids: [...toCheck.keys()],
    });
    for (const [id, card] of toCheck) {
      card.dataset.vtChecked = '1';
      const color = TITLE_COLOR[data[id]];
      if (!color) continue;
      const h3 = card.querySelector('yt-lockup-metadata-view-model h3, #meta h3');
      if (!h3) continue;
      (h3.querySelector('a') || h3).style.color = color;
    }
  } catch { /* Airchivist unreachable */ }
}

function watchRelated() {
  _relObserver?.disconnect();
  let debounce;
  waitFor('#secondary, #related').then(container => {
    if (!container) return;
    _relObserver = new MutationObserver(() => {
      clearTimeout(debounce);
      debounce = setTimeout(() => scanRelated(), 400);
    });
    _relObserver.observe(container, { childList: true, subtree: true });
    scanRelated();
  });
}

// ── Navigation & init ─────────────────────────────────────────────────────

function run() {
  if (extractId(location.href)) {
    checkCurrentVideo();
    checkCurrentVideoChannel();
    watchRelated();
    return;
  }
  if (YT_CHANNEL_RE.test(location.href)) {
    checkCurrentChannel();
  }
}

// Same guard as popup.js and background.js: bind navigation handlers and run when
// loaded as a content script, export the pieces when required by a test. Without
// this, requiring the module would call run() at import time — before the test has
// set up the page — and leave listeners on a shared document.
if (typeof module === 'undefined') {
  document.addEventListener('yt-navigate-finish', run);

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', run);
  } else {
    run();
  }
} else {
  module.exports = {
    extractId, channelUrlFrom, waitFor,
    checkCurrentVideo, checkCurrentChannel, checkCurrentVideoChannel,
    scanRelated, watchRelated, run,
    YT_ID_RE, YT_CHANNEL_RE, TITLE_COLOR, CHANNEL_TITLE_SELECTOR,
    VIDEO_CHANNEL_LINK_SELECTOR,
  };
}
