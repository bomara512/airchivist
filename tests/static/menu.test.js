const { openMenu, closeMenu } = require('../../webapp/static/menu.js');

const $ = s => document.querySelector(s);
const key = name => document.activeElement.dispatchEvent(new KeyboardEvent('keydown', { key: name, bubbles: true, cancelable: true }));
const labels = () => [...document.querySelectorAll('[role=menuitem]')].map(el => el.textContent);
let acted;

function open(at) {
  openMenu($('#button'), [
    { label: 'Remove from favorites', icon: 'star', on: true, act: () => acted.push('favorite') },
    { label: '<b>Second</b>', act: () => acted.push('second') },
    'line',
    { label: 'Delete', danger: true, act: () => acted.push('delete') },
  ], at);
}
beforeEach(() => {
  acted = [];
  document.body.innerHTML = '<button id="button"></button><button id="other"></button>';
  open();
});
afterEach(() => closeMenu());

test('opens on its first item and says so', () => {
  expect($('[role=menu]')).not.toBeNull();
  expect($('#button').getAttribute('aria-expanded')).toBe('true');
  expect(labels()).toEqual(['Remove from favorites', '<b>Second</b>', 'Delete']);
  expect(document.activeElement.textContent).toBe('Remove from favorites');
  expect($('.menu-item--on').textContent).toBe('Remove from favorites');
  expect($('.menu-item--danger').textContent).toBe('Delete');
  expect(document.querySelectorAll('[role=separator]')).toHaveLength(1);
});

test('arrow keys, Home and End move, and wrap', () => {
  const at = () => document.activeElement.textContent;
  key('ArrowUp'); expect(at()).toBe('Delete');
  key('ArrowDown'); expect(at()).toBe('Remove from favorites');
  key('ArrowDown'); expect(at()).toBe('<b>Second</b>');
  key('End'); expect(at()).toBe('Delete');
  key('Home'); expect(at()).toBe('Remove from favorites');
});

test.each(['Escape', 'Tab'])('%s closes it and goes back to the button', name => {
  key(name);
  expect($('[role=menu]')).toBeNull();
  expect(document.activeElement.id).toBe('button');
  expect($('#button').getAttribute('aria-expanded')).toBe('false');
  expect(acted).toEqual([]);
});

test('a click elsewhere closes it, and the button itself closes rather than reopens', () => {
  $('#other').click();
  expect($('[role=menu]')).toBeNull();
  open();
  open();
  expect($('[role=menu]')).toBeNull();
});

test('choosing closes it first, with the keyboard back on the button', () => {
  document.querySelectorAll('[role=menuitem]')[1].click();
  expect(acted).toEqual(['second']);
  expect($('[role=menu]')).toBeNull();
  expect(document.activeElement.id).toBe('button');
});

test('stays inside the window', () => {
  closeMenu();
  Object.defineProperties(HTMLElement.prototype, {
    offsetWidth: { configurable: true, get: () => 200 }, offsetHeight: { configurable: true, get: () => 300 } });
  try {
    open({ x: window.innerWidth - 5, y: window.innerHeight - 5 });
    expect(parseFloat($('[role=menu]').style.left)).toBe(window.innerWidth - 208);
    expect(parseFloat($('[role=menu]').style.top)).toBe(window.innerHeight - 308);
  } finally {
    delete HTMLElement.prototype.offsetWidth;
    delete HTMLElement.prototype.offsetHeight;
  }
});
