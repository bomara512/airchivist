/* A menu that opens from a button, or where the pointer is. */
'use strict';

if (typeof module !== 'undefined') Object.assign(globalThis, require('./tag-shared.js'));

/* `body` and `hand` are filled in when the item is on. */
const MENU_ICONS = Object.fromEntries(Object.entries({
  star: '<path class="body" d="M12 3.2l2.7 5.6 6.1.8-4.5 4.2 1.1 6.1L12 17l-5.4 2.9 1.1-6.1L3.2 9.6l6.1-.8z"/>',
  clock: '<circle class="body" cx="12" cy="12" r="8.6"/><path class="hand" d="M12 7v5.2l3.4 2"/>',
  tag: '<path d="M4 4h7l9 9-7 7-9-9z"/><path d="M8 8h.01"/>',
  archive: '<path d="M4 8h16v11H4zM3 4h18v4H3zM10 12h4"/>',
  remove: '<path d="M6 6l12 12M18 6L6 18"/>',
  open: '<path d="M14 4h6v6M20 4l-9 9M18 14v6H4V6h6"/>',
  top: '<path d="M5 4h14M12 20V9M7 13l5-5 5 5"/>',
  up: '<path d="M12 19V5M6 11l6-6 6 6"/>',
  down: '<path d="M12 5v14M6 13l6 6 6-6"/>',
  pencil: '<path d="M4 20l1-4L16 5l3 3L8 19z"/>',
  merge: '<path d="M5 4v4c0 4 7 4 7 8v4M19 4v4c0 4-7 4-7 8M9 17l3 3 3-3"/>',
  folder: '<path d="M3 6h6l2 2h10v11H3z"/>',
  trash: '<path d="M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13"/>',
}).map(([name, paths]) => [name, new Html(`<svg viewBox="0 0 24 24" aria-hidden="true">${paths}</svg>`)]));

let openedMenu = null;  // { menu, anchor, closing }

/** Put a floating element at a point, or under a button and level with its right edge; above it
 * if there is no room below. Always inside the window. */
function placeFloating(el, anchor, at) {
  const box = anchor.getBoundingClientRect(), { offsetWidth: width, offsetHeight: height } = el;
  let x = at ? at.x : box.right - width, y = at ? at.y : box.bottom + 4;
  if (!at && y + height > window.innerHeight - 8 && box.top - height - 4 >= 8) y = box.top - height - 4;
  el.style.left = `${Math.max(8, Math.min(x, window.innerWidth - width - 8))}px`;
  el.style.top = `${Math.max(8, Math.min(y, window.innerHeight - height - 8))}px`;
}

function closeMenu(refocus = false) {
  if (!openedMenu) return;
  const { menu, anchor, closing } = openedMenu;
  openedMenu = null;
  closing.abort();
  menu.remove();
  anchor.setAttribute('aria-expanded', 'false');
  if (refocus) anchor.focus({ preventScroll: true });
}

/** `items` are { label, icon, on, danger, act } or 'line'. `anchor` is the button the keyboard
 * returns to; opening again from it closes the menu. `at` is where the pointer was, if not on it. */
function openMenu(anchor, items, at) {
  const again = openedMenu?.anchor === anchor && !at;
  closeMenu(again);
  if (again) return;
  const menu = document.createElement('div'), closing = new AbortController();
  menu.className = 'menu';
  menu.setAttribute('role', 'menu');
  menu.setAttribute('aria-label', anchor.getAttribute('aria-label') ?? '');
  menu.innerHTML = html`${items.map((item, i) => item === 'line' ? html`<div role="separator"></div>`
    : html`<button type="button" role="menuitem" tabindex="-1" data-i="${i}"
        class="menu-item${item.on ? ' menu-item--on' : ''}${item.danger ? ' menu-item--danger' : ''}">${
        item.icon ? MENU_ICONS[item.icon] : ''}<span>${item.label}</span></button>`)}`;
  document.body.append(menu);
  openedMenu = { menu, anchor, closing };
  anchor.setAttribute('aria-expanded', 'true');
  placeFloating(menu, anchor, at);

  const buttons = [...menu.querySelectorAll('[role=menuitem]')];
  buttons[0].focus({ preventScroll: true });
  menu.addEventListener('keydown', e => {
    const here = buttons.indexOf(document.activeElement);
    const to = { ArrowDown: here + 1, ArrowUp: here - 1, Home: 0, End: -1 }[e.key];
    if (to !== undefined) buttons.at(to % buttons.length).focus();
    else if (e.key === 'Escape' || e.key === 'Tab') closeMenu(true);
    else return;
    e.preventDefault();
    e.stopPropagation();
  });
  menu.addEventListener('click', e => {
    const button = e.target.closest('[role=menuitem]');
    if (!button) return;
    closeMenu(true);
    items[button.dataset.i].act();
  });
  // Listening on the way down, so that the click that opened the menu isn't heard here.
  const elsewhere = { capture: true, signal: closing.signal };
  for (const type of ['click', 'contextmenu']) {
    document.addEventListener(type, e => {
      if (!menu.contains(e.target) && !(type === 'click' && anchor.contains(e.target))) closeMenu();
    }, elsewhere);
  }
  document.addEventListener('scroll', e => { if (!menu.contains(e.target)) closeMenu(); }, elsewhere);
  window.addEventListener('resize', () => closeMenu(), { signal: closing.signal });
}

if (typeof module !== 'undefined') module.exports = { openMenu, closeMenu, placeFloating };
