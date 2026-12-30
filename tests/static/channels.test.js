const { startChannels } = require('../../webapp/static/channels.js');
const { closeMenu } = require('../../webapp/static/menu.js');
const { say } = require('../../webapp/static/notice.js');

const tick = async () => { for (let i = 0; i < 40; i++) await Promise.resolve(); };
const $ = s => document.querySelector(s);
const url = id => `https://www.youtube.com/channel/${id}`;
const card = (id, place, { favorite = false } = {}) => `
  <article class="card channel-card" data-channel-id="${id}" data-channel-url="${url(id)}" data-name="${id}" data-place="${place}"
    ${favorite ? 'data-favorite' : ''} ${place === 'archived' ? 'data-archived-at="2024-01-01"' : ''}>
    <h3><a href="#" class="card-title" data-visit><b>${id}</b></a></h3><button data-act="menu"></button>
    ${place === 'archived' ? '<button data-act="restore"></button>' : ''}
    ${place === 'explore' ? '<span class="channel-opened" hidden>Opened</span>' : ''}
  </article>`;
const shelf = (cards, search) => `<section class="shelf" id="explore-shelf" data-shelf="explore" ${search ? 'data-searching' : ''}>
  <h2><button class="shelf-fold">Explore</button></h2><span class="shelf-note"><button data-act="refresh"></button></span><span class="shelf-place"></span>
  <div class="shelf-body"><button class="shelf-arrow--back"></button><div class="shelf-track">${cards}</div>
  <button class="shelf-arrow--next"></button><p class="shelf-empty" hidden></p></div></section>`;
const shelfOpen = () => !$('.shelf-body').hidden;
const above = top => `<p id="channel-count">1 channel</p><div id="channel-top">${top}</div>`;
const page = ({ search = false, top = '', list = '' }) => `<main tabindex="-1">
  <form id="channel-filter-form"><input name="search"><button type="button" data-filter="favorites" aria-pressed="false"></button></form>
  ${above(top && shelf(top, search))}
  <div id="channel-container"><div id="channel-grid" class="card-grid">${list}</div></div></main>
  <b data-count="archived_channels">0</b><div id="card-notice"></div>`;
const listed = () => [...document.querySelectorAll('.card-grid .channel-card')].map(c => c.dataset.channelId);
const the = (id, place = 'list') => $(`[data-channel-id="${id}"][data-place="${place}"]`);
const menu = el => el.querySelector('[data-act=menu]');
const click = async (el, type = 'click') => {
  el.dispatchEvent(new MouseEvent(type, { bubbles: true, cancelable: true }));
  await tick();
};
const items = () => [...document.querySelectorAll('[role=menuitem]')];
/** Not waiting for the answer. */
function pick(el, label) {
  menu(el).click();
  items().find(i => i.textContent === label).click();
}
async function choose(el, label) {
  pick(el, label);
  await tick();
}
const notice = () => $('#card-notice').textContent.trim().replace(/\s+/g, ' ');
const undo = () => click($('#card-notice button'));

let app, calls, fails, fresh;
const show = options => {
  document.body.innerHTML = page(options);
  app = startChannels();
};

beforeEach(() => {
  jest.useFakeTimers();
  calls = [];
  fails = null;
  fresh = '<p id="fresh"></p>';  // what the server then has above the list
  localStorage.clear();
  window.matchMedia = () => ({ matches: true });
  global.CSS = { escape: s => s };
  global.htmx = { ajax: jest.fn(async () => {}) };
  global.fetch = jest.fn(async (path, opts = {}) => {
    if (path === '/counts') return { ok: true, json: async () => ({ archived_channels: 1 }) };
    calls.push([path, opts.body ? Object.values(JSON.parse(opts.body))[0] ?? null : opts.method ?? 'GET']);
    if (fails?.test(path)) return { ok: false, status: 500, json: async () => ({ error: 'No room' }), text: async () => '' };
    return { ok: true, status: 200, json: async () => ({ status: 'ok', was: WAS }), text: async () => above(fresh) };
  });
  window.confirmDelete = jest.fn();
});
afterEach(() => {
  app.stop();
  closeMenu();
  say('');
  jest.useRealTimers();
  delete window.confirmDelete;
  delete window.matchMedia;
});

const TOP = ['/channels?part=top', 'GET'];
const WAS = { explore_since: '2024-01-01', date_last_explored: null };
const changes = () => calls.filter(c => c[1] !== 'GET').map(c => c[0]);

