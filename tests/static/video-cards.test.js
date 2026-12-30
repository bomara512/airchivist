const { startVideoCards } = require('../../webapp/static/video-cards.js');
const { say } = require('../../webapp/static/notice.js');
const { closeMenu } = require('../../webapp/static/menu.js');

const $ = s => document.querySelector(s);
const tick = async () => { for (let i = 0; i < 40; i++) await Promise.resolve(); };
const card = (id, place, { favorite = false, queued = false } = {}) => `
  <article class="card video-card" data-video-id="${id}" data-title="Video ${id}" data-channel-id="UC1" data-place="${place}"
    ${favorite ? 'data-favorite' : ''} ${queued ? 'data-queued' : ''}>
    <a href="#" data-visit>t</a><button data-act="menu"></button>
    ${place === 'archived' ? '<button data-act="restore"></button>' : ''}<div class="video-tags"></div></article>`;
const ids = (within = 'main') => [...document.querySelectorAll(`${within} .video-card`)].map(c => c.dataset.videoId);
const posts = () => fetch.mock.calls.filter(([, o]) => o?.method === 'POST').map(([path, o]) => [path, o.body && JSON.parse(o.body)]);
let cards, replies;

function show(...list) {
  document.body.innerHTML = `<main tabindex="-1"><div id="video-container"><div id="video-grid">${list.join('')}</div></div></main>
    <b data-count="favorites">0</b><div id="card-notice"></div>`;
}
async function open(selector) {
  $(`${selector} [data-act=menu]`).click();
  await tick();
}
const items = () => [...document.querySelectorAll('[role=menuitem]')].map(el => el.textContent);
async function choose(selector, label) {
  await open(selector);
  [...document.querySelectorAll('[role=menuitem]')].find(el => el.textContent === label).click();
  await tick();
}
async function undo() {
  $('#card-notice button').click();
  await tick();
}

beforeEach(() => {
  replies = { change: { was: { favorite: false } }, counts: { favorites: 1 } };
  global.CSS = { escape: s => s };
  global.htmx = { ajax: jest.fn() };
  window.confirmDelete = jest.fn();
  global.fetch = jest.fn(async path => {
    const value = replies[path.split('/').pop()] ?? {};
    if (value instanceof Error) return { ok: false, status: 500, json: async () => ({ error: value.message }) };
    return { ok: true, status: 200, json: async () => value };
  });
  cards = startVideoCards([]);
});
afterEach(() => { cards.stop(); closeMenu(); say(''); delete global.fetch; delete global.htmx; delete window.confirmDelete; });

test.each([
  ['list', {}, ['Add to favorites', 'Add to Watch Later', 'Edit tags', 'Open channel on YouTube', 'Archive']],
  ['favorites', { favorite: true, queued: true },
    ['Remove from favorites', 'Remove from Watch Later', 'Edit tags', 'Open channel on YouTube', 'Archive']],
  ['rediscover', {}, ['Add to favorites', 'Add to Watch Later', 'Edit tags', 'Open channel on YouTube', 'Remove from Rediscover', 'Archive']],
  ['archived', {}, ['Edit tags', 'Open channel on YouTube', 'Delete permanently']],
])('the menu on %s', async (place, state, expected) => {
  show(card('a', place, state));
  await open('.video-card');
  expect(items()).toEqual(expected);
});

test('a right click opens the same menu', async () => {
  show(card('a', 'list'));
  const event = new MouseEvent('contextmenu', { bubbles: true, cancelable: true });
  $('[data-visit]').dispatchEvent(event);
  expect(event.defaultPrevented).toBe(true);
  expect(items()).toContain('Archive');
});

test('a favorite stays in place, on every copy, and can be undone', async () => {
  show(card('a', 'rediscover'), card('a', 'list'), card('b', 'list'));
  await choose('.video-card', 'Add to favorites');
  expect(posts()).toEqual([['/videos/a/change', { change: 'favorite' }]]);
  expect(document.querySelectorAll('[data-favorite]')).toHaveLength(2);
  expect($('#card-notice').textContent).toContain('Added to favorites');
  expect($('[data-count]').textContent).toBe('1');
  await undo();
  expect(posts()[1]).toEqual(['/videos/a/put-back', { was: { favorite: false } }]);
  expect(document.querySelectorAll('[data-favorite]')).toHaveLength(0);
  expect(ids()).toEqual(['a', 'a', 'b']);
});

