const { startRediscover } = require('../../webapp/static/rediscover.js');

const $ = s => document.querySelector(s);
const tick = async () => { for (let i = 0; i < 40; i++) await Promise.resolve(); };
const panel = (...names) => `<section class="shelf" id="rediscover-shelf" data-shelf="rediscover">
  <h2><button class="shelf-fold"></button></h2><span class="shelf-note"><button data-act="new-picks">x</button></span><span class="shelf-place"></span>
  <div class="shelf-body"><button class="shelf-arrow--back"></button><div class="shelf-track">${names.map(n => `<article class="card video-card">${n}</article>`).join('')}</div>
  <button class="shelf-arrow--next"></button><p class="shelf-empty" hidden></p></div></section>`;
const state = (active, search = '') => { $('#filter-state').textContent = JSON.stringify({ active, values: { search } }); };
let app, answer;

beforeEach(() => {
  localStorage.clear();
  document.body.innerHTML = `${panel('a', 'b', 'c')}<script type="application/json" id="filter-state"></script><div id="card-notice"></div>`;
  state(0);
  answer = { ok: true, text: async () => panel('d', 'e') };
  global.fetch = jest.fn(async () => answer);
  window.matchMedia = () => ({ matches: true });
  app = startRediscover();
});
afterEach(() => {
  app.stop();
  delete window.matchMedia;
});
const settled = () => document.body.dispatchEvent(new Event('htmx:afterSettle', { bubbles: true }));

test('new picks replace the set, from its start', async () => {
  $('.shelf-arrow--next').click();
  $('[data-act=new-picks]').click();
  await tick();
  expect(fetch).toHaveBeenCalledWith('/rediscover-shelf/refresh', { method: 'POST' });
  expect($('.shelf-track').textContent).toBe('de');
  expect($('.shelf-place').textContent).toBe('1 of 2');
  expect($('#card-notice').textContent).toBe('2 new picks');
  expect(document.activeElement).toBe($('[data-act=new-picks]'));
  $('.shelf-arrow--next').click();
  expect($('.shelf-place').textContent).toBe('2 of 2');
});

test('new picks that fail to come leave the set', async () => {
  answer = { ok: false };
  $('[data-act=new-picks]').click();
  await tick();
  expect($('.shelf-track').textContent).toBe('abc');
  expect($('#card-notice').textContent).toBe('Couldn’t get new picks. Try again.');
});

test('it closes while filters or a search are on', () => {
  const isOpen = () => !$('.shelf-body').hidden;
  state(1);
  settled();
  expect(isOpen()).toBe(false);
  state(0);
  settled();
  expect(isOpen()).toBe(true);
  state(0, 'guitar');
  settled();
  expect(isOpen()).toBe(false);
});

test('it follows a card that goes', () => {
  $('.video-card').remove();
  document.dispatchEvent(new Event('cards-changed'));
  expect($('.shelf-place').textContent).toBe('1 of 2');
});

test('while Airchivist is not running it says so', async () => {
  fetch.mockRejectedValue(new TypeError('Failed to fetch'));
  $('[data-act=new-picks]').click();
  await tick();
  expect($('.shelf-track').textContent).toBe('abc');
  expect($('#card-notice').textContent).toBe('Couldn’t reach Airchivist. Is it still running?');
});

test('with nothing to pick from it says so', async () => {
  answer = { ok: true, text: async () => panel() };
  $('[data-act=new-picks]').click();
  await tick();
  expect($('#card-notice').textContent).toBe('No other videos to pick from');
});
