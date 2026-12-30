const { startTagPage } = require('../../webapp/static/tags.js');
const { closeMenu } = require('../../webapp/static/menu.js');
const { say } = require('../../webapp/static/notice.js');

const ODD = `100% "é" _a/b's <img src=x onerror=boom> 🍞?&#`;
const tick = async () => { for (let i = 0; i < 20; i++) await Promise.resolve(); };

let page, root, calls, replies;
const $ = s => document.querySelector(s);
const $$ = s => [...document.querySelectorAll(s)];
const rowNames = () => $$('.tag-row-name').map(e => e.textContent);
const row = name => $$('.tag-row').find(e => e.querySelector('.tag-row-name').textContent === name);
const tick0 = tick;
const button = (text, within = document) =>
  [...within.querySelectorAll('button')].find(b => b.textContent.replace(/\s+/g, ' ').trim().startsWith(text));
const menuItems = () => $$('[role=menuitem]');
const choose = async label => {
  await click($('.tag-pane [data-act=menu]'));
  await click(menuItems().find(i => i.textContent === label));
};
const posts = path => calls.filter(c => c.method === 'POST' && (!path || c.path === path));
const key = (k, target = document.body) =>
  target.dispatchEvent(new KeyboardEvent('keydown', { key: k, bubbles: true, cancelable: true }));
const click = async (el, opts = {}) => {
  el.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true, ...opts }));
  await tick();
};
const type = async (input, value) => {
  input.value = value;
  input.dispatchEvent(new Event('input', { bubbles: true }));
  jest.advanceTimersByTime(300);
  await tick();
};
const drag = async (from, to) => {
  const dataTransfer = { setData() {}, setDragImage() {}, effectAllowed: '' };
  const fire = (el, name) => {
    const e = new Event(name, { bubbles: true, cancelable: true });
    e.dataTransfer = dataTransfer;
    el.dispatchEvent(e);
    return e;
  };
  fire(from, 'dragstart');
  const over = to && fire(to, 'dragover');
  if (over && over.defaultPrevented) fire(to, 'drop');
  fire(from, 'dragend');
  await tick();
};

const yt = (name, videos = 2, suggestion = null) => ({ name, videos, suggestion, asked: !!suggestion });
const inc = (name, videos = 2, extra = {}) => ({ name, videos, own: false, also_in: [], ...extra });
const vid = (n, via, extra = {}) => ({ video_id: `v${n}`, title: `Video ${n}`, thumbnail_url: null, via, shown: true, edit: null, ...extra });
const toTag = { kind: 'tag', tag_id: 1, name: 'music' };

function makeData(over = {}) {
  return {
    ai: true,
    sidebar: {
      unsorted: 4, ignored: 1,
      groups: [{ id: 7, name: 'Hobbies', tags: [{ id: 1, name: 'music', videos: 5 }] }],
      ungrouped: [{ id: 2, name: 'food', videos: 3 }],
    },
    unsorted: [yt('riffs', 9, toTag), yt('chords', 5, toTag), yt('solo', 4), yt('live', 2)],
    ...over,
  };
}

const TAG = {
  id: 1, name: 'music', videos: 5, group_id: 7,
  edits: [{ video_id: 'v9', title: 'Odd one', kind: 'removed' }],
  counts: { included: 3, could: 2, excluded: 0, shared: 1 },
};
const INCLUDED = [inc('music', 1, { own: true }), inc('guitar', 8), inc('drums', 6, { also_in: ['food'] }), inc('bass', 3)];

/** Answer requests from `replies`: {path: value | Error | function(body, url)}. */
function reply(path, value) { replies[path] = value; }

function start(data = makeData(), url = '/tags') {
  if (page) page.stop();
  history.replaceState(null, '', url);
  document.body.innerHTML = `<b data-count="tags">0</b><div id="tag-page"></div><div id="card-notice" class="action-notice"></div>`;
  root = $('#tag-page');
  replies['/tags/data'] = replies['/tags/data'] || data;
  page = startTagPage(root, JSON.parse(JSON.stringify(data)));
  return tick();
}

beforeEach(() => {
  calls = [];
  replies = {
    '/tags/act': body => ({ names: body.names || [], tag_id: body.tag_id || null, undo: { for: body } }),
    '/tags/undo': {},
    '/tags/1/data': TAG,
    '/tags/2/data': { ...TAG, id: 2, name: 'food', edits: [], counts: { included: 0, could: 0, excluded: 0, shared: 0 } },
    '/tags/1/list': (_, url) => ({ included: INCLUDED, could: [inc('jazz'), inc('blues')], excluded: [] })[url.searchParams.get('view')],
    '/tags/2/list': [inc('food', 0, { own: true })],
    '/tags/ignored': [inc('vlog'), inc('hd')],
    '/tags/videos': (_, url) => url.searchParams.has('tag')
      ? [vid(1, ['guitar', 'bass']), vid(2, ['guitar']), vid(3, ['guitar', 'bass']), vid(4, [], { edit: 'added' })]
      : [{ video_id: 'v1', title: '<b>bold</b>', thumbnail_url: 'http://x/"t".jpg' }],
    '/tags/youtube': (_, url) => ({
      name: url.searchParams.get('name'), videos: 2, ignored: false, is_tag: false, included_by: [], related: ['tabs'],
      common_tags: [{ id: 1, name: 'music', videos: 2 }, { id: 2, name: 'food', videos: 1 }],
      included: true, excluded: false, effect: 2,
    }),
  };
  HTMLDialogElement.prototype.showModal = function () { this.open = true; };
  HTMLDialogElement.prototype.close = function () { this.open = false; this.dispatchEvent(new Event('close')); };
  Element.prototype.scrollIntoView = () => {};
  global.fetch = jest.fn(async (path, opts = {}) => {
    const url = new URL(path, 'http://localhost');
    const body = opts.body ? JSON.parse(opts.body) : undefined;
    calls.push({ path: url.pathname, url, method: opts.method || 'GET', body });
    let value = replies[url.pathname];
    if (typeof value === 'function') value = await value(body, url);
    if (value instanceof Error) {
      return { ok: false, status: value.status || 500, json: async () => ({ error: value.message, ...value.data }) };
    }
    if (value === undefined) throw new Error(`no reply for ${path}`);
    return { ok: true, status: 200, json: async () => JSON.parse(JSON.stringify(value)) };
  });
});

afterEach(() => { page.stop(); page = null; closeMenu(); say(''); });

const refusal = (message, status = 409, data = {}) => Object.assign(new Error(message), { status, data });

