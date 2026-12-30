/* What video and channel cards share: the ••• menu, and leaving and returning to a list. */
'use strict';

if (typeof module !== 'undefined') Object.assign(globalThis, require('./menu.js'));

const menuButton = card => card?.querySelector('[data-act=menu]');
const focusOn = el => el?.focus({ preventScroll: true });
const cardsIn = list => [...list.children].filter(el => el.matches('.card'));

const cardsChanged = () => document.dispatchEvent(new Event('cards-changed'));

/** Take cards off the page. If the keyboard was on one, it goes to the card after the first. Returns
 * how to put them back, which says whether it could: the list may have been replaced since. */
function takeOut(cards) {
  const gone = cards.map(card => {
    const list = card.parentElement, siblings = cardsIn(list), i = siblings.indexOf(card);
    return { card, list, before: siblings[i - 1], after: siblings[i + 1] };
  });
  if (gone.length) {
    const siblings = cardsIn(gone[0].list), i = siblings.indexOf(cards[0]);
    const staying = card => !cards.includes(card);
    const next = siblings.slice(i).find(staying) ?? siblings.slice(0, i).findLast(staying);
    const hadKeyboard = cards.some(card => card.contains(document.activeElement));
    cards.forEach(card => card.remove());
    cardsChanged();  // first, because a shelf brings the next card into view, and only then can it have the focus
    if (hadKeyboard) focusOn(menuButton(next) ?? document.querySelector('main'));
  }
  return () => {
    let all = true;
    for (const { card, list, before, after } of gone.toReversed()) {
      const neighbor = after ?? before;
      if (!list.isConnected || (neighbor && neighbor.parentElement !== list)) all = false;
      else if (after) after.before(card);
      else if (before) before.after(card);
      else list.prepend(card);
    }
    cardsChanged();
    return all;
  };
}

/** Open a card's menu from its ••• button or a right-click, and run its other buttons, by `data-act`. */
function onCardButtons(selector, signal, itemsFor, others) {
  document.addEventListener('click', e => {
    const card = e.target.closest(selector), button = e.target.closest('button[data-act]');
    if (!card || !button) return;
    if (button.dataset.act === 'menu') openMenu(button, itemsFor(card));
    else others[button.dataset.act]?.(card, button);
  }, { signal });
  document.addEventListener('contextmenu', e => {
    const card = e.target.closest(selector);
    if (!card) return;
    e.preventDefault();
    openMenu(menuButton(card), itemsFor(card), { x: e.clientX, y: e.clientY });
  }, { signal });
}

if (typeof module !== 'undefined') module.exports = { menuButton, focusOn, cardsIn, cardsChanged, takeOut, onCardButtons };
