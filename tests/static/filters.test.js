const { startFilters } = require('../../webapp/static/filters.js');

const $ = s => document.querySelector(s);
const button = () => $('#filters-button');
const panel = () => $('#filter-panel');
let filters, submitted;

const state = (counts, active = 0, values = {}) => `<script type="application/json" id="filter-state">${JSON.stringify({ counts, active, values })}</script>`;
const labels = (...names) => names.map(n => `<button type="button" data-remove="${n}">${n} ✕</button>`).join('') + '<a href="/?sort=title" data-clear>Clear all</a>';

function show(first = state({})) {
  document.body.innerHTML = `<main tabindex="-1"><form id="filter-form">
    <input name="search">
    <button type="button" id="filters-button" aria-expanded="false">Filters</button>
    <div id="filter-panel" hidden>
      <select name="tag"><option value="">All tags</option><option value="guitar" data-label="guitar">guitar</option></select>
      <label><input type="radio" name="duration" value="" checked><span>Any</span></label>
      <label><input type="radio" name="duration" value="short"><span data-label="Under 5 minutes">Under 5 minutes</span></label>
    </div>
    <div id="filter-line">${labels('tag', 'duration')}</div>
    <select name="sort"><option value="newest">n</option><option value="title">t</option></select>
  </form><div id="video-container"></div><div id="state">${first}</div><button id="elsewhere">x</button></main>`;
  submitted = [];
  $('form').addEventListener('submit', e => {
    e.preventDefault();
    submitted.push(Object.fromEntries(new FormData(e.target)));
  });
  filters = startFilters();
}
/** What htmx does with an answer. */
function answer(newState, line = '') {
  $('#state').innerHTML = newState;
  $('#filter-line').innerHTML = line;
  $('#filter-state').dispatchEvent(new Event('htmx:afterSettle', { bubbles: true }));
}
const short = () => $('[name=duration][value=short]');

beforeEach(() => {
  global.htmx = { ajax: jest.fn() };
});
afterEach(() => {
  filters.stop();
  delete global.htmx;
});

test('the button opens and closes the panel', () => {
  show();
  button().click();
  expect(panel().hidden).toBe(false);
  expect(button().getAttribute('aria-expanded')).toBe('true');
  button().click();
  expect(panel().hidden).toBe(true);
  expect(button().getAttribute('aria-expanded')).toBe('false');
});

test('Escape closes the panel and returns to the button', () => {
  show();
  button().click();
  short().focus();
  short().dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
  expect(panel().hidden).toBe(true);
  expect(document.activeElement).toBe(button());
});

test('a click outside closes the panel, and one on something else keeps the focus there', () => {
  show();
  button().click();
  short().click();
  expect(panel().hidden).toBe(false);
  $('main').focus();
  $('main').click();
  expect(panel().hidden).toBe(true);
  expect(document.activeElement).toBe(button());

  button().click();
  $('#elsewhere').focus();
  $('#elsewhere').click();
  expect(panel().hidden).toBe(true);
  expect(document.activeElement).toBe($('#elsewhere'));
});

test('each choice says how many videos it would leave', () => {
  show(state({ duration: { short: 1234 }, tag: {} }));
  expect(short().parentElement.textContent).toBe('Under 5 minutes (1,234)');
  expect($('option[value=guitar]').textContent).toBe('guitar (0)');
  expect($('option[value=guitar]').disabled).toBe(true);
  expect($('option[value=""]').disabled).toBe(false);

  answer(state({ duration: {}, tag: { guitar: 2 } }, 2));
  expect(short().parentElement.textContent).toBe('Under 5 minutes (0)');
  expect(short().disabled).toBe(true);
  expect($('option[value=guitar]').textContent).toBe('guitar (2)');
  expect($('option[value=guitar]').disabled).toBe(false);
  expect(button().textContent).toBe('Filters (2)');
  answer(state({}));
  expect(button().textContent).toBe('Filters');
});

test('a choice that is on can be left on with no videos, and keeps the focus', () => {
  show(state({ duration: { short: 1 } }));
  button().click();
  short().focus();
  short().checked = true;
  answer(state({ duration: {} }, 1));
  expect(short().disabled).toBe(false);
  expect(document.activeElement).toBe(short());
});

test('the controls start as the list is, whatever the browser remembered', () => {
  show(state({}, 2, { search: 'solo', tag: 'gone tag', duration: 'short', sort: 'title' }));
  expect(Object.fromEntries(new FormData($('form')))).toEqual({ search: 'solo', tag: 'gone tag', duration: 'short', sort: 'title' });
});

test('an answer leaves alone what was typed or chosen since', () => {
  show();
  $('[name=search]').value = 'guitar so';
  answer(state({}, 0, { search: 'guitar', duration: '' }));
  expect($('[name=search]').value).toBe('guitar so');
});

test('removing a label clears its filter and goes to the next label', () => {
  show(state({}, 2, { tag: 'guitar', duration: 'short', sort: 'title' }));
  $('[data-remove=tag]').focus();
  $('[data-remove=tag]').click();
  expect(submitted).toEqual([{ search: '', tag: '', duration: 'short', sort: 'title' }]);
  answer(state({}, 1), labels('duration'));
  expect(document.activeElement).toBe($('[data-remove=duration]'));
  $('[data-remove=duration]').click();
  expect(submitted.at(-1).duration).toBe('');
  answer(state({}), '');
  expect(document.activeElement).toBe(button());
});

test('Clear all clears the search and the filters, and nothing else', () => {
  show(state({}, 2, { search: 'solo', tag: 'guitar', duration: 'short', sort: 'title' }));
  $('[data-clear]').click();
  expect(submitted).toEqual([{ search: '', tag: '', duration: '', sort: 'title' }]);
  answer(state({}), '');
  expect(document.activeElement).toBe(button());
});

test('Clear all in a new tab is an ordinary link', () => {
  show();
  $('main').addEventListener('click', e => e.preventDefault());
  $('[data-clear]').dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true, metaKey: true }));
  expect(submitted).toEqual([]);
});

test('the address leaves out what is not in use', () => {
  show();
  const parameters = { search: '', tag: 'guitar', duration: '', sort: 'newest', favorites: '1' };
  $('form').dispatchEvent(new CustomEvent('htmx:configRequest', { bubbles: true, detail: { parameters } }));
  expect(parameters).toEqual({ tag: 'guitar', favorites: '1' });
});

test('the counts follow a card that comes or goes', () => {
  show();
  document.dispatchEvent(new Event('cards-changed'));
  document.dispatchEvent(new Event('cards-changed'));
  jest.runOnlyPendingTimers();
  expect(htmx.ajax).toHaveBeenCalledTimes(1);
  const [method, path, { swap }] = htmx.ajax.mock.calls[0];
  expect([method, path, swap]).toEqual(['GET', '/?part=filters', 'none']);
});