describe('unsorted', () => {
  beforeEach(() => start());

  test('opens on the first row, with its videos', () => {
    expect(rowNames()).toEqual(['riffs', 'chords', 'solo', 'live']);
    expect($('.tag-pane h2').textContent).toBe('riffs');
    expect($('.tag-video').textContent).toContain('<b>bold</b>');
  });

  test('loading the page asks the AI nothing', () => {
    expect(posts()).toEqual([]);
  });

  test('a row button accepts that row and leaves the open one', async () => {
    reply('/tags/data', makeData({ unsorted: makeData().unsorted.filter(r => r.name !== 'chords') }));
    await click(button('✓ music', row('chords')));
    expect(posts('/tags/act')[0].body).toMatchObject({ action: 'include', names: ['chords'], tag_id: 1 });
    expect(rowNames()).not.toContain('chords');
    expect($('.tag-pane h2').textContent).toBe('riffs');
  });

  test.each([
    ['new', { kind: 'new', tag_id: null, name: 'banjo' }, '✓ new: banjo', { action: 'new', names: ['riffs'], new_name: 'banjo' }],
    ['ignore', { kind: 'ignore', tag_id: null, name: null }, 'Ignore', { action: 'ignore', names: ['riffs'] }],
  ])('a suggestion of %s', async (_, suggestion, text, body) => {
    await start(makeData({ unsorted: [yt('riffs', 2, suggestion)] }));
    await click(button(text, row('riffs')));
    expect(posts('/tags/act')[0].body).toMatchObject(body);
  });

  test('Enter accepts and the next row opens', async () => {
    key('Enter'); await tick();
    expect(posts('/tags/act')[0].body.names).toEqual(['riffs']);
    expect($('.tag-pane h2').textContent).toBe('chords');
  });

  test('Enter before the server answers never acts twice on one row', async () => {
    let finish;
    const wait = new Promise(r => { finish = r; });
    reply('/tags/act', async body => { await wait; return { names: body.names, tag_id: 1, undo: {} }; });
    reply('/tags/data', makeData({ unsorted: [yt('live', 2)] }));
    for (let i = 0; i < 5; i++) { key('Enter'); await tick(); }
    finish(); await tick();
    expect(posts('/tags/act').map(c => c.body.names)).toEqual([['riffs'], ['chords']]);  // solo has no suggestion
  });

  test('Enter does nothing without a suggestion, but the numbers do', async () => {
    await click(row('solo').querySelector('.tag-row-name'));
    key('Enter'); await tick();
    expect(posts()).toEqual([]);
    key('2'); await tick();
    expect(posts('/tags/act')[0].body).toMatchObject({ action: 'include', names: ['solo'], tag_id: 2 });
  });

  test('I ignores, S skips to the end and saves nothing', async () => {
    key('s'); await tick();
    expect(rowNames()).toEqual(['chords', 'solo', 'live', 'riffs']);
    expect(posts()).toEqual([]);
    key('i'); await tick();
    expect(posts('/tags/act')[0].body).toMatchObject({ action: 'ignore', names: ['chords'] });
  });

  test('a skipped row stays last after an action refreshes the list', async () => {
    key('s'); await tick();
    reply('/tags/data', makeData({ unsorted: [yt('riffs', 9, toTag), yt('solo', 4), yt('live')] }));
    key('i'); await tick();
    expect(rowNames()).toEqual(['solo', 'live', 'riffs']);
  });

  test('no key acts while typing, with a dialog open, or with a modifier', async () => {
    for (const el of [$('.tag-search'), $('.tag-picker input')]) for (const k of ['i', 's', 'u', '1', 'Enter']) key(k, el);
    document.body.dispatchEvent(new KeyboardEvent('keydown', { key: 'i', metaKey: true, bubbles: true }));
    await tick();
    expect(posts()).toEqual([]);
    await click(button('+ New Tag'));
    key('i'); key('Enter'); await tick();
    expect(posts()).toEqual([]);
  });

  test('Enter on some other button only presses that button', async () => {
    key('Enter', $('[data-tag="2"]')); await tick();
    expect(posts()).toEqual([]);
  });

  test('the picker finds a Tag, and creating one takes an explicit choice', async () => {
    const input = $('.tag-picker input');
    await type(input, 'foo');
    expect($$('.tag-picker li').map(l => l.textContent.trim())).toEqual(['food', 'Create new Tag “foo”']);
    key('Enter', input); await tick();
    expect(posts('/tags/act')[0].body).toMatchObject({ action: 'include', names: ['riffs'], tag_id: 2 });
  });

  test('typing survives the videos arriving', async () => {
    let finish;
    reply('/tags/youtube', () => new Promise(r => { finish = () => r({ name: 'solo', videos: 1, related: [], common_tags: [], included_by: [] }); }));
    await click(row('solo').querySelector('.tag-row-name'));
    await type($('.tag-picker input'), 'mu');
    finish(); await tick();
    expect($('.tag-picker input').value).toBe('mu');
  });

  test('a late answer for another row is not shown', async () => {
    const waiting = {};
    reply('/tags/videos', (_, url) => new Promise(r => {
      const name = url.searchParams.get('name');
      waiting[name] = () => r([{ video_id: 'v', title: `on ${name}` }]);
    }));
    await click(row('solo').querySelector('.tag-row-name'));
    await click(row('live').querySelector('.tag-row-name'));
    waiting.live(); await tick(); waiting.solo(); await tick();
    expect($('.tag-video').textContent).toContain('on live');
  });

  test('nothing left', async () => {
    await start(makeData({ unsorted: [], sidebar: { unsorted: 0, ignored: 0, groups: [], ungrouped: [] } }));
    expect(root.textContent).toContain('Nothing to sort');
  });

  test('with nothing unsorted it opens on the first Tag', async () => {
    await start(makeData({ unsorted: [] }));
    expect($('.tag-pane h2').textContent).toBe('music');
  });
});

