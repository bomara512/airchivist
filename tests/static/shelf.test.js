const { startShelf } = require('../../webapp/static/shelf.js');

const $ = s => document.querySelector(s);
const row = () => [...document.querySelectorAll('.shelf-track > *')].map(c => c.textContent + (c.dataset.clone ? '*' : '')).join('');
const at = () => $('.shelf-track').style.transform;
const slide = () => $('.shelf-track').dispatchEvent(new Event('transitionend'));
let width, shelf;

function show(cards, state) {
  document.body.innerHTML = `<section class="shelf"><div class="shelf-header"><h2></h2></div><div class="shelf-body">
    <button class="carousel-arrow--prev"></button><div class="shelf-viewport"><div class="shelf-track"></div></div>
    <button class="carousel-arrow--next"></button></div></section>`;
  $('.shelf-track').innerHTML = [...cards].map(c => `<div>${c}</div>`).join('');
  Object.defineProperty($('.shelf-viewport'), 'offsetWidth', { get: () => width });
  shelf = startShelf($('.shelf'), state);
}

beforeEach(() => { jest.useFakeTimers(); width = 616; });
afterEach(() => { shelf.stop(); jest.useRealTimers(); });

test('scrolls forward and back, wrapping at either end', () => {
  show('ABC');  // 616px shows two cards, 300px each and 16px apart
  expect(row()).toBe('B*C*ABCA*B*');
  expect(at()).toBe('translateX(-632px)');
  $('.carousel-arrow--prev').click();
  expect(at()).toBe('translateX(-316px)');
  $('.carousel-arrow--prev').click();  // ignored while moving
  expect(at()).toBe('translateX(-316px)');
  slide();
  expect(at()).toBe('translateX(-1264px)');
  expect(shelf.state().first).toBe(2);
  $('.carousel-arrow--next').click();
  slide();
  expect(at()).toBe('translateX(-632px)');
});

test('has no arrows when every card fits, and gets them when narrowed', () => {
  show('AB');
  expect(row()).toBe('AB');
  expect($('.carousel-arrow--next').style.display).toBe('none');
  width = 400;
  window.dispatchEvent(new Event('resize'));
  jest.advanceTimersByTime(100);
  expect(row()).toBe('B*ABA*');
  expect($('.carousel-arrow--next').style.display).toBe('');
});

test('keeps its place when a card goes', () => {
  show('ABCD', { first: 3 });
  $('.shelf-track > :not([data-clone])').remove();
  shelf.redraw();
  expect(row()).toBe('C*D*BCDB*C*');
  expect(shelf.state().first).toBe(2);
});

test('collapses and opens from its label', () => {
  show('ABC', { collapsed: true });
  expect($('.shelf').classList.contains('collapsed')).toBe(true);
  $('.shelf-header h2').click();
  expect(shelf.state().collapsed).toBe(false);
});

test('an empty shelf shows its message and no arrows', () => {
  show('');
  $('.shelf-track').innerHTML = '<p class="empty-shelf">Nothing</p>';
  shelf.redraw();
  expect(row()).toBe('Nothing');
  expect($('.carousel-arrow--prev').style.display).toBe('none');
});
