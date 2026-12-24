const { startCardMenus } = require('../../webapp/static/card-menus.js');

const tick = async () => { for (let i = 0; i < 20; i++) await Promise.resolve(); };
const $ = s => document.querySelector(s);
const visible = id => document.getElementById(id).style.display === 'block';
const pills = (...names) => names.length ? `<div class="video-tags" data-video-id="v1">${names.map(n =>
  `<a class="tag-pill" data-tag-name="${n}">${n}</a>`).join('')}</div>` : '';
const card = (inner, extra = '') => `<div class="video-card" data-video-id="v1"><div class="video-info">${inner}${extra}</div></div>`;
const MENUS = `
  <div id="tag-pill-menu"><p class="context-menu-note"></p><button id="tag-pill-remove"></button><button id="tag-pill-open"></button></div>
  <div id="video-card-menu"><button id="video-card-hide"></button><button id="video-card-add-tag"></button><div id="video-card-put-back"></div></div>
  <div id="video-card-add-tag-popover"><div class="tag-picker-slot"></div><div class="context-menu-note"></div></div>
  <div id="card-notice"></div>`;

let menus, calls, replies;
const fire = async (el, type, opts) => {
  el.dispatchEvent(new MouseEvent(type, { bubbles: true, cancelable: true, ...opts }));
  await tick();
};
const type = async value => {
  const input = $('.tag-picker input');
  input.value = value;
  input.dispatchEvent(new Event('input', { bubbles: true }));
  await tick();
};
const options = () => [...document.querySelectorAll('.tag-picker li')].map(l => l.textContent.trim());
const posts = () => calls.filter(c => c.body).map(c => [c.path, c.body]);

beforeEach(() => {
  document.body.innerHTML = card(pills('music')) + card(pills('music')) + MENUS;
  calls = [];
  replies = {
    '/videos/v1/tags': { shown: [{ id: 1, name: 'music', via: ['guitar', 'riffs', 'solo'], by_hand: false }], removed: [] },
    '/videos/v1/tags/add': { pills: pills('food', 'music') },
    '/videos/v1/tags/remove': { pills: '' },
    '/tags/preview': { videos: 0, taken_from: null, existing_tag_id: null },
    '/videos/v1/hide': {},
  };
  global.CSS = { escape: s => s };
  global.fetch = jest.fn(async (path, opts = {}) => {
    calls.push({ path, body: opts.body && JSON.parse(opts.body) });
    const value = replies[path.split('?')[0]];
    return value instanceof Error ? { ok: false, status: 409, json: async () => ({ error: value.message }) }
      : { ok: true, status: 200, json: async () => value };
  });
  menus = startCardMenus(['food', 'music']);
});
afterEach(() => menus.stop());

test.each([
  [['guitar'], false, 'Has YouTube tag “guitar”'],
  [['guitar', 'riffs', 'solo'], false, 'Has YouTube tag “guitar” and 2 more'],
  [[], true, 'Added by you'],
  [['guitar'], true, 'Has YouTube tag “guitar”'],
])('a pill says why it is there: %j, by hand %s', async (via, byHand, text) => {
  replies['/videos/v1/tags'].shown = [{ id: 1, name: 'music', via, by_hand: byHand }];
  await fire($('.tag-pill'), 'contextmenu');
  expect(visible('tag-pill-menu')).toBe(true);
  expect($('#tag-pill-menu .context-menu-note').textContent).toBe(text);
});

test('removing updates every copy of the card', async () => {
  await fire($('.tag-pill'), 'contextmenu');
  await fire($('#tag-pill-remove'), 'click');
  expect(posts()).toEqual([['/videos/v1/tags/remove', { tag_id: 1 }]]);
  expect(document.querySelectorAll('.tag-pill')).toHaveLength(0);
  expect(visible('tag-pill-menu')).toBe(false);
});

test('open Tag', async () => {
  startCardMenus.visit = jest.fn();
  await fire($('.tag-pill'), 'contextmenu');
  await fire($('#tag-pill-open'), 'click');
  expect(startCardMenus.visit).toHaveBeenCalledWith('/tags?tag=1');
});