test.each([
  ['Archive', 'archive', 'list', {}, 'Archived', ['b']],
  ['Remove from Watch Later', 'unqueue', 'watch_later', { queued: true }, 'Removed from Watch Later', ['b']],
  ['Remove from Watch Later', 'unqueue', 'list', { queued: true }, 'Removed from Watch Later', ['a', 'b']],
  ['Remove from favorites', 'unfavorite', 'favorites', { favorite: true }, 'Removed from favorites', ['b']],
  ['Remove from favorites', 'unfavorite', 'list', { favorite: true }, 'Removed from favorites', ['a', 'b']],
  ['Add to Watch Later', 'queue', 'rediscover', {}, 'Added to Watch Later', ['b']],
  ['Remove from Rediscover', 'unshelve', 'rediscover', {}, 'Removed from Rediscover', ['b']],
])('%s (%s) from %s', async (label, change, place, state, message, left) => {
  show(card('a', place, state), card('b', place));
  replies.change = { was: { queue: 1 } };
  await choose('.video-card', label);
  expect(posts()).toEqual([['/videos/a/change', { change }]]);
  expect(ids()).toEqual(left);
  expect($('#card-notice').textContent).toContain(message);
  await undo();
  expect(ids()).toEqual(['a', 'b']);
  expect(document.activeElement).toBe($('[data-video-id=a] [data-act=menu]'));
});

test('restoring from the Archived page', async () => {
  show(card('a', 'archived'), card('b', 'archived'));
  replies.change = { was: { archived: true } };
  $('[data-act=restore]').click();
  await tick();
  expect(posts()).toEqual([['/videos/a/change', { change: 'restore' }]]);
  expect(ids()).toEqual(['b']);
  await undo();
  expect(ids()).toEqual(['a', 'b']);
});

test('deleting asks first, then can’t be undone', async () => {
  show(card('a', 'archived'), card('b', 'archived'));
  await choose('.video-card', 'Delete permanently');
  expect(posts()).toEqual([]);
  window.confirmDelete.mock.calls[0][0].onConfirm();
  await tick();
  expect(posts()).toEqual([['/videos/a/delete', undefined]]);
  expect(ids()).toEqual(['b']);
  expect($('#card-notice button')).toBeNull();
});

test('a failure changes nothing and says so', async () => {
  show(card('a', 'list'));
  replies.change = new Error('Broken');
  await choose('.video-card', 'Add to favorites');
  expect($('[data-favorite]')).toBeNull();
  expect($('#card-notice').textContent).toBe('Broken');
  await choose('.video-card', 'Archive');
  expect(ids()).toEqual(['a']);
});

test('two quick changes end where the last asked', async () => {
  show(card('a', 'list'));
  await open('.video-card');
  $('[role=menuitem]').click();          // favorite, not answered yet
  $('[data-act=menu]').click();
  expect(items()[0]).toBe('Remove from favorites');
  $('[role=menuitem]').click();
  await tick();
  expect(posts().map(p => p[1].change)).toEqual(['favorite', 'unfavorite']);
  expect($('[data-favorite]')).toBeNull();
});

test('nothing to undo when it was already so', async () => {
  show(card('a', 'list'));
  replies.change = { was: {} };
  await choose('.video-card', 'Add to favorites');
  expect($('#card-notice').textContent).toBe('Added to favorites');
});

test('when a card goes, the keyboard moves to the next one', async () => {
  show(card('a', 'list'), card('b', 'list'));
  await choose('[data-video-id=b]', 'Archive');
  expect(document.activeElement).toBe($('[data-video-id=a] [data-act=menu]'));
  await choose('[data-video-id=a]', 'Archive');
  expect(document.activeElement).toBe($('main'));
});

test('undo after the list was replaced asks for it again', async () => {
  show(card('a', 'list'), card('b', 'list'));
  await choose('.video-card', 'Archive');
  $('#video-grid').innerHTML = card('b', 'list');
  await undo();
  expect(htmx.ajax).toHaveBeenCalledWith('GET', expect.any(String), { target: '#video-container', swap: 'outerHTML' });
});

