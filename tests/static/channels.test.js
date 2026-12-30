const { startChannels } = require('../../webapp/static/channels.js');

const tick = async () => { for (let i = 0; i < 40; i++) await Promise.resolve(); };
const $ = s => document.querySelector(s);
const url = id => `https://www.youtube.com/channel/${id}`;
const card = (id, place, { on = false, name = id } = {}) => `
  <div class="channel-card" data-channel-id="${id}" data-channel-url="${url(id)}" data-name="${name}" data-place="${place}">
    <a href="#" class="channel-name" data-visit><b>${id}</b></a>
    ${place === 'archived' ? '<button data-act="restore"></button><button data-act="delete"></button>'
    : `<button class="favorite-btn" data-act="favorite" aria-pressed="${on}"></button><button data-act="archive"></button>`}
    ${place === 'explore' ? '<span class="channel-opened" hidden>Opened</span>' : ''}
  </div>`;
const shelf = (cards, search) => `<section class="shelf" id="explore-shelf" data-shelf="explore" ${search ? 'data-searching' : ''}>
  <h2><button class="shelf-fold">Explore</button></h2><span class="shelf-note"><button data-act="refresh"></button></span><span class="shelf-place"></span>
  <div class="shelf-body"><button class="shelf-arrow--back"></button><div class="shelf-track">${cards}</div>
  <button class="shelf-arrow--next"></button><p class="shelf-empty" hidden></p></div></section>`;
const shelfOpen = () => !$('.shelf-body').hidden;
const page = ({ search = false, top = '', list = '' }) => `
  <div id="channel-top"><h2></h2>${top && shelf(top, search)}</div>
  <div id="channel-container"><div id="channel-grid">${list}</div></div><div id="card-notice"></div>`;
const listed = () => [...document.querySelectorAll('#channel-grid .channel-card')].map(c => c.dataset.channelId);
const button = (id, act, place = 'list') => $(`[data-channel-id="${id}"][data-place="${place}"] [data-act="${act}"]`);
const click = async (el, type = 'click') => {
  el.dispatchEvent(new MouseEvent(type, { bubbles: true, cancelable: true }));
  await tick();
};
const notice = () => $('#card-notice').textContent.trim().replace(/\s+/g, ' ');
const undo = () => click($('#card-notice button'));

let app, calls, fails, reload;
const show = options => {
  document.body.innerHTML = page(options);
  app = startChannels({ reload });
};

beforeEach(() => {
  jest.useFakeTimers();
  calls = [];
  fails = null;
  reload = jest.fn();
  localStorage.clear();
  window.matchMedia = () => ({ matches: true });
  global.CSS = { escape: s => s };
  global.htmx = { ajax: jest.fn(async () => {}) };
  global.fetch = jest.fn(async (path, opts = {}) => {
    calls.push([path, opts.body ? JSON.parse(opts.body).url : opts.method ?? 'GET']);
    if (fails?.test(path)) return { ok: false, status: 500, json: async () => ({ error: 'No room' }), text: async () => '' };
    return { ok: true, status: 200, json: async () => ({ status: 'ok' }), text: async () => '<h2></h2><p id="fresh"></p>' };
  });
  window.confirmDelete = jest.fn();
});
afterEach(() => {
  app.stop();
  jest.useRealTimers();
  delete window.confirmDelete;
  delete window.matchMedia;
});

const TOP = ['/channels?part=top', 'GET'];

test('archiving takes the card out of the list, and Undo puts it back in place', async () => {
  show({ list: card('UCa', 'list') + card('UCb', 'list') + card('UCc', 'list') });
  await click(button('UCb', 'archive'));
  expect(calls).toEqual([['/api/channel/hide', url('UCb')], TOP]);
  expect(listed()).toEqual(['UCa', 'UCc']);
  expect($('#fresh')).not.toBeNull();
  expect(notice()).toBe('Archived UCbUndo');

  calls = [];
  await undo();
  expect(calls).toEqual([['/api/channel/unhide', url('UCb')], TOP]);
  expect(listed()).toEqual(['UCa', 'UCb', 'UCc']);
  expect(button('UCb', 'archive').disabled).toBe(false);
  expect(notice()).toBe('');
});

test('acting on an Explore card also takes it out of the list', async () => {
  show({ top: card('UCa', 'explore'), list: card('UCa', 'list') + card('UCb', 'list') });
  await click(button('UCa', 'archive', 'explore'));
  expect(listed()).toEqual(['UCb']);
});

