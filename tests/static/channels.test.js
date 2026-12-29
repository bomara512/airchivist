const { startChannels } = require('../../webapp/static/channels.js');

const tick = async () => { for (let i = 0; i < 40; i++) await Promise.resolve(); };
const $ = s => document.querySelector(s);
const url = id => `https://www.youtube.com/channel/${id}`;
const card = (id, place, { on = false, name = id } = {}) => `
  <div class="channel-card" data-channel-id="${id}" data-channel-url="${url(id)}" data-name="${name}" data-place="${place}">
    <a href="#" class="channel-name" data-visit><b>${id}</b></a>
    ${place === 'archived' ? '<button data-act="restore"></button><button data-act="delete"></button>'
    : `<button data-act="star" aria-pressed="${on}" title="${on ? 'Unstar' : 'Star'}"></button><button data-act="archive"></button>`}
    ${place === 'explore' ? '<span class="channel-opened" hidden>Opened</span>' : ''}
  </div>`;
const shelf = cards => `<section class="shelf" id="explore-shelf"><div class="shelf-header"><h2>Explore</h2></div>
  <button class="carousel-arrow--prev"></button><div class="shelf-viewport"><div class="shelf-track">${cards}</div></div>
  <button class="carousel-arrow--next"></button></section>`;
const page = ({ search = false, top = '', list = '' }) => `
  <div id="channel-top"><h2 ${search ? 'data-search' : ''}></h2>${top && shelf(top)}</div>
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
});

const TOP = ['/channels?part=top', 'GET'];

test.each([
  ['star', '/api/channel/star/add', '/api/channel/star/remove', 'Starred UCb'],
  ['archive', '/api/channel/hide', '/api/channel/unhide', 'Archived UCb'],
])('%s takes the card out of the list, and Undo puts it back in place', async (act, path, opposite, said) => {
  show({ list: card('UCa', 'list') + card('UCb', 'list') + card('UCc', 'list') });
  await click(button('UCb', act));
  expect(calls).toEqual([[path, url('UCb')], TOP]);
  expect(listed()).toEqual(['UCa', 'UCc']);
  expect($('#fresh')).not.toBeNull();
  expect(notice()).toBe(`${said}Undo`);

  calls = [];
  await undo();
  expect(calls).toEqual([[opposite, url('UCb')], TOP]);
  expect(listed()).toEqual(['UCa', 'UCb', 'UCc']);
  expect(button('UCb', 'star').getAttribute('aria-pressed')).toBe('false');
  expect(button('UCb', 'archive').disabled).toBe(false);
  expect(notice()).toBe('');
});

test('acting on an Explore card also takes it out of the list', async () => {
  show({ top: card('UCa', 'explore'), list: card('UCa', 'list') + card('UCb', 'list') });
  await click(button('UCa', 'archive', 'explore'));
  expect(listed()).toEqual(['UCb']);
});

test('unstarring reloads everything, since the channel moves into the list', async () => {
  show({ top: card('UCa', 'starred', { on: true }) });
  await click(button('UCa', 'star', 'starred'));
  expect(calls).toEqual([['/api/channel/star/remove', url('UCa')]]);
  expect(htmx.ajax).toHaveBeenCalledWith('GET', '/', { target: '#channel-container' });
  expect(notice()).toBe('Unstarred UCaUndo');
});

test('undo after the list was replaced reloads everything', async () => {
  show({ list: card('UCa', 'list') });
  await click(button('UCa', 'star'));
  $('#channel-container').innerHTML = '<div id="channel-grid"></div>';
  await undo();
  expect(htmx.ajax).toHaveBeenCalledTimes(1);
});

test.each(['star', 'archive'])('undo of %s, after a search is cleared or made, redraws the list', async act => {
  for (const [before, after] of [[true, false], [false, true]]) {
    show({ search: before, list: card('UCa', 'list') });
    await click(button('UCa', act));
    const top = $('#channel-top'), container = $('#channel-container');
    top.innerHTML = `<h2 ${after ? 'data-search' : ''}></h2>`;
    container.innerHTML = `<div id="channel-grid">${after && act === 'star' ? card('UCa', 'list', { on: true }) : ''}</div>`;
    htmx.ajax.mockClear();
    await undo();
    if (after && act === 'star') expect(button('UCa', 'star').getAttribute('aria-pressed')).toBe('false');
    else expect(htmx.ajax).toHaveBeenCalledTimes(1);
    app.stop();
  }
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

test('two quick clicks on the star end where the last one asked', async () => {
  show({ list: card('UCa', 'list') });
  const star = button('UCa', 'star');
  star.click();
  expect(star.getAttribute('aria-pressed')).toBe('true');
  expect(star.title).toBe('Unstar');
  star.click();
  await tick();
  expect(calls.filter(c => c[1] !== 'GET').map(c => c[0])).toEqual(['/api/channel/star/add', '/api/channel/star/remove']);
  expect(star.getAttribute('aria-pressed')).toBe('false');
  expect(htmx.ajax).toHaveBeenCalledTimes(1);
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

test.each(['star', 'archive'])('a failed %s changes nothing and says so', async act => {
  show({ list: card('UCa', 'list') });
  fails = /api/;
  await click(button('UCa', act));
  expect(listed()).toEqual(['UCa']);
  expect(button('UCa', 'star').getAttribute('aria-pressed')).toBe('false');
  expect(button('UCa', 'archive').disabled).toBe(false);
  expect(notice()).toBe('No room');
  fails = null;
  await click(button('UCa', act));
  expect(listed()).toEqual([]);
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

test('in search results a star only changes the button', async () => {
  show({ search: true, list: card('UCa', 'list') });
  await click(button('UCa', 'star'));
  expect(listed()).toEqual(['UCa']);
  expect(button('UCa', 'star').getAttribute('aria-pressed')).toBe('true');
  expect(calls).toHaveLength(1);
  await undo();
  expect(button('UCa', 'star').getAttribute('aria-pressed')).toBe('false');
});

test.each(['click', 'auxclick'])('opening an Explore card with a %s marks it', async type => {
  show({ top: card('UCa', 'explore') });
  $('.channel-name b').addEventListener(type, e => e.preventDefault());
  await click($('.channel-name b'), type);
  expect($('.channel-opened').hidden).toBe(false);
  expect(calls).toEqual([]);
});

test('Refresh asks for a different six', async () => {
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

test('the shelf stays collapsed, and where it was, after an action', async () => {
  const three = ['UCa', 'UCb', 'UCc'].map(id => card(id, 'explore')).join('');
  show({ top: three });
  const answer = global.fetch.getMockImplementation();
  global.fetch.mockImplementation(async (path, opts) => ({ ...await answer(path, opts), text: async () => shelf(three) }));
  await click($('.carousel-arrow--next'));
  await click($('.shelf-header h2'));
  await click(button('UCa', 'archive', 'explore'));
  const row = () => [...document.querySelectorAll('.shelf-track > *')].map(c => c.dataset.channelId);
  expect(row()).toEqual(['UCc', 'UCa', 'UCb', 'UCc', 'UCa']);
  expect($('.shelf').classList.contains('collapsed')).toBe(true);
});