describe('undo and failure', () => {
  beforeEach(() => start());

  test('undo sends back what the action returned, once', async () => {
    key('Enter'); await tick();
    reply('/tags/data', makeData());
    key('u'); await tick();
    expect(posts('/tags/undo')[0].body).toMatchObject({ undo: { for: { action: 'include', names: ['riffs'], tag_id: 1 } } });
    expect(rowNames()).toContain('riffs');
    key('u'); await tick();
    expect(posts('/tags/undo')).toHaveLength(1);
  });

  test('undo pressed before the action has finished undoes that action', async () => {
    key('Enter'); key('u'); await tick();
    expect(posts().map(c => c.path)).toEqual(['/tags/act', '/tags/undo']);
  });

  test('a refused undo says why', async () => {
    key('Enter'); await tick();
    reply('/tags/undo', refusal("Can't undo that: it has changed since"));
    await click(button('Undo', $('.action-notice')));
    expect($('.action-notice').textContent).toContain('changed since');
  });

  test.each([
    ['refused', () => refusal('That Tag no longer exists'), 'That Tag no longer exists'],
    ['offline', () => () => { throw new TypeError('Failed to fetch'); }, 'Couldn’t reach Airchivist'],
  ])('when %s, the row comes back and it says so', async (_, make, text) => {
    reply('/tags/act', make());
    key('Enter'); await tick();
    expect(rowNames()).toEqual(['riffs', 'chords', 'solo', 'live']);
    expect($('.action-notice').textContent).toContain(text);
    expect(button('Undo', $('.action-notice'))).toBeUndefined();
  });
});

describe('selecting', () => {
  beforeEach(() => start(makeData(), '/tags?tag=1&view=included'));
  const box = name => row(name).querySelector('input');
  const bar = () => $('.tag-bulk').textContent.replace(/\s+/g, ' ').trim();

  test('the Tag’s own name can’t be selected or excluded', () => {
    expect(row('music').querySelector('input')).toBeNull();
    expect(row('music').textContent).toContain('always included');
  });

  test('a click beside the box ticks it, rather than opening the row', async () => {
    await click(row('guitar').querySelector('[data-hit]'));
    expect(row('guitar').querySelector('input').checked).toBe(true);
    expect($('.tag-pane h2').textContent).toBe('music');
    await click(row('guitar').querySelector('[data-hit]'));
    expect(row('guitar').querySelector('input').checked).toBe(false);
  });

  test('a shift-click selects the range between', async () => {
    await click(box('guitar'));
    await click(box('bass'), { shiftKey: true });
    expect(bar()).toMatch(/^3 selected/);
    await click(button('Exclude', $('.tag-bulk')));
    expect(posts('/tags/act')[0].body).toMatchObject({ action: 'exclude', names: ['guitar', 'drums', 'bass'], tag_id: 1 });
    expect(bar()).toBe('');
  });

  test('select all reaches rows that aren’t drawn', async () => {
    const many = Array.from({ length: 1500 }, (_, i) => inc(`yt ${i}`));
    reply('/tags/1/list', many);
    await start(makeData(), '/tags?tag=1');
    expect($$('.tag-row')).toHaveLength(80);
    await click($('.tag-all input'));
    expect(bar()).toMatch(/^1,500 selected/);
    await click(button('Ignore', $('.tag-bulk')));
    expect(posts('/tags/act')[0].body.names).toHaveLength(1500);
  });

  test('show all draws the rest', async () => {
    reply('/tags/1/list', Array.from({ length: 200 }, (_, i) => inc(`yt ${i}`)));
    await start(makeData(), '/tags?tag=1');
    await click(button('Show all 200'));
    expect($$('.tag-row')).toHaveLength(200);
  });

  test('a search keeps the selection; leaving the view clears it', async () => {
    await click(box('guitar'));
    reply('/tags/1/list', [inc('bass', 3)]);
    await type($('.tag-search'), 'bas');
    expect(rowNames()).toEqual(['bass']);
    expect(bar()).toMatch(/^1 selected/);
    await click(button('Could include'));
    expect(bar()).toBe('');
    expect($('.tag-search').value).toBe('');
  });

  test('acting on one row keeps the search, the selection and the scroll', async () => {
    await type($('.tag-search'), 'a');
    await click(box('bass'));
    const list = $('.tag-rows');
    list.scrollTop = 40;
    reply('/tags/1/list', INCLUDED.filter(r => r.name !== 'guitar'));
    await click(button('Exclude', row('guitar')));
    expect($('.tag-rows')).toBe(list);
    expect([list.scrollTop, $('.tag-search').value, bar().slice(0, 10), box('bass').checked]).toEqual([40, 'a', '1 selected', true]);
  });

  test('Escape clears the selection', async () => {
    await click(box('guitar'));
    key('Escape'); await tick();
    expect(bar()).toBe('');
  });

  test('in Unsorted a selection can be given a Tag, and the next row opens', async () => {
    await start();
    await click(box('riffs')); await click(box('chords'));
    key('Enter'); await tick();
    expect(posts()).toEqual([]);  // Enter is about the open row, which isn't what's selected
    await click(button('Add to Tag…', $('.tag-bulk')));
    await type($('dialog .tag-picker input'), 'food');
    await click($('dialog .tag-picker li'));
    expect(posts('/tags/act')[0].body).toMatchObject({ action: 'include', names: ['riffs', 'chords'], tag_id: 2 });
    expect($('.tag-pane h2').textContent).toBe('solo');
  });
});

describe('dragging', () => {
  beforeEach(() => start(makeData(), '/tags?tag=1'));

  test('a selected row brings the selection; another brings only itself', async () => {
    await click(row('guitar').querySelector('input'));
    await click(row('bass').querySelector('input'));
    await drag(row('drums'), $('[data-tag="2"]'));
    expect(posts('/tags/act')[0].body).toMatchObject({ action: 'include', names: ['drums'], tag_id: 2 });
    await start(makeData(), '/tags?tag=1');
    calls = [];
    await click(row('guitar').querySelector('input'));
    await click(row('bass').querySelector('input'));
    await drag(row('bass'), $('[data-tag="2"]'));
    expect(posts('/tags/act')[0].body.names).toEqual(['guitar', 'bass']);
  });

  test('onto a group heading offers a new Tag in it', async () => {
    reply('/tags/preview', { videos: 3, taken_from: 'food', existing_tag_id: null });
    await drag(row('guitar'), $('[data-group="7"] summary'));
    expect($('dialog').open).toBe(true);
    await type($('dialog input[name=name]'), 'strings');
    expect($('dialog').textContent).toContain('3 videos');
    expect($('dialog').textContent).toContain('food');
    await click(button('Create Tag', $('dialog')));
    expect(posts('/tags/act')[0].body).toMatchObject({ action: 'new', names: ['guitar'], new_name: 'strings', group_id: 7 });
    expect($('dialog').open).toBe(false);
  });

  test.each([['[data-group="7"] summary'], ['[data-tag="1"]']])('a Tag onto %s moves it to that group', async target => {
    await drag($('[data-tag="2"]'), $(target));
    expect(posts('/tags/act')[0].body).toMatchObject({ action: 'move', tag_id: 2, group_id: 7 });
  });

  test('onto nothing, or the Tag it is already in, does nothing', async () => {
    await drag(row('guitar'), $('.tag-pane'));
    await drag(row('guitar'), null);
    await drag(row('guitar'), $('[data-tag="1"]'));
    expect(posts()).toEqual([]);
    expect($$('.tag-drop')).toEqual([]);
  });

  test('the Tag’s own name can’t be dragged', () => {
    expect(row('music').draggable).toBeFalsy();
  });
});