test('put back', async () => {
  replies['/videos/v1/tags'].removed = [{ id: 2, name: '<i>food</i>' }];
  await fire($('.video-card'), 'contextmenu');
  const button = $('[data-put-back]');
  expect(button.textContent).toBe('Put back <i>food</i>');
  await fire(button, 'click');
  expect(posts()).toEqual([['/videos/v1/tags/add', { name: '<i>food</i>' }]]);
  expect(document.querySelectorAll('.tag-pill')).toHaveLength(4);
});

describe('add tag', () => {
  beforeEach(async () => {
    await fire($('.video-card'), 'contextmenu');
    await fire($('#video-card-add-tag'), 'click');
  });

  test('typing finds Tags and Enter picks one', async () => {
    expect(visible('video-card-add-tag-popover')).toBe(true);
    await type('fo');
    expect(options()).toEqual(['food', 'Create new Tag “fo”']);
    $('.tag-picker input').dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }));
    await tick();
    expect(posts()).toEqual([['/videos/v1/tags/add', { name: 'food' }]]);
    expect(document.querySelectorAll('.tag-pill')).toHaveLength(4);
  });

  test('a new name YouTube doesn’t use is created from its own row', async () => {
    await type('jazz');
    await fire($('.tag-picker li'), 'click');
    expect(posts()).toEqual([['/videos/v1/tags/add', { name: 'jazz', create: true }]]);
  });

  test('one YouTube does use warns first', async () => {
    replies['/tags/preview'] = { videos: 12, taken_from: 'music', existing_tag_id: null };
    await type('jazz');
    await fire($('.tag-picker li'), 'click');
    const note = $('#video-card-add-tag-popover .context-menu-note');
    expect(note.textContent).toContain('12 videos');
    expect(note.textContent).toContain('music');
    expect(posts()).toEqual([]);
    await fire(note.querySelector('button'), 'click');
    expect(posts()).toEqual([['/videos/v1/tags/add', { name: 'jazz', create: true, told: { videos: 12, taken_from: 'music' } }]]);
  });

  test('a new name is only offered later if it was really made', async () => {
    replies['/videos/v1/tags/add'] = new Error('no');
    await type('jazz');
    await fire($('.tag-picker li'), 'click');
    await fire($('.video-card'), 'contextmenu');
    await fire($('#video-card-add-tag'), 'click');
    await type('jazz');
    expect(options()).toEqual(['Create new Tag “jazz”']);
  });

  test('a refusal is explained', async () => {
    replies['/videos/v1/tags/add'] = new Error('Nope, <b>no</b>');
    await type('food');
    await fire($('.tag-picker li'), 'click');
    expect($('#card-notice').textContent).toBe('Nope, <b>no</b>');
  });

  test('Escape and clicking elsewhere close it', async () => {
    document.body.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
    expect(visible('video-card-add-tag-popover')).toBe(false);
    await fire($('.video-card'), 'contextmenu');
    await fire(document.body, 'click');
    expect(visible('video-card-menu')).toBe(false);
  });
});

test('on the Archived page pills go before the buttons, and there is no Archive', async () => {
  document.body.innerHTML = `<div class="hidden-videos-grid">${card('', '<div class="hidden-actions"></div>')}</div>${MENUS}`;
  menus.stop();
  menus = startCardMenus(['food']);
  await fire($('.video-card'), 'contextmenu');
  expect($('#video-card-hide').style.display).toBe('none');
  await fire($('#video-card-add-tag'), 'click');
  await type('food');
  await fire($('.tag-picker li'), 'click');
  expect($('.hidden-actions').previousElementSibling.className).toBe('video-tags');
});

test('archiving removes the card', async () => {
  await fire($('.video-card'), 'contextmenu');
  await fire($('#video-card-hide'), 'click');
  expect(document.querySelectorAll('.video-card')).toHaveLength(1);
});