test.each(['click', 'auxclick'])('opening a Rediscover card with a %s takes it away there only', async type => {
  show(card('a', 'rediscover'), card('a', 'list'));
  const told = jest.fn();
  document.addEventListener('cards-changed', told, { once: true });
  $('[data-visit]').dispatchEvent(new MouseEvent(type, { bubbles: true, button: type === 'click' ? 0 : 1 }));
  expect(ids()).toEqual(['a', 'a']);  // still there while the browser follows the link
  jest.runOnlyPendingTimers();
  expect(ids()).toEqual(['a']);
  expect($('.video-card').dataset.place).toBe('list');
  expect(told).toHaveBeenCalled();
});

describe('Watch Later', () => {
  const places = () => [...document.querySelectorAll('.queue-position-badge')].map(b => b.textContent);
  beforeEach(() => {
    show(...['a', 'b', 'c'].map((id, i) => card(id, 'watch_later', { queued: true })
      .replace('<a ', `<span class="queue-position-badge">${i + 1}</span><a `)));
  });

  test('the first can’t move up, the last can’t move down', async () => {
    const moves = async id => { await open(`[data-video-id=${id}]`); const found = items().filter(i => i.startsWith('Move')); closeMenu(); return found; };
    expect(await moves('a')).toEqual(['Move down']);
    expect(await moves('b')).toEqual(['Move to top', 'Move up', 'Move down']);
    expect(await moves('c')).toEqual(['Move to top', 'Move up']);
  });

  test.each([['Move up', 'c', ['a', 'c', 'b'], 2], ['Move down', 'a', ['b', 'a', 'c'], 2], ['Move to top', 'c', ['c', 'a', 'b'], 1]])(
    '%s', async (label, id, order, position) => {
      await choose(`[data-video-id=${id}]`, label);
      expect(ids()).toEqual(order);
      expect(places()).toEqual(['1', '2', '3']);
      expect(posts()).toEqual([[`/videos/${id}/watch-later/reorder`, { position }]]);
      expect(document.activeElement).toBe($(`[data-video-id=${id}] [data-act=menu]`));
      await undo();
      expect(ids()).toEqual(['a', 'b', 'c']);
    });

  test('a failed move goes back', async () => {
    replies.reorder = new Error('Broken');
    await choose('[data-video-id=c]', 'Move up');
    expect(ids()).toEqual(['a', 'b', 'c']);
    expect($('#card-notice').textContent).toBe('Broken');
  });

  test('removing one renumbers the rest, and Undo again', async () => {
    replies.change = { was: { queue: 1 } };
    await choose('[data-video-id=a]', 'Remove from Watch Later');
    expect(places()).toEqual(['1', '2']);
    await undo();
    expect(places()).toEqual(['1', '2', '3']);
  });

  test('dragging', async () => {
    const drag = (type, id) => {
      const event = new Event(type, { bubbles: true, cancelable: true });
      event.dataTransfer = {};
      $(`[data-video-id=${id}]`).dispatchEvent(event);
    };
    drag('dragstart', 'c');
    drag('dragover', 'b');
    drag('dragover', 'a');
    drag('dragend', 'c');
    await tick();
    expect(ids()).toEqual(['c', 'a', 'b']);
    expect(posts()).toEqual([['/videos/c/watch-later/reorder', { position: 1 }]]);
  });

  test('dragging back to where it was asks for nothing', async () => {
    for (const type of ['dragstart', 'dragend']) {
      const event = new Event(type, { bubbles: true });
      event.dataTransfer = {};
      $('[data-video-id=b]').dispatchEvent(event);
    }
    await tick();
    expect(posts()).toEqual([]);
  });
});

test('deleting while Airchivist is not running leaves the card and says so', async () => {
  show(card('a', 'archived'));
  global.fetch = jest.fn().mockRejectedValue(new TypeError('Failed to fetch'));
  await choose('.video-card', 'Delete permanently');
  confirmDelete.mock.calls[0][0].onConfirm();
  await tick();
  expect(ids()).toEqual(['a']);
  expect($('#card-notice').textContent).toBe('Couldn’t reach Airchivist. Is it still running?');
});