describe('a Tag', () => {
  beforeEach(() => start(makeData(), '/tags?tag=1'));

  test('shows its views and counts', async () => {
    expect($$('.tag-views button').map(b => b.textContent.replace(/\s+/g, ' ').trim())).toEqual(
      ['Included 3', 'Could include 2', 'Excluded 0']);
    await click(button('Could include'));
    expect(rowNames()).toEqual(['jazz', 'blues']);
    expect(location.search).toBe('?tag=1&view=could');
    await click(button('Include', row('jazz')));
    expect(posts('/tags/act')[0].body).toMatchObject({ action: 'include', names: ['jazz'], tag_id: 1 });
  });

  test('something can be excluded from Could include too', async () => {
    await click(button('Could include'));
    await click(row('jazz').querySelector('input'));
    await click(button('Exclude', $('.tag-bulk')));
    expect(posts('/tags/act')[0].body).toMatchObject({ action: 'exclude', names: ['jazz'], tag_id: 1 });
  });

  test('searching every YouTube tag shows where each one is', async () => {
    await click(button('Could include'));
    reply('/tags/1/list', [
      { ...inc('a'), also_in: ['food'], ignored: false, is_tag: false, excluded: false },
      { ...inc('b'), ignored: true, is_tag: false, excluded: false },
      { ...inc('c'), ignored: false, is_tag: false, excluded: true },
      { ...inc('food'), ignored: false, is_tag: true, excluded: false }]);
    await type($('.tag-search'), 'x');
    expect(calls.at(-1).url.searchParams.get('search')).toBe('x');
    expect(row('a').textContent).toContain('in food');
    expect(row('b').textContent).toContain('Ignored');
    expect(row('c').textContent).toContain('Excluded');
    expect(row('food').querySelectorAll('input, .tag-row-act')).toHaveLength(0);
  });

  test('those in two Tags can be shown alone', async () => {
    expect(row('drums').textContent).toContain('also in food');
    await click(button('In two Tags 1'));
    expect(rowNames()).toEqual(['drums']);
    await start(makeData(), '/tags?tag=2');
    expect(button('In two Tags')).toBeUndefined();
  });

  test.each([
    [{ included: true, effect: 2 }, '2 videos will no longer have music', 'Exclude'],
    [{ included: true, effect: 0 }, 'no video loses music', 'Exclude'],
    [{ included: true, effect: 0, videos: 0 }, 'No video', 'Exclude'],
    [{ included: false, effect: 1 }, '1 more video will have music', 'Include'],
    [{ included: false, effect: 1, included_by: [{ id: 2, name: 'food' }] }, 'food will stop including it', 'Include'],
  ])('a YouTube tag shows what changing it does: %j', async (detail, text, action) => {
    reply('/tags/youtube', { name: 'guitar', videos: 2, related: [], common_tags: [], included_by: [], ...detail });
    await click(row('guitar').querySelector('.tag-row-name'));
    expect($('.tag-pane').textContent.replace(/\s+/g, ' ')).toContain(text);
    expect(button(action, $('.tag-pane'))).toBeTruthy();
    key('Escape'); await tick();
    expect($('.tag-pane h2').textContent).toBe('music');
  });

  test('what is done to a Tag is in one menu', async () => {
    const opener = $('.tag-pane [data-act=menu]');
    expect(opener.getAttribute('aria-label')).toBe('Actions for music');
    await click(opener);
    expect(menuItems().map(i => i.textContent)).toEqual(['Rename', 'Merge into…', 'Move to group…', 'Delete Tag']);
    key('u', menuItems()[0]); await tick();  // a shortcut of the page, which is not in use now
    expect(posts()).toEqual([]);
    key('Escape', menuItems()[0]);
    expect(document.activeElement).toBe(opener);
  });

  test('the menu keeps the keyboard when the page is drawn again', async () => {
    $('.tag-pane [data-act=menu]').focus();
    await click(button('Exclude', row('guitar')));
    $('.tag-pane [data-act=menu]').focus();
    key('u'); await tick();
    expect(document.activeElement).toBe($('.tag-pane [data-act=menu]'));
  });

  test('its group, and undoing a hand edit', async () => {
    expect($('.tag-tag-line').textContent).toBe('5 videos · Hobbies');
    await choose('Move to group…');
    const select = $('dialog select');
    expect(select.value).toBe('7');
    select.value = '';
    await click(button('Move', $('dialog')));
    expect($('dialog').open).toBe(false);
    expect(posts('/tags/act')[0].body).toMatchObject({ action: 'move', tag_id: 1, group_id: null });
    await click(button('Undo my edit'));
    expect(posts('/tags/act').at(-1).body).toEqual({ action: 'forget_edits', tag_id: 1, videos: ['v9'] });
  });

  test('rename follows the Tag to its new id', async () => {
    reply('/tags/preview', { videos: 0, taken_from: 'music', existing_tag_id: null, third_tag: null });
    reply('/tags/1/rename', { tag_id: 2 });
    await choose('Rename');
    await type($('dialog input[name=name]'), 'tunes');
    expect($('dialog').textContent).not.toContain('taken');
    await click(button('Rename', $('dialog')));
    expect(posts('/tags/1/rename')[0].body).toMatchObject({ name: 'tunes', take_name: false });
    expect(location.search).toBe('?tag=2');
  });

  test('renaming onto another Tag offers to merge', async () => {
    reply('/tags/preview', (_, url) => url.searchParams.has('merge')
      ? { videos: 6, third_tag: 'concerts' } : { videos: 0, taken_from: null, existing_tag_id: 2 });
    reply('/tags/1/merge', { tag_id: 2 });
    await choose('Rename');
    await type($('dialog input[name=name]'), 'food');
    await click(button('Merge into “food”', $('dialog')));
    expect($('dialog').textContent).toContain('6 videos');
    expect($('dialog').textContent).toContain('concerts');
    expect(posts()).toEqual([]);
    await click(button('Merge', $('dialog')));
    expect(posts('/tags/1/merge')[0].body).toEqual({ into: 2, take_name: true });
  });

  test('merge and delete ask first', async () => {
    reply('/tags/preview', { videos: 6, third_tag: null });
    await choose('Merge into…');
    await type($('dialog .tag-picker input'), 'm');
    expect($$('dialog .tag-picker li')).toHaveLength(0);  // not itself, and nothing to create
    await click(button('Cancel', $('dialog')));
    reply('/tags/1/delete', {});
    await choose('Delete Tag');
    expect($('dialog').textContent).toContain('5 videos');
    expect(posts()).toEqual([]);
    await click(button('Delete Tag', $('dialog')));
    expect(posts('/tags/1/delete')).toHaveLength(1);
    expect(location.search).toBe('');
  });

  test('a refusal stays in the dialog', async () => {
    reply('/tags/preview', { videos: 0, taken_from: null, existing_tag_id: null });
    reply('/tags/new', refusal("A Tag's name can't have a comma in it"));
    await click(button('+ New Tag'));
    await type($('dialog input[name=name]'), 'a, b');
    await click(button('Create Tag', $('dialog')));
    expect($('dialog').open).toBe(true);
    expect($('dialog [role=alert]').textContent).toContain('comma');
  });
});

