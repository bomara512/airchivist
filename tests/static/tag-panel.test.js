const { startVideoCards } = require('../../webapp/static/video-cards.js');
const { say } = require('../../webapp/static/notice.js');
const { closeMenu } = require('../../webapp/static/menu.js');

const tick = async () => { for (let i = 0; i < 40; i++) await Promise.resolve(); };
const $ = s => document.querySelector(s);
const pills = (...names) => `<div class="video-tags">${names.map(n => `<a class="tag-pill">${n}</a>`).join('')}<button data-act="tags"></button></div>`;
const card = `<article class="card video-card" data-video-id="v1" data-title="My <i>video</i>" data-place="list">
  <button data-act="menu"></button>${pills('music')}</article>`;
let cards, calls, replies;
const type = async value => {
  const input = $('.tag-picker input');
  input.value = value;
  input.dispatchEvent(new Event('input', { bubbles: true }));
  await tick();
};
const press = async el => { el.click(); await tick(); };
const button = text => [...document.querySelectorAll('.tag-panel button')].find(b => b.textContent.trim() === text);
const options = () => [...document.querySelectorAll('.tag-picker li')].map(l => l.textContent.trim());
const posts = () => calls.filter(c => c.body).map(c => [c.path, c.body]);
const rows = () => [...document.querySelectorAll('.tag-panel li:not([role])')].map(l => l.textContent.replace(/\s+/g, ' ').trim());

beforeEach(async () => {
  document.body.innerHTML = `<main>${card}${card}</main><div id="card-notice"></div>`;
  calls = [];
  replies = {
    '/videos/v1/tags': { shown: [{ id: 1, name: 'music', via: ['guitar', 'riffs', 'solo'], by_hand: false }], removed: [] },
    '/videos/v1/tags/add': { pills: pills('food', 'music') },
    '/videos/v1/tags/remove': { pills: pills() },
    '/tags/preview': { videos: 0, taken_from: null, existing_tag_id: null },
  };
  global.CSS = { escape: s => s };
  global.fetch = jest.fn(async (path, opts = {}) => {
    calls.push({ path, body: opts.body && JSON.parse(opts.body) });
    const value = replies[path.split('?')[0]] ?? {};
    return value instanceof Error ? { ok: false, status: 409, json: async () => ({ error: value.message }) }
      : { ok: true, status: 200, json: async () => value };
  });
  cards = startVideoCards(['food', 'music']);
  await press($('[data-act=tags]'));
});
afterEach(() => { cards.stop(); closeMenu(); say(''); delete global.fetch; });

test('“+2” and Edit tags open the same panel, named after the video', async () => {
  expect($('.tag-panel').getAttribute('aria-label')).toBe('Tags on My <i>video</i>');
  document.body.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
  expect($('.tag-panel')).toBeNull();
  expect(document.activeElement).toBe($('[data-act=tags]'));
  await press($('[data-act=menu]'));
  await press([...document.querySelectorAll('[role=menuitem]')].find(i => i.textContent === 'Edit tags'));
  expect($('.tag-panel')).not.toBeNull();
  expect(document.activeElement).toBe($('.tag-picker input'));
});

test.each([
  [['guitar'], false, 'Has YouTube tag “guitar”'],
  [['guitar', 'riffs', 'solo'], false, 'Has YouTube tag “guitar” and 2 more'],
  [[], true, 'Added by you'],
])('says why a tag is there: %j, by hand %s', async (via, byHand, text) => {
  replies['/videos/v1/tags'].shown = [{ id: 1, name: 'music', via, by_hand: byHand }];
  document.body.click();
  await press($('[data-act=tags]'));
  expect(rows()).toEqual([`music ${text} Remove`]);
});

test('removing updates every copy of the card, and the panel stays', async () => {
  replies['/videos/v1/tags'] = { shown: [], removed: [{ id: 1, name: 'music' }] };
  await press(button('Remove'));
  expect(posts()).toEqual([['/videos/v1/tags/remove', { tag_id: 1 }]]);
  expect(document.querySelectorAll('.tag-pill')).toHaveLength(0);
  expect(rows()).toEqual(['music You removed it Put back']);
  await press(button('Put back'));
  expect(posts()[1]).toEqual(['/videos/v1/tags/add', { name: 'music' }]);
});

test('each of its tags filters the library, and a removed one doesn’t', async () => {
  replies['/videos/v1/tags'] = {
    shown: [{ id: 1, name: 'music', via: [], by_hand: true }, { id: 2, name: 'r&b / soul', via: [], by_hand: true }],
    removed: [{ id: 3, name: 'food' }],
  };
  document.body.click();
  await press($('[data-act=tags]'));
  expect([...document.querySelectorAll('.tag-panel a')].map(a => [a.textContent, a.getAttribute('href')]))
    .toEqual([['music', '/?tag=music'], ['r&b / soul', '/?tag=r%26b%20%2F%20soul']]);
});

test('typing finds tags, without the ones it has, and Enter picks one', async () => {
  await type('m');
  expect(options()).toEqual(['Create new Tag “m”']);
  await type('fo');
  expect(options()).toEqual(['food', 'Create new Tag “fo”']);
  $('.tag-picker input').dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }));
  await tick();
  expect(posts()).toEqual([['/videos/v1/tags/add', { name: 'food' }]]);
  expect(document.querySelectorAll('.tag-pill')).toHaveLength(4);
  expect($('.tag-panel')).not.toBeNull();
});

test('a new name YouTube doesn’t use is created at once, and offered later', async () => {
  await type('jazz');
  await press($('.tag-picker li'));
  expect(posts()).toEqual([['/videos/v1/tags/add', { name: 'jazz', create: true }]]);
  await type('jaz');
  expect(options()[0]).toBe('jazz');
});

test('one YouTube does use warns first', async () => {
  replies['/tags/preview'] = { videos: 12, taken_from: 'music', existing_tag_id: null };
  await type('jazz');
  await press($('.tag-picker li'));
  const note = $('.tag-panel-note');
  expect(note.textContent).toContain('12 videos');
  expect(note.textContent).toContain('music');
  expect(posts()).toEqual([]);
  await press(note.querySelector('button'));
  expect(posts()).toEqual([['/videos/v1/tags/add', { name: 'jazz', create: true, told: { videos: 12, taken_from: 'music' } }]]);
});

test('a refusal is explained, and the name isn’t offered later', async () => {
  replies['/videos/v1/tags/add'] = new Error('Nope, <b>no</b>');
  await type('jazz');
  await press($('.tag-picker li'));
  expect($('#card-notice').textContent).toBe('Nope, <b>no</b>');
  await type('jazz');
  expect(options()).toEqual(['Create new Tag “jazz”']);
});

test('a click elsewhere closes it', async () => {
  document.body.click();
  expect($('.tag-panel')).toBeNull();
});

test('while Airchivist is not running no empty panel is left', async () => {
  document.querySelectorAll('[data-act=tags]')[0].click();  // closes it
  fetch.mockRejectedValue(new TypeError('Failed to fetch'));
  await press($('[data-act=tags]'));
  expect($('.tag-panel')).toBe(null);
  expect($('#card-notice').textContent).toBe('Couldn’t reach Airchivist. Is it still running?');
});
