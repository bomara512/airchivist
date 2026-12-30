const { startShelf } = require('../../webapp/static/shelf.js');

const $ = s => document.querySelector(s);
const cards = () => [...document.querySelectorAll('.shelf-track > div')];
const inView = () => cards().filter(c => !c.inert).map(c => c.textContent).join(' ');
const place = () => $('.shelf-place').textContent;
const next = () => $('.shelf-arrow--next').click();
const back = () => $('.shelf-arrow--back').click();
const isOpen = () => !$('.shelf-body').hidden;
const fold = () => $('.shelf-fold').click();
let width, shelf, slides, reduced;

const FOUR = 1060;  // four cards of 250 with 20 between them

function show(count, options, name = 'rediscover') {
  document.body.innerHTML = `<section class="shelf" data-shelf="${name}"><h2><button class="shelf-fold" aria-expanded="true">R</button></h2>
    <span class="shelf-note"></span><span class="shelf-place"></span>
    <div class="shelf-body"><button class="shelf-arrow--back"></button><div class="shelf-viewport"><div class="shelf-track">
    ${Array.from({ length: count }, (_, i) => `<div>${i + 1}</div>`).join('')}</div></div><button class="shelf-arrow--next"></button>
    <p class="shelf-empty" hidden>None</p></div></section>`;
  Object.defineProperty($('.shelf-track'), 'offsetWidth', { get: () => width });
  shelf = startShelf($('.shelf'), options);
}

beforeEach(() => {
  width = FOUR;
  reduced = false;
  slides = [];
  localStorage.clear();
  window.matchMedia = () => ({ matches: reduced });
  Element.prototype.animate = function (frames, options) {
    const slide = { frames, options, cancel: jest.fn(), onfinish: null };
    slides.push(slide);
    return slide;
  };
});
afterEach(() => {
  shelf.stop();
  delete Element.prototype.animate;
  delete window.matchMedia;
});

test('goes forward a set at a time, and round again', () => {
  show(20);
  expect(place()).toBe('1–4 of 20');
  const seen = [];
  for (let i = 0; i < 5; i++) {
    next();
    seen.push(place());
  }
  expect(seen).toEqual(['5–8 of 20', '9–12 of 20', '13–16 of 20', '17–20 of 20', '1–4 of 20']);
  back();
  expect(place()).toBe('17–20 of 20');
  back();
  expect(place()).toBe('13–16 of 20');
});

test('the last set is a full one', () => {
  show(11);
  const seen = [place()];
  for (let i = 0; i < 3; i++) {
    next();
    seen.push(place());
  }
  expect(seen).toEqual(['1–4 of 11', '5–8 of 11', '8–11 of 11', '1–4 of 11']);
});

test('only the cards in view can be reached', () => {
  show(11);
  expect(inView()).toBe('1 2 3 4');
  next();
  expect(inView()).toBe('5 6 7 8');
});

test('slides for a second, and three quick clicks move three sets', () => {
  show(20);
  next();
  next();
  next();
  expect(place()).toBe('13–16 of 20');
  expect(slides.map(s => s.options.duration)).toEqual([1000, 1000, 1000]);
  expect(slides[0].cancel).toHaveBeenCalled();
  expect(slides[2].cancel).not.toHaveBeenCalled();
  expect(cards()).toHaveLength(20);
});

/** Which columns the cards stand in while the last slide runs, and where it starts and ends. */
function columns() {
  const moved = cards().map((c, i) => i + Number(c.style.translate.match(/calc\((-?\d+)/)?.[1] ?? 0));
  const [from, to] = slides.at(-1).frames.map(f => -Number(f.transform.match(/calc\((-?\d+)/)[1]));
  return { moved, from, to };
}
test.each([[20, 4], [11, 3], [8, 2], [7, 2], [5, 2]])('%i cards leave no blank place and are shown once, going round', (count, clicks) => {
  show(count);
  for (let i = 0; i < clicks * 2 + 2; i++) {
    (i < clicks ? next : back)();
    const { moved, from, to } = columns();
    expect(new Set(moved).size).toBe(count);
    for (let c = Math.min(from, to); c < Math.max(from, to) + 4; c++) expect(moved).toContain(c);
    slides.at(-1).onfinish();
    expect(cards().every(c => !c.style.translate)).toBe(true);
  }
});

test('with reduced motion it changes without sliding', () => {
  reduced = true;
  show(20);
  next();
  expect(place()).toBe('5–8 of 20');
  expect(slides).toEqual([]);
});

test.each([[1400, 5], [2000, 6], [3000, 6], [600, 2], [200, 1]])('%i pixels show %i', (pixels, count) => {
  width = pixels;
  show(20);
  expect(place()).toBe(`1–${count} of 20`.replace('1–1 ', '1 '));
  expect($('.shelf').style.getPropertyValue('--shown')).toBe(String(count));
});

test('a narrower window shows fewer, from the same card', () => {
  show(20);
  next();
  width = 600;
  window.dispatchEvent(new Event('resize'));
  expect(place()).toBe('5–6 of 20');
});

test('no arrows when every card fits, and a sentence when there are none', () => {
  show(4);
  expect($('.shelf-arrow--next').hidden).toBe(true);
  expect(place()).toBe('');
  expect($('.shelf-empty').hidden).toBe(true);
  cards().forEach(c => c.remove());
  shelf.redraw();
  expect($('.shelf-empty').hidden).toBe(false);
});

test('when the last card in view goes, the set before shows', () => {
  width = 200;
  show(3);
  next();
  next();
  expect(inView()).toBe('3');
  cards()[2].remove();
  shelf.redraw();
  expect(inView()).toBe('2');
});

test('a card put back out of view is brought into it', () => {
  show(5);
  next();
  const card = cards()[4];
  card.remove();
  shelf.redraw();
  expect(inView()).toBe('1 2 3 4');
  $('.shelf-track').append(card);
  shelf.redraw();
  expect(inView()).toBe('2 3 4 5');
});

test('closing is remembered, for each shelf', () => {
  show(5);
  expect(isOpen()).toBe(true);
  fold();
  expect(isOpen()).toBe(false);
  expect($('.shelf-fold').getAttribute('aria-expanded')).toBe('false');
  shelf.stop();
  show(5);
  expect(isOpen()).toBe(false);
  shelf.stop();
  show(5, {}, 'explore');
  expect(isOpen()).toBe(true);
});

test('searching closes it until cleared, and a look meanwhile is not remembered', () => {
  show(5);
  shelf.searching(true);
  expect(isOpen()).toBe(false);
  fold();
  expect(isOpen()).toBe(true);
  shelf.searching(true);  // another answer to the same search
  expect(isOpen()).toBe(true);
  fold();
  shelf.searching(false);
  expect(isOpen()).toBe(true);

  fold();  // closed for good
  shelf.searching(true);
  fold();
  shelf.searching(false);
  expect(isOpen()).toBe(false);
});

test('a replacement starts as the last one was', () => {
  show(20, { searching: true });
  fold();
  next();
  const was = shelf.state();
  shelf.stop();
  show(20, was);
  expect(isOpen()).toBe(true);
  expect(place()).toBe('5–8 of 20');
});