describe('getting around', () => {
  test('the address follows, and Back returns', async () => {
    await start();
    await click($('[data-tag="1"]'));
    expect(location.search).toBe('?tag=1');
    history.replaceState(null, '', '/tags');
    window.dispatchEvent(new PopStateEvent('popstate')); await tick();
    expect(rowNames()).toContain('riffs');
  });

  test('a link to a Tag that is gone lands on Unsorted and says so', async () => {
    reply('/tags/99/data', refusal('That Tag no longer exists', 404));
    reply('/tags/99/list', refusal('That Tag no longer exists', 404));
    await start(makeData(), '/tags?tag=99');
    expect(rowNames()).toContain('riffs');
    expect($('.action-notice').textContent).toContain('no longer exists');
  });

  test('Ignored can be un-ignored', async () => {
    await start(makeData(), '/tags?box=ignored');
    await click(button('Un-ignore', row('vlog')));
    expect(posts('/tags/act')[0].body).toMatchObject({ action: 'unignore', names: ['vlog'] });
  });

  test('groups: new, rename, delete', async () => {
    await start();
    reply('/tags/groups', { group_id: 9 }); reply('/tags/groups/7/rename', {}); reply('/tags/groups/7/delete', {});
    await click(button('+ New group'));
    await type($('dialog input[name=name]'), 'Kitchen');
    await click(button('Create group', $('dialog')));
    expect(posts('/tags/groups')[0].body).toEqual({ name: 'Kitchen' });
    await click($('[data-group="7"] [data-act=group-menu]'));
    await type($('dialog input[name=name]'), 'Pastimes');
    await click(button('Rename', $('dialog')));
    expect(posts('/tags/groups/7/rename')[0].body).toEqual({ name: 'Pastimes' });
    await click($('[data-group="7"] [data-act=group-menu]'));
    await click(button('Delete group', $('dialog')));
    expect(posts('/tags/groups/7/delete')).toHaveLength(1);
  });

  test('a group folds and stays folded', async () => {
    await start();
    await click($('[data-group="7"] summary'));
    expect($('[data-group="7"]').open).toBe(false);
    key('i'); await tick();
    expect($('[data-group="7"]').open).toBe(false);
  });
});

describe('the AI', () => {
  test('is asked only by its buttons', async () => {
    await start();
    expect(button('Suggest again')).toBeUndefined();
    const done = makeData().unsorted.map(r => ({ ...r, asked: true }));
    reply('/tags/suggest', { asked: 2, unsorted: done });
    reply('/tags/data', makeData({ unsorted: done }));
    await click(button('Suggest Tags'));
    expect(posts('/tags/suggest')[0].body).toEqual({ retry_none: false });
    await click(button('Suggest again'));
    expect(posts('/tags/suggest')[1].body).toEqual({ retry_none: true });
    reply('/tags/groups/suggest', { moved: 1, undo: { moves: [] } });
    await click(button('Suggest groups'));
    expect(posts('/tags/groups/suggest')).toHaveLength(1);
    expect($('.action-notice').textContent).toContain('1 Tag');
  });

  test('can’t be asked twice at once, and a failure is explained', async () => {
    await start();
    let fail;
    reply('/tags/suggest', () => new Promise(r => { fail = () => r(refusal('Couldn’t reach the AI', 502)); }));
    await click(button('Suggest Tags'));
    expect(button('Asking').disabled).toBe(true);
    fail(); await tick();
    expect($('.action-notice').textContent).toContain('reach the AI');
    expect(button('Suggest Tags').disabled).toBe(false);
  });

  test('without a key there is a note and no button', async () => {
    await start(makeData({ ai: false }));
    expect(button('Suggest')).toBeUndefined();
    expect($('.tag-list').textContent).toContain('README');
  });
});