test.each([
  ['list', {}, ['Add to favorites', 'Archive']],
  ['favorites', { favorite: true }, ['Remove from favorites', 'Archive']],
  ['explore', {}, ['Add to favorites', 'Not now, show another', 'Archive']],
  ['archived', {}, ['Delete permanently']],
])('the menu on %s', async (place, state, expected) => {
  show({ list: card('UCa', place, state) });
  await click(menu(the('UCa', place)));
  expect(items().map(i => i.textContent)).toEqual(expected);
});

test('archiving takes the card out of the list, and Undo puts it back in place', async () => {
  show({ list: card('UCa', 'list') + card('UCb', 'list') + card('UCc', 'list') });
  await choose(the('UCb'), 'Archive');
  expect(calls).toEqual([['/api/channel/hide', url('UCb')], TOP]);
  expect(listed()).toEqual(['UCa', 'UCc']);
  expect($('#fresh')).not.toBeNull();
  expect($('[data-count]').textContent).toBe('1');
  expect(notice()).toBe('ArchivedUndo');
  expect(document.activeElement).toBe(menu(the('UCc')));

  calls = [];
  await undo();
  expect(calls).toEqual([['/api/channel/unhide', url('UCb')], TOP]);
  expect(listed()).toEqual(['UCa', 'UCb', 'UCc']);
  expect(notice()).toBe('Undone');
  expect(document.activeElement).toBe(menu(the('UCb')));
});

test('acting on an Explore card also takes it out of the list, and the keyboard stays in Explore', async () => {
  show({ top: card('UCa', 'explore') + card('UCb', 'explore'), list: card('UCa', 'list') + card('UCb', 'list') });
  fresh = shelf(card('UCnew', 'explore') + card('UCb', 'explore'));
  await choose(the('UCa', 'explore'), 'Archive');
  expect(listed()).toEqual(['UCb']);
  expect(document.activeElement).toBe(menu(the('UCnew', 'explore')));
});

test('a favorite stays where it is in the list', async () => {
  show({ top: card('UCa', 'explore'), list: card('UCa', 'list') + card('UCb', 'list') });
  await choose(the('UCa'), 'Add to favorites');
  expect(calls).toEqual([['/api/channel/favorite/add', url('UCa')], TOP]);
  expect(listed()).toEqual(['UCa', 'UCb']);
  expect('favorite' in the('UCa').dataset).toBe(true);
  expect(notice()).toBe('Added to favoritesUndo');
  calls = [];
  await undo();
  expect(calls).toEqual([['/api/channel/favorite/remove', url('UCa')], TOP]);
  expect('favorite' in the('UCa').dataset).toBe(false);
});

test('one no longer a favorite leaves the list of favorites, and can come back', async () => {
  show({ list: card('UCa', 'favorites', { favorite: true }) + card('UCb', 'favorites', { favorite: true }) });
  await choose(the('UCa', 'favorites'), 'Remove from favorites');
  expect(listed()).toEqual(['UCb']);
  await undo();
  expect(listed()).toEqual(['UCa', 'UCb']);
  expect('favorite' in the('UCa', 'favorites').dataset).toBe(true);
});

test('Not now brings another, and can be undone', async () => {
  show({ top: card('UCa', 'explore') });
  fresh = shelf(card('UCnew', 'explore'));
  await choose(the('UCa', 'explore'), 'Not now, show another');
  expect(calls).toEqual([['/channels/UCa/explore/remove', null], TOP]);
  expect(the('UCa', 'explore')).toBeNull();
  calls = [];
  fresh = shelf(card('UCa', 'explore'));
  await undo();
  expect(calls).toEqual([['/channels/UCa/put-back', WAS], TOP]);
  expect(document.activeElement).toBe(menu(the('UCa', 'explore')));
});

test('Explore is closed while searching, and opens again after', async () => {
  show({ search: true, top: card('UCa', 'explore') });
  expect(shelfOpen()).toBe(false);
  $('#channel-top').innerHTML = shelf(card('UCa', 'explore'));
  document.body.dispatchEvent(new Event('htmx:afterSettle', { bubbles: true }));
  expect(shelfOpen()).toBe(true);
  await click($('.shelf-fold'));
  expect(shelfOpen()).toBe(false);
});

test('Show others starts from the first, and keeps the keyboard', async () => {
  const two = card('UCa', 'explore') + card('UCb', 'explore');
  show({ top: two });
  fresh = shelf(two);
  await click($('.shelf-arrow--next'));
  expect($('.shelf-place').textContent).toBe('2 of 2');
  await click($('[data-act=refresh]'));
  expect(calls).toEqual([['/channels/explore/refresh', 'POST'], TOP]);
  expect($('.shelf-place').textContent).toBe('1 of 2');
  expect(document.activeElement).toBe($('[data-act=refresh]'));
});

