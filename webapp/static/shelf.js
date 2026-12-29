/* A shelf: a row of cards that collapses under its label and scrolls round and round. */
'use strict';

/** `first` is which card starts at the left. Returns the running shelf: call `redraw` after
 * its cards change, and `stop` before its element is replaced. */
function startShelf(shelf, { collapsed = shelf.classList.contains('collapsed'), first = 0 } = {}) {
  const GAP = 16; // matches 1rem gap in .shelf-track
  const listening = new AbortController();
  const track = shelf.querySelector('.shelf-track');
  const viewport = shelf.querySelector('.shelf-viewport');
  const prev = shelf.querySelector('.carousel-arrow--prev');
  const next = shelf.querySelector('.carousel-arrow--next');
  let resizeTimer, moving = null, cards = [], shown = 1, offset = 0;

  const scrolls = () => cards.length > shown;
  const cardWidth = () => (viewport.offsetWidth - (shown - 1) * GAP) / shown;

  function moveTo(animate) {
    track.style.transition = animate ? 'transform 0.35s ease' : 'none';
    track.style.transform = `translateX(${scrolls() ? -offset * (cardWidth() + GAP) : 0}px)`;
    if (!animate) track.offsetHeight; // force reflow to apply instantly
  }

  /** Lay out for the current width. Copies of the end cards on either side make the wrap seamless. */
  function redraw() {
    moving?.abort();
    moving = null;
    track.querySelectorAll('[data-clone]').forEach(c => c.remove());
    cards = [...track.children].filter(c => !c.classList.contains('empty-shelf'));
    const width = viewport.offsetWidth;
    shown = width >= 1200 ? 4 : width >= 900 ? 3 : width >= 600 ? 2 : 1;
    prev.style.display = next.style.display = scrolls() ? '' : 'none';
    if (scrolls()) {
      const copy = card => card.cloneNode(true);
      const before = cards.slice(-shown).map(copy), after = cards.slice(0, shown).map(copy);
      for (const c of [...before, ...after]) c.dataset.clone = '1';
      track.prepend(...before);
      track.append(...after);
      first = Math.min(first, cards.length - 1);
      offset = shown + first;
    }
    for (const c of track.children) {
      if (c.classList.contains('empty-shelf')) continue;
      c.style.width = `${cardWidth()}px`;
      c.style.flexShrink = '0';
    }
    moveTo(false);
  }

  function go(direction) {
    if (moving) return;
    moving = new AbortController();
    offset += direction;
    first = (offset - shown + cards.length) % cards.length;
    moveTo(true);
    track.addEventListener('transitionend', e => {
      if (e.target !== track) return; // a card's own hover effect
      moving.abort();
      moving = null;
      offset = shown + first;
      moveTo(false);
    }, { signal: moving.signal });
  }

  const on = (el, type, fn) => el.addEventListener(type, fn, { signal: listening.signal });
  on(prev, 'click', () => go(-1));
  on(next, 'click', () => go(1));
  on(shelf.querySelector('.shelf-header h2'), 'click', () => collapse(!shelf.classList.contains('collapsed')));
  on(window, 'resize', () => {
    clearTimeout(resizeTimer);
    resizeTimer = setTimeout(redraw, 100);
  });

  function collapse(value) {
    const opening = !value && shelf.classList.contains('collapsed');
    shelf.classList.toggle('collapsed', value);
    if (opening) redraw(); // it had no width while hidden
  }

  shelf.classList.toggle('collapsed', collapsed);
  redraw();
  return {
    collapse, redraw,
    state: () => ({ collapsed: shelf.classList.contains('collapsed'), first }),
    stop: () => { listening.abort(); moving?.abort(); clearTimeout(resizeTimer); },
  };
}

if (typeof module !== 'undefined') module.exports = { startShelf };