describe('the videos of a Tag', () => {
  const videos = () => $$('.tag-video');
  const why = i => videos()[i].querySelector('.tag-note').textContent;
  const bar = () => $('.tag-video-bar').textContent.replace(/\s+/g, ' ').trim();
  const tick = (i, opts) => click(videos()[i], opts);
  beforeEach(() => start(makeData(), '/tags?tag=1'));

  test('all are listed, each with its reason', () => {
    expect($('.tag-pane-videos h3').textContent).toBe('4 videos with this Tag');
    expect([why(0), why(3)]).toEqual(['has guitar, bass', 'added by you']);
  });

  test('more than fit are drawn on request, and Select all covers them', async () => {
    reply('/tags/videos', Array.from({ length: 200 }, (_, i) => vid(i, ['a', 'b', 'c', 'd', 'e'])));
    await start(makeData(), '/tags?tag=1');
    expect(videos()).toHaveLength(60);
    expect(why(0)).toBe('has a, b, c and 2 more');
    await click($('.tag-pane-videos .tag-all-videos input'));
    expect(bar()).toMatch(/^200 selected/);
    await click(button('Show all 200', $('.tag-pane')));
    expect(videos()).toHaveLength(200);
    expect(videos()[199].querySelector('input').checked).toBe(true);
  });

  test('ticked videos lose the Tag and nothing else, with undo', async () => {
    await tick(0);
    await tick(2, { shiftKey: true });
    expect(bar()).toMatch(/^3 selected/);
    reply('/tags/act', { names: [], changed: 3, tag_id: 1, undo: { edits: 1 } });
    await click(button('Remove music', $('.tag-video-bar')));
    expect(posts('/tags/act')[0].body).toEqual({ action: 'remove_from_videos', tag_id: 1, videos: ['v1', 'v2', 'v3'] });
    expect($('.action-notice').textContent).toContain('Removed music from 3 videos');
    expect(bar()).toBe('');
    key('u'); await tick0();
    expect(posts('/tags/undo')[0].body).toEqual({ undo: { edits: 1 } });
  });

  test('under a YouTube tag, removed ones stay listed and can be put back', async () => {
    reply('/tags/videos', [vid(1, ['guitar']), vid(2, ['guitar'], { shown: false, edit: 'removed' })]);
    await click(row('guitar').querySelector('.tag-row-name'));
    expect(why(1)).toBe('removed by you');
    await tick(1);
    expect(button('Remove music', $('.tag-video-bar'))).toBeUndefined();
    await click(button('Put back', $('.tag-video-bar')));
    expect(posts('/tags/act')[0].body).toEqual({ action: 'put_back_on_videos', tag_id: 1, videos: ['v2'] });
  });

  test('the effect of excluding is explained', async () => {
    reply('/tags/youtube', { name: 'guitar', videos: 4, related: [], common_tags: [], included_by: [], included: true, effect: 1 });
    reply('/tags/videos', [vid(1, ['guitar', 'bass']), vid(2, ['guitar']), vid(3, ['guitar', 'bass']), vid(4, ['guitar'], { shown: false, edit: 'removed' })]);
    await click(row('guitar').querySelector('.tag-row-name'));
    expect($('.tag-effect').textContent).toBe('If you exclude it, 1 video will no longer have music. 2 other videos will keep it, because they also have “bass”.');
  });

  test('ticks survive a reload, go on leaving, and Escape clears them', async () => {
    await tick(0);
    await click(button('Exclude', row('bass')));
    expect(bar()).toMatch(/^1 selected/);
    key('Escape'); await tick0();
    expect(bar()).toBe('');
    await tick(0);
    await click(row('guitar').querySelector('.tag-row-name'));
    expect(bar()).toBe('');
  });

  test.each([
    [[vid(1, ['guitar', 'bass']), vid(2, ['guitar'], { edit: 'added' })], 0,
      'If you exclude it, no video loses music. 1 video will keep it, because it also has “bass”. 1 video will keep it because you added it by hand.'],
    [[vid(1, ['guitar', 'bass', 'drums']), vid(2, ['guitar'])], 1,
      'If you exclude it, 1 video will no longer have music. 1 other video will keep it, because it also has “bass” and “drums”.'],
    [[vid(1, ['guitar', 'bass']), vid(2, ['guitar', 'drums']), vid(3, ['guitar', 'oud'])], 0,
      'If you exclude it, no video loses music. 3 videos will keep it, because each also has at least one of “bass”, “drums”, “oud”.'],
    [[vid(1, ['guitar'], { edit: 'added' }), vid(2, ['guitar'], { edit: 'added' })], 0,
      'If you exclude it, no video loses music. 2 videos will keep it because you added it by hand.'],
  ])('the effect is true for mixed videos %#', async (list, effect, says) => {
    reply('/tags/youtube', { name: 'guitar', videos: list.length, related: [], common_tags: [], included_by: [], included: true, effect });
    reply('/tags/videos', list);
    await click(row('guitar').querySelector('.tag-row-name'));
    expect($('.tag-effect').textContent).toBe(says);
  });

  test('they are back after leaving a YouTube tag', async () => {
    await click(row('guitar').querySelector('.tag-row-name'));
    await click(button('← music'));
    expect(videos()).toHaveLength(4);
    await click(row('guitar').querySelector('.tag-row-name'));
    key('Escape'); await tick0();
    expect(videos()).toHaveLength(4);
  });

  test('U after Undo my edit takes back that, not something older', async () => {
    await click(button('Exclude', row('bass')));
    reply('/tags/act', { names: [], changed: 1, undo: { edit: 9 } });
    await click(button('Undo my edit'));
    key('u'); await tick0();
    expect(posts('/tags/undo')[0].body).toEqual({ undo: { edit: 9 } });
  });

  test('U after making a group doesn’t reach past it', async () => {
    await click(button('Exclude', row('bass')));
    reply('/tags/groups', { group_id: 9 });
    await click(button('+ New group'));
    await type($('dialog input[name=name]'), 'Kitchen');
    await click(button('Create group', $('dialog')));
    key('u'); await tick0();
    expect(posts('/tags/undo')).toEqual([]);
  });

  test('many hand edits are folded', async () => {
    reply('/tags/1/data', { ...TAG, edits: Array.from({ length: 40 }, (_, i) => ({ video_id: `e${i}`, title: `E${i}`, kind: 'removed' })) });
    await start(makeData(), '/tags?tag=1');
    expect($$('.tag-edits li')).toHaveLength(5);
    await click(button('Show all 40', $('.tag-pane')));
    expect($$('.tag-edits li')).toHaveLength(40);
  });

  test('the notice names the Tag acted on, wherever the user has gone since', async () => {
    let finish;
    reply('/tags/act', () => new Promise(r => { finish = () => r({ names: [], changed: 1, undo: {} }); }));
    await tick(0);
    await click(button('Remove music', $('.tag-video-bar')));
    await click($('[data-tag="2"]'));
    finish(); await tick0();
    expect($('.action-notice').textContent).toContain('Removed music from 1 video');
  });

  test('without a Tag open there is nothing to tick', async () => {
    await start();
    expect($$('.tag-pane-videos input')).toHaveLength(0);
  });
});