test.each([
  ['the list', { list: card('UCa', 'list') }, 'list'],
  // Its page of the list isn't loaded.
  ['Explore', { top: card('UCa', 'explore'), list: card('UCb', 'list') }, 'explore'],
])('undo after a search replaced the list asks for it again: from %s', async (_, options, place) => {
  show(options);
  await choose(the('UCa', place), 'Archive');
  $('#channel-container').innerHTML = '<div id="channel-grid" class="card-grid"></div>';
  await undo();
  expect(htmx.ajax).toHaveBeenCalledTimes(1);
});

test('two quick clicks on the favorite end where the last one asked', async () => {
  show({ list: card('UCa', 'list') });
  pick(the('UCa'), 'Add to favorites');
  pick(the('UCa'), 'Remove from favorites');
  await tick();
  expect(changes()).toEqual(['/api/channel/favorite/add', '/api/channel/favorite/remove']);
  expect('favorite' in the('UCa').dataset).toBe(false);
});

test('archiving twice asks once', async () => {
  show({ list: card('UCa', 'list') });
  pick(the('UCa'), 'Archive');
  pick(the('UCa'), 'Archive');
  await tick();
  expect(changes()).toHaveLength(1);
  await undo();
  expect(listed()).toEqual(['UCa']);
});

test('two channels one after the other: Undo is for the last', async () => {
  show({ list: card('UCa', 'list') + card('UCb', 'list') });
  pick(the('UCa'), 'Archive');
  pick(the('UCb'), 'Archive');
  await tick();
  expect(listed()).toEqual([]);
  await undo();
  expect(listed()).toEqual(['UCb']);
});

test.each(['Add to favorites', 'Archive'])('a failed "%s" changes nothing and says so', async label => {
  show({ list: card('UCa', 'list') });
  fails = /api/;
  await choose(the('UCa'), label);
  expect(listed()).toEqual(['UCa']);
  expect('favorite' in the('UCa').dataset).toBe(false);
  expect(notice()).toBe('No room');
});

test('a failed Undo can be tried again', async () => {
  show({ list: card('UCa', 'list') });
  await choose(the('UCa'), 'Archive');
  fails = /unhide/;
  await undo();
  expect(notice()).toBe('No roomUndo');
  fails = null;
  await undo();
  expect(listed()).toEqual(['UCa']);
});

test.each(['click', 'auxclick'])('opening an Explore card with a %s marks it', async type => {
  show({ top: card('UCa', 'explore') });
  $('.card-title b').addEventListener(type, e => e.preventDefault());
  await click($('.card-title b'), type);
  expect($('.channel-opened').hidden).toBe(false);
  expect(calls).toEqual([]);
});

test('restoring leaves the Archived page, and Undo archives it as of the same day', async () => {
  show({ list: card('UCa', 'archived') + card('UCb', 'archived') });
  await click($('[data-act=restore]'));
  expect(calls).toEqual([['/api/channel/unhide', url('UCa')]]);
  expect(listed()).toEqual(['UCb']);
  await undo();
  expect(calls[1]).toEqual(['/channels/UCa/put-back', { date_hidden: '2024-01-01' }]);
  expect(listed()).toEqual(['UCa', 'UCb']);
});

test('deleting asks first, and can\'t be undone', async () => {
  show({ list: card('UCa', 'archived') });
  await choose(the('UCa', 'archived'), 'Delete permanently');
  expect(calls).toEqual([]);
  window.confirmDelete.mock.calls[0][0].onConfirm();
  await tick();
  expect(calls).toEqual([['/api/channel/delete', url('UCa')]]);
  expect(listed()).toEqual([]);
  expect(notice()).toBe('Deleted');
});

test('a filter button turns on, asks again, and is sent only while on', async () => {
  show({});
  const form = $('form'), filter = $('[data-filter]');
  form.requestSubmit = jest.fn();
  const sent = () => {
    const detail = { parameters: { search: '', sort: 'video_count' } };
    form.dispatchEvent(new CustomEvent('htmx:configRequest', { bubbles: true, detail }));
    return detail.parameters;
  };
  await click(filter);
  expect([filter.getAttribute('aria-pressed'), form.requestSubmit.mock.calls.length]).toEqual(['true', 1]);
  expect(sent()).toEqual({ favorites: '1' });
  await click(filter);
  expect(sent()).toEqual({});
});

test('showing others while Airchivist is not running says so', async () => {
  show({ top: card('UCa', 'explore') });
  fetch.mockRejectedValue(new TypeError('Failed to fetch'));
  await click($('[data-act=refresh]'));
  expect($('#card-notice').textContent).toBe('Couldn’t reach Airchivist. Is it still running?');
});
