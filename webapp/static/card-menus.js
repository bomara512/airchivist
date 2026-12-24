/* The right-click menus on video cards: archive, add a Tag, and why a Tag is there. */
'use strict';

// Browsers get these from tag-shared.js, loaded before this file.
if (typeof module !== 'undefined') Object.assign(globalThis, require('./tag-shared.js'));

function startCardMenus(tagNames) {
  const listening = new AbortController();
  const on = (target, type, fn) => target.addEventListener(type, fn, { signal: listening.signal });
  const $ = id => document.getElementById(id);
  const [pillMenu, cardMenu, popover, notice] =
    ['tag-pill-menu', 'video-card-menu', 'video-card-add-tag-popover', 'card-notice'].map($);
  let video = null, card = null, tag = null, noticeTimer;
  let opened = 0;  // answers to an earlier menu are dropped

  function close() {
    opened++;
    for (const el of [pillMenu, cardMenu, popover]) el.style.display = 'none';
  }

  function showAt(el, x, y) {
    el.style.display = 'block';
    el.style.left = `${Math.max(8, Math.min(x, window.innerWidth - el.offsetWidth - 8))}px`;
    el.style.top = `${Math.max(8, Math.min(y, window.innerHeight - el.offsetHeight - 8))}px`;
  }

  function say(message) {
    notice.innerHTML = html`<div>${message}</div>`;
    clearTimeout(noticeTimer);
    noticeTimer = setTimeout(() => { notice.innerHTML = ''; }, 6000);
  }

  /** The same video can be on the page more than once. */
  function showPills(videoId, pills) {
    for (const info of document.querySelectorAll(`.video-card[data-video-id="${CSS.escape(videoId)}"] .video-info`)) {
      const existing = info.querySelector('.video-tags'), actions = info.querySelector('.hidden-actions');
      // A video without Tags has no .video-tags to replace, and on the Archived page they
      // belong before the buttons.
      if (existing) existing.outerHTML = pills;
      else if (actions) actions.insertAdjacentHTML('beforebegin', pills);
      else info.insertAdjacentHTML('beforeend', pills);
    }
  }

  async function change(path, body) {
    const videoId = video;
    close();
    try {
      showPills(videoId, (await request(path, body)).pills);
      return true;
    } catch (err) {
      say(err.message);
      return false;
    }
  }
  const tagsPath = () => `/videos/${encodeURIComponent(video)}/tags`;

  function why(t) {
    if (t.by_hand && !t.via.length) return 'Added by you';
    const more = t.via.length - 1;
    return `Has YouTube tag “${t.via[0]}”${more > 0 ? ` and ${more} more` : ''}`;
  }

  async function openPillMenu(pill, x, y) {
    const mine = opened, note = pillMenu.querySelector('.context-menu-note');
    video = pill.closest('.video-tags').dataset.videoId;
    tag = null;
    note.textContent = '…';
    pillMenu.querySelectorAll('button').forEach(b => { b.disabled = true; });
    showAt(pillMenu, x, y);
    let text;
    try {
      tag = (await request(tagsPath())).shown.find(t => t.name === pill.dataset.tagName) ?? null;
      text = tag ? why(tag) : 'This video no longer has this Tag';
    } catch (err) {
      text = err.message;
    }
    if (mine !== opened) return;
    note.textContent = text;
    pillMenu.querySelectorAll('button').forEach(b => { b.disabled = !tag; });
    showAt(pillMenu, x, y);
  }

  async function openCardMenu(el, x, y) {
    const mine = opened, putBack = $('video-card-put-back');
    card = el;
    video = el.dataset.videoId;
    $('video-card-hide').style.display = el.closest('.hidden-videos-grid') ? 'none' : '';
    putBack.innerHTML = '';
    showAt(cardMenu, x, y);
    let removed;
    try {
      ({ removed } = await request(tagsPath()));
    } catch {
      return;  // the rest of the menu works without it
    }
    if (mine !== opened || !removed.length) return;
    putBack.innerHTML = html`<p class="context-menu-note">You removed:</p>
      ${removed.map(t => html`<button type="button" data-put-back="${t.name}">Put back ${t.name}</button>`)}`;
    showAt(cardMenu, x, y);
  }

  function openAddTag() {
    const { left, top } = cardMenu.getBoundingClientRect(), note = popover.querySelector('.context-menu-note');
    close();
    note.innerHTML = '';
    tagPicker(popover.querySelector('.tag-picker-slot'), {
      tags: () => tagNames.map(name => ({ name })), placeholder: 'Find a Tag',
      onPick: t => change(`${tagsPath()}/add`, { name: t.name }),
      onCreate: createTag,
    });
    showAt(popover, left, top);
    popover.querySelector('input').focus();
  }

  /** Making a Tag of a name YouTube already uses puts it on other videos too, so say so first. */
  async function createTag(name) {
    const mine = opened, note = popover.querySelector('.context-menu-note');
    let found;
    const create = async () => {
      const told = found.videos || found.taken_from ? { told: { videos: found.videos, taken_from: found.taken_from } } : {};
      if (await change(`${tagsPath()}/add`, { name, create: true, ...told }) && !tagNames.includes(name)) tagNames.push(name);
    };
    try {
      found = await request(`/tags/preview?${new URLSearchParams({ new: name })}`);
    } catch (err) {
      say(err.message);
      return;
    }
    if (mine !== opened) return;
    if (!found.videos && !found.taken_from) { create(); return; }
    note.innerHTML = html`${found.videos > 0 && `${count(found.videos, 'video')} YouTube tagged “${name}” will have this Tag too. `}
      ${found.taken_from && `It is included by ${found.taken_from} now, and will be taken from it.`}
      <button type="button">Create Tag</button>`;
    note.querySelector('button').addEventListener('click', create);
    note.querySelector('button').focus();
  }

  on(document, 'contextmenu', e => {
    close();
    const pill = e.target.closest('.tag-pill'), el = e.target.closest('.video-card');
    if (!pill && !el) return;
    e.preventDefault();
    if (pill) openPillMenu(pill, e.clientX, e.clientY); else openCardMenu(el, e.clientX, e.clientY);
  });
  on(document, 'click', e => {
    if (![pillMenu, cardMenu, popover].some(el => el.contains(e.target)) && e.target.isConnected) close();
  });
  on(document, 'keydown', e => { if (e.key === 'Escape') close(); });

  on($('tag-pill-remove'), 'click', () => change(`${tagsPath()}/remove`, { tag_id: tag.id }));
  on($('tag-pill-open'), 'click', () => { const { id } = tag; close(); startCardMenus.visit(`/tags?tag=${id}`); });
  on($('video-card-add-tag'), 'click', openAddTag);
  on($('video-card-put-back'), 'click', e => {
    const { putBack } = e.target.dataset;
    if (putBack) change(`${tagsPath()}/add`, { name: putBack });
  });
  on($('video-card-hide'), 'click', async () => {
    const el = card, videoId = video;
    close();
    if ((await fetch(`/videos/${videoId}/hide`, { method: 'POST' })).ok) el.remove();
  });

  return { stop: () => { listening.abort(); clearTimeout(noticeTimer); } };
}
startCardMenus.visit = url => { location.href = url; };  // replaced in tests: jsdom can't navigate

if (typeof module === 'undefined') {
  startCardMenus(JSON.parse(document.getElementById('tag-names').textContent));
} else {
  module.exports = { startCardMenus };
}