describe('excluding and ignoring', () => {
  const seenOut = { in: [], ignored: false };
  beforeEach(() => start(makeData(), '/tags?tag=1'));
  const both = async () => {
    await click(row('guitar').querySelector('input'));
    await click(row('bass').querySelector('input'));
  };

  test('says what is back in Unsorted, and one Undo reverses ignoring those too', async () => {
    reply('/tags/act', body => ({
      names: body.names, tag_id: 1, unsorted: body.action === 'exclude' ? ['guitar'] : undefined,
      undo: body.action === 'exclude' ? { before: { guitar: 1, bass: 1 }, after: { guitar: 2, bass: 2 } }
        : { before: { guitar: 2 }, after: { guitar: 3 } },
    }));
    await both();
    await click(button('Exclude', $('.tag-bulk')));
    expect($('.action-notice').textContent).toContain('“guitar” is back in Unsorted');
    await click(button('Ignore it too'));
    expect(posts('/tags/act')[1].body).toEqual({ action: 'ignore', names: ['guitar'], seen: { guitar: seenOut } });
    expect($('.action-notice').textContent).toContain('excludes “guitar” and “bass”. “guitar” is ignored.');
    key('u'); await tick0();
    expect(posts('/tags/undo')[0].body.undo).toEqual({ before: { guitar: 1, bass: 1 }, after: { guitar: 3, bass: 2 } });
  });

  test('nothing is offered when another Tag still has it', async () => {
    reply('/tags/act', body => ({ names: body.names, tag_id: 1, unsorted: [], undo: {} }));
    await click(button('Exclude', row('drums')));
    expect(button('Ignore', $('.action-notice'))).toBeUndefined();
  });

  test('ignoring what another Tag includes asks first', async () => {
    await click(row('drums').querySelector('input'));
    await both();
    await click(button('Ignore', $('.tag-bulk')));
    expect(posts()).toEqual([]);
    expect($('dialog').textContent).toContain('“drums” is also included by food');
    await click(button('Ignore', $('dialog')));
    expect(posts('/tags/act')[0].body.names).toEqual(['drums', 'guitar', 'bass']);
  });

  test('otherwise it doesn’t ask', async () => {
    await both();
    await click(button('Ignore', $('.tag-bulk')));
    expect(posts('/tags/act')).toHaveLength(1);
  });

  test('giving away what another Tag includes says where it came from', async () => {
    await start(makeData(), '/tags?tag=1&view=could');
    reply('/tags/1/list', [{ ...inc('a'), also_in: ['food'], ignored: false, is_tag: false, excluded: false }]);
    await type($('.tag-search'), 'a');
    await click(button('Include', row('a')));
    expect($('.action-notice').textContent).toContain('Moved “a” from food to music');
  });

  test('excluding what was never included says it is still in Unsorted', async () => {
    await start(makeData(), '/tags?tag=1&view=could');
    reply('/tags/act', body => ({ names: body.names, tag_id: 1, unsorted: body.names, undo: { before: {}, after: {} } }));
    await click(row('jazz').querySelector('input'));
    await click(button('Exclude', $('.tag-bulk')));
    expect($('.action-notice').textContent).toContain('“jazz” is still in Unsorted');
  });

  test('the undos are not merged if something else changed in between', async () => {
    reply('/tags/act', body => body.action === 'exclude'
      ? { names: body.names, unsorted: ['guitar'], undo: { before: { guitar: 1 }, after: { guitar: 2 } } }
      : { names: body.names, undo: { before: { guitar: 5 }, after: { guitar: 3 } } });
    await click(button('Exclude', row('guitar')));
    await click(button('Ignore it too'));
    key('u'); await tick0();
    expect(posts('/tags/undo')[0].body.undo).toEqual({ before: { guitar: 5 }, after: { guitar: 3 } });
  });

  test('a new Tag from what other Tags include says it is moved', async () => {
    reply('/tags/youtube', { name: 'drums', videos: 2, related: [], common_tags: [], included: true, effect: 1,
      included_by: [{ id: 1, name: 'music' }, { id: 2, name: 'food' }] });
    await click(row('drums').querySelector('.tag-row-name'));
    await click(button('Move to…', $('.tag-pane')));
    await type($('dialog .tag-picker input'), 'percussion');
    await click($('dialog .tag-picker li'));
    expect($('dialog').textContent).toContain('moved from music, food');
  });

  test('a Tag emptied by hand says so', async () => {
    reply('/tags/1/data', { ...TAG, videos: 0 });
    reply('/tags/videos', []);
    await start(makeData(), '/tags?tag=1');
    expect($('.tag-empty-why').textContent).toContain('You removed it from 1 video by hand');
    expect($('.tag-empty-why').textContent).not.toContain('None of');
  });

  test('an empty Tag explains itself', async () => {
    reply('/tags/1/data', { ...TAG, videos: 0, edits: [], counts: { included: 0, could: 2, excluded: 3, shared: 0 } });
    reply('/tags/videos', []);
    await start(makeData(), '/tags?tag=1');
    expect($('.tag-empty-why').textContent).toContain('No video has this Tag');
    await click(button('See what it could include'));
    expect(location.search).toBe('?tag=1&view=could');
    await start(makeData(), '/tags?tag=2');
    expect($('.tag-empty-why')).toBeNull();
  });
});

test.each([['/tags', 'riffs', 'Added “riffs” to food'], ['/tags?tag=1', 'guitar', 'Moved “guitar” from music to food']])(
  'dropping on a Tag from %s says what happened', async (url, name, says) => {
    await start(makeData(), url);
    await drag(row(name), $('[data-tag="2"]'));
    expect($('.action-notice').textContent).toContain(says);
  });

test('counts say what they count', async () => {
  await start();
  expect(row('riffs').querySelector('.tag-count').textContent).toBe('9 videos');
  expect($('[data-tag="1"]').title).toBe('5 videos');
});

test('the left menu’s count follows', async () => {
  await start();
  expect($('[data-count=tags]').textContent).toBe('2');
  const more = makeData();
  more.sidebar.ungrouped.push({ id: 3, name: 'travel', videos: 1 });
  reply('/tags/data', more);
  key('Enter'); await tick();
  expect($('[data-count=tags]').textContent).toBe('3');
});