test('a favorite stays where it is in the list, with nothing to undo', async () => {
  show({ list: card('UCa', 'list') + card('UCb', 'list') });
  const favorite = button('UCa', 'favorite');
  await click(favorite);
  expect(calls).toEqual([['/api/channel/favorite/add', url('UCa')], TOP]);
  expect(favorite.classList.contains('favorite-btn--active')).toBe(true);
  expect([favorite.getAttribute('aria-pressed'), favorite.title]).toEqual(['true', 'Remove from favorites']);
  expect(listed()).toEqual(['UCa', 'UCb']);
  expect(notice()).toBe('');
});

test('a favorite leaves Explore, which can be undone', async () => {
  show({ top: card('UCa', 'explore'), list: card('UCa', 'list') });
  await click(button('UCa', 'favorite', 'explore'));
  expect(notice()).toBe('Added UCa to favoritesUndo');
  expect(button('UCa', 'favorite').classList.contains('favorite-btn--active')).toBe(true);
  calls = [];
  await undo();
  expect(calls).toEqual([['/api/channel/favorite/remove', url('UCa')], TOP]);
  expect(button('UCa', 'favorite').classList.contains('favorite-btn--active')).toBe(false);
  expect(notice()).toBe('');
});

test('two quick clicks on an Explore favorite leave nothing to undo', async () => {
  show({ top: card('UCa', 'explore') });
  const favorite = button('UCa', 'favorite', 'explore');
  favorite.click();
  favorite.click();
  await tick();
  expect(calls.filter(c => c[1] !== 'GET').map(c => c[0])).toEqual(['/api/channel/favorite/add', '/api/channel/favorite/remove']);
  expect(notice()).toBe('');
});

test('Explore is closed while searching, and opens again after', async () => {
  show({ search: true, top: card('UCa', 'explore') });
  expect(shelfOpen()).toBe(false);
  $('#channel-top').innerHTML = `<h2></h2>${shelf(card('UCa', 'explore'))}`;
  document.body.dispatchEvent(new Event('htmx:afterSettle', { bubbles: true }));
  expect(shelfOpen()).toBe(true);
  await click($('.shelf-fold'));
  expect(shelfOpen()).toBe(false);
});

test('Show others starts from the first, and keeps the keyboard', async () => {
  const two = card('UCa', 'explore') + card('UCb', 'explore');
  show({ top: two });
  global.fetch.mockImplementation(async () => ({ ok: true, text: async () => shelf(two) }));
  await click($('.shelf-arrow--next'));
  expect($('.shelf-place').textContent).toBe('2 of 2');
  await click($('[data-act=refresh]'));
  expect($('.shelf-place').textContent).toBe('1 of 2');
  expect(document.activeElement).toBe($('[data-act=refresh]'));
});

test('undo after the list was replaced reloads everything', async () => {
  show({ list: card('UCa', 'list') });
  await click(button('UCa', 'archive'));
  $('#channel-container').innerHTML = '<div id="channel-grid"></div>';
  await undo();
  expect(htmx.ajax).toHaveBeenCalledTimes(1);
});

test('undoing an archive redraws search results it is missing from', async () => {
  show({ top: card('UCa', 'explore'), list: card('UCb', 'list') });  // its page of the list isn't loaded
  await click(button('UCa', 'archive', 'explore'));
  $('#channel-container').innerHTML = '<div id="channel-grid"></div>';
  await undo();
  expect(htmx.ajax).toHaveBeenCalledTimes(1);
});

test('messages still show after Back has replaced the page body', async () => {
  show({ list: card('UCa', 'list') });
  document.body.innerHTML = page({ list: card('UCa', 'list') });
  await click(button('UCa', 'archive'));
  expect(notice()).toBe('Archived UCaUndo');
});

test('two quick clicks on the favorite end where the last one asked', async () => {
  show({ list: card('UCa', 'list') });
  const favorite = button('UCa', 'favorite');
  favorite.click();
  expect(favorite.getAttribute('aria-pressed')).toBe('true');
  favorite.click();
  await tick();
  expect(calls.filter(c => c[1] !== 'GET').map(c => c[0])).toEqual(['/api/channel/favorite/add', '/api/channel/favorite/remove']);
  expect(favorite.getAttribute('aria-pressed')).toBe('false');
});