describe('found in review', () => {
  const tell = facts => refusal('That name is already in use', 409, { tell: facts });

  test('the search box keeps its focus and text when the AI answers', async () => {
    await start();
    let answer;
    reply('/tags/suggest', () => new Promise(r => { answer = () => r({ asked: 1, unsorted: makeData().unsorted }); }));
    await click(button('Suggest Tags'));
    const box = $('.tag-search');
    box.focus();
    await type(box, 'ri');
    answer(); await tick();
    expect(document.activeElement).toBe(box);
    expect(box.value).toBe('ri');
  });

  test('accepting a new Tag that would change other videos asks first', async () => {
    await start(makeData({ unsorted: [yt('riffs', 9, { kind: 'new', tag_id: null, name: 'banjo' })] }));
    const facts = { videos: 20, taken_from: 'strings' };
    reply('/tags/act', body => body.told ? { names: body.names, tag_id: 5, undo: {} } : tell(facts));
    reply('/tags/preview', { ...facts, existing_tag_id: null });
    key('Enter'); await tick();
    expect($('dialog').open).toBe(true);
    expect($('dialog').textContent).toContain('20 videos');
    expect($('dialog').textContent).toContain('strings');
    await click(button('Create Tag', $('dialog')));
    expect(posts('/tags/act').at(-1).body).toMatchObject({ names: ['riffs'], new_name: 'banjo', told: facts });
  });

  test.each([['+ New Tag', 'Create Tag', '/tags/new', '/tags'], ['Rename', 'Rename', '/tags/1/rename', '/tags?tag=1']])(
    '%s: a name typed too fast to see its warning needs a second press', async (opener, ok, path, url) => {
      await start(makeData(), url);
      const facts = { videos: 20, taken_from: 'strings' };
      reply('/tags/preview', { ...facts, existing_tag_id: null, third_tag: null });
      reply(path, { tag_id: 2 });
      await (button(opener) ? click(button(opener)) : choose(opener));
      $('dialog input[name=name]').value = 'banjo';
      await click(button(ok, $('dialog')));
      expect(posts(path)).toEqual([]);
      expect($('dialog .tag-preview').textContent).toContain('strings');
      await click(button(ok, $('dialog')));
      expect(posts(path)[0].body).toMatchObject({ name: 'banjo', told: facts });
    });

  test('sorting goes on while the AI thinks about groups', async () => {
    await start();
    let answer;
    reply('/tags/groups/suggest', () => new Promise(r => { answer = () => r({ moved: 1, undo: { moves: [] } }); }));
    await click(button('Suggest groups'));
    key('Enter'); await tick();
    expect(posts('/tags/act')).toHaveLength(1);
    answer(); await tick();
    expect($('.action-notice').textContent).toContain('1 Tag');
  });

  test('leaving while something is unsaved warns', async () => {
    await start();
    const leave = () => { const e = new Event('beforeunload', { cancelable: true }); window.dispatchEvent(e); return e.defaultPrevented; };
    expect(leave()).toBe(false);
    let finish;
    reply('/tags/act', () => new Promise(r => { finish = () => r({ names: ['riffs'], undo: {} }); }));
    key('Enter'); await tick();
    expect(leave()).toBe(true);
    finish(); await tick();
    expect(leave()).toBe(false);
  });

  test('each action says what the page showed', async () => {
    await start();
    key('i'); await tick();
    expect(posts('/tags/act')[0].body.seen).toEqual({ riffs: { in: [], ignored: false } });
    await start(makeData(), '/tags?tag=1');
    calls = [];
    await click(button('Exclude', row('drums')));
    expect(posts('/tags/act')[0].body.seen).toEqual({ drums: { in: ['music', 'food'] } });
  });

  test('a held key acts once', async () => {
    await start();
    key('Enter');
    for (const k of ['Enter', 'i', 's', 'u']) {
      document.body.dispatchEvent(new KeyboardEvent('keydown', { key: k, repeat: true, bubbles: true, cancelable: true }));
    }
    await tick();
    expect(posts()).toHaveLength(1);
  });

  test('a failed action leaves the one before it undoable', async () => {
    await start();
    key('Enter'); await tick();
    reply('/tags/act', refusal('nope'));
    reply('/tags/data', makeData({ unsorted: [yt('chords', 5, toTag)] }));
    key('i'); await tick();
    key('u'); await tick();
    expect(posts('/tags/undo')[0].body.undo.for.names).toEqual(['riffs']);
  });

  test('two rows suggesting the same new Tag both end up in it', async () => {
    const banjo = { kind: 'new', tag_id: null, name: 'banjo' };
    await start(makeData({ unsorted: [yt('riffs', 9, banjo), yt('chords', 5, banjo)] }));
    let made = false;
    reply('/tags/act', body => {
      if (body.action === 'new' && made) return refusal('“banjo” is already a Tag', 409, { tag_id: 5 });
      made = true;
      return { names: body.names, tag_id: 5, undo: {} };
    });
    key('Enter'); key('Enter'); await tick();
    expect(posts('/tags/act').at(-1).body).toMatchObject({ action: 'include', names: ['chords'], tag_id: 5 });
  });

  test('the detail’s buttons work after a search has hidden its row', async () => {
    await start(makeData(), '/tags?tag=1');
    await click(row('guitar').querySelector('.tag-row-name'));
    reply('/tags/1/list', [inc('bass', 3)]);
    await type($('.tag-search'), 'bas');
    await click(button('Exclude from', $('.tag-pane')));
    expect(posts('/tags/act')[0].body).toMatchObject({ action: 'exclude', names: ['guitar'] });
  });

  test('undo after making a Tag doesn’t reach past it', async () => {
    await start();
    key('Enter'); await tick();
    reply('/tags/preview', { videos: 0, taken_from: null, existing_tag_id: null });
    reply('/tags/new', { tag_id: 2 });
    await click(button('+ New Tag'));
    await type($('dialog input[name=name]'), 'fresh');
    await click(button('Create Tag', $('dialog')));
    key('u'); await tick();
    expect(posts('/tags/undo')).toEqual([]);
  });

  test('an undo that couldn’t be sent can be tried again', async () => {
    await start();
    key('Enter'); await tick();
    reply('/tags/undo', () => { throw new TypeError('offline'); });
    key('u'); await tick();
    reply('/tags/undo', {});
    key('u'); await tick();
    expect(posts('/tags/undo')).toHaveLength(2);
    expect($('.action-notice').textContent).toBe('Undone');
  });

  test('a search with more matches than it lists says so', async () => {
    await start(makeData(), '/tags?tag=1&view=could');
    reply('/tags/1/list', Array.from({ length: 500 }, (_, i) => ({ ...inc(`yt ${i}`), ignored: false, is_tag: false, excluded: false })));
    await type($('.tag-search'), 'yt');
    expect($('.tag-all').textContent).toContain('first 500');
  });

  test('Tags on the left are links, which Firefox can drag by any part', async () => {
    await start();
    expect($('[data-tag="1"]').getAttribute('href')).toBe('/tags?tag=1');
  });
});

test('an odd name is text everywhere, and is sent exactly', async () => {
  await start(makeData({ unsorted: [yt(ODD, 3, { kind: 'new', tag_id: null, name: ODD })],
    sidebar: { ...makeData().sidebar, ungrouped: [{ id: 2, name: ODD, videos: 1 }] } }));
  expect($$('img[src=x]')).toEqual([]);
  expect($('.tag-pane h2').textContent).toBe(ODD);
  expect($('[data-tag="2"]').textContent).toContain(ODD);
  expect(calls.find(c => c.path === '/tags/youtube').url.searchParams.get('name')).toBe(ODD);
  await drag(row(ODD), $('[data-tag="2"]'));
  expect(posts('/tags/act')[0].body.names).toEqual([ODD]);
  expect($('.action-notice').textContent).toContain(ODD);
  expect($$('img[src=x]')).toEqual([]);
});