test('two quick clicks on Archive send one request', async () => {
  show({ list: card('UCa', 'list') });
  button('UCa', 'archive').click();
  button('UCa', 'archive').click();
  await tick();
  expect(calls.filter(c => c[1] !== 'GET')).toHaveLength(1);
});

test('two channels one after the other: Undo is for the last', async () => {
  show({ list: card('UCa', 'list') + card('UCb', 'list') });
  button('UCa', 'archive').click();
  button('UCb', 'archive').click();
  await tick();
  expect(listed()).toEqual([]);
  await undo();
  expect(listed()).toEqual(['UCb']);
});

test.each(['favorite', 'archive'])('a failed %s changes nothing and says so', async act => {
  show({ list: card('UCa', 'list') });
  fails = /api/;
  await click(button('UCa', act));
  expect(listed()).toEqual(['UCa']);
  expect(button('UCa', 'favorite').getAttribute('aria-pressed')).toBe('false');
  expect(button('UCa', 'archive').disabled).toBe(false);
  expect(notice()).toBe('No room');
  fails = null;
  calls = [];
  await click(button('UCa', act));
  expect(calls).toHaveLength(2);
});

test('a failed Undo can be tried again', async () => {
  show({ list: card('UCa', 'list') });
  await click(button('UCa', 'archive'));
  fails = /unhide/;
  await undo();
  expect(notice()).toBe('No roomUndo');
  fails = null;
  await undo();
  expect(listed()).toEqual(['UCa']);
});

test.each(['click', 'auxclick'])('opening an Explore card with a %s marks it', async type => {
  show({ top: card('UCa', 'explore') });
  $('.channel-name b').addEventListener(type, e => e.preventDefault());
  await click($('.channel-name b'), type);
  expect($('.channel-opened').hidden).toBe(false);
  expect(calls).toEqual([]);
});

test('Refresh asks for a different set', async () => {
  show({ top: '<button data-act="refresh"></button>' });
  await click($('[data-act="refresh"]'));
  expect(calls).toEqual([['/channels/explore/refresh', 'POST'], TOP]);
});

test('restoring reloads the Archived page', async () => {
  document.body.innerHTML = `${card('UCa', 'archived')}<div id="card-notice"></div>`;
  app = startChannels({ reload });
  await click(button('UCa', 'restore', 'archived'));
  expect(calls).toEqual([['/api/channel/unhide', url('UCa')]]);
  expect(reload).toHaveBeenCalled();
});

test('deleting waits for a yes', async () => {
  document.body.innerHTML = `${card('UCa', 'archived')}<div id="card-notice"></div>`;
  app = startChannels({ reload });
  await click(button('UCa', 'delete', 'archived'));
  expect(calls).toEqual([]);
  const { title, text, onConfirm } = window.confirmDelete.mock.calls[0][0];
  expect(title).toBe('Delete this channel permanently?');
  expect(text).toBe('Its saved videos stay in your library. If it’s still in your Firefox bookmarks, importing them again will bring it back.');
  onConfirm();
  await tick();
  expect(calls).toEqual([['/api/channel/delete', url('UCa')]]);
  expect(reload).toHaveBeenCalled();
});

test('a channel name is shown as text, never as HTML', async () => {
  show({ list: card('UCa', 'list', { name: '&lt;img src=x&gt;' }) });
  await click(button('UCa', 'archive'));
  expect(notice()).toBe('Archived <img src=x>Undo');
  expect($('#card-notice img')).toBeNull();
});

test('Not now asks for another, with nothing to undo', async () => {
  show({ top: card('UCa', 'explore') });
  $('[data-place="explore"]').insertAdjacentHTML('beforeend', '<button data-act="skip"></button>');
  await click(button('UCa', 'skip', 'explore'));
  expect(calls).toEqual([['/channels/UCa/explore/remove', 'POST'], TOP]);
  expect(notice()).toBe('');
});

test('the shelf stays closed, and where it was, after an action', async () => {
  const three = ['UCa', 'UCb', 'UCc'].map(id => card(id, 'explore')).join('');
  show({ top: three });
  const answer = global.fetch.getMockImplementation();
  global.fetch.mockImplementation(async (path, opts) => ({ ...await answer(path, opts), text: async () => shelf(three) }));
  await click($('.shelf-arrow--next'));
  await click($('.shelf-fold'));
  await click(button('UCa', 'archive', 'explore'));
  expect(shelfOpen()).toBe(false);
  await click($('.shelf-fold'));
  expect($('.shelf-place').textContent).toBe('2 of 3');
});
