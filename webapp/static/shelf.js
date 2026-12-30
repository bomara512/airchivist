/* A shelf: a row of cards behind a heading that opens and closes it. Its arrows slide a full set, round and round. */
'use strict';

/** Run the shelf in `element`, whose `data-shelf` names what the browser remembers about it.
 * Returns it: `redraw` after its cards change, `stop` before replacing it, and start the
 * replacement with its `state()`. */
function startShelf(element, { searching = 'searching' in element.dataset, first = 0, peek = false } = {}) {
  const MOST = 6, NARROWEST = 250, GAP = 20;  // as .video-grid, so that the cards line up
  const listening = new AbortController();
  const on = (el, type, fn) => el.addEventListener(type, fn, { signal: listening.signal });
  const find = name => element.querySelector(`.shelf-${name}`);
  const fold = find('fold'), body = find('body'), track = find('track'), arrows = [find('arrow--back'), find('arrow--next')];
  const key = `shelf-closed-${element.dataset.shelf}`;
  let cards = null, shown = 1, sliding = null;

  const last = () => Math.max(0, cards.length - shown);  // the first card of the last set
  const at = column => `translateX(calc(${-column} * (100% + var(--shelf-gap)) / var(--shown)))`;

  function draw() {
    track.style.transform = at(first);
    cards.forEach((card, i) => {
      card.inert = i < first || i >= first + shown;
      // The sets on either side come before they are asked for, so they don't slide in blank.
      const away = Math.min(Math.abs(i - first), cards.length - Math.abs(i - first));
      if (away < 2 * shown) card.querySelectorAll('img[loading]').forEach(img => { img.loading = 'eager'; });
    });
    const goes = last() > 0;
    for (const arrow of arrows) arrow.hidden = !goes;
    const to = first + shown;
    find('place').textContent = goes ? `${first + 1}${shown > 1 ? `–${to}` : ''} of ${cards.length}` : '';
    find('empty').hidden = cards.length > 0;
  }

  function redraw() {
    sliding?.();
    const before = cards;
    cards = [...track.children];
    const width = track.offsetWidth;
    if (width) shown = Math.min(MOST, Math.max(1, Math.floor((width + GAP) / (NARROWEST + GAP))));
    element.style.setProperty('--shown', shown);
    const back = before ? cards.findIndex(card => !before.includes(card)) : -1;  // by an Undo
    if (back >= first + shown) first = back - shown + 1;
    else if (back >= 0 && back < first) first = back;
    first = Math.min(first, last());
    draw();
  }

  function go(direction) {
    sliding?.();  // a quick second click moves on from where the first was going
    const from = first, end = last();
    first = direction > 0 ? (from >= end ? 0 : Math.min(end, from + shown)) : (from <= 0 ? end : Math.max(0, from - shown));
    let to = first;
    // Going round, the next set stands past the end for the slide. With too few cards for two
    // whole sets it would leave a gap where it came from, so then it slides back instead.
    if ((first - from) * direction < 0 && cards.length >= 2 * shown) {
      to = from + direction * shown;
      for (const card of cards.slice(first, first + shown)) {
        card.style.translate = `calc(${direction * cards.length} * (100% + var(--shelf-gap)))`;
      }
    }
    draw();
    const still = matchMedia('(prefers-reduced-motion: reduce)').matches;
    const slide = still ? null : track.animate([{ transform: at(from) }, { transform: at(to) }],
      { duration: 1000, easing: 'cubic-bezier(.3, 0, .15, 1)' });
    sliding = () => {
      sliding = null;
      slide?.cancel();
      for (const card of cards) card.style.translate = '';
    };
    if (slide) slide.onfinish = sliding;
    else sliding();
  }

  /** Open as remembered. While searching: closed, unless opened by hand since. */
  function showOpen() {
    const open = searching ? peek : localStorage.getItem(key) !== '1';
    const opening = open && body.hidden;
    body.hidden = find('note').hidden = find('place').hidden = !open;
    fold.setAttribute('aria-expanded', String(open));
    if (opening) redraw();  // it had no width while hidden
  }

  on(arrows[0], 'click', () => go(-1));
  on(arrows[1], 'click', () => go(1));
  on(window, 'resize', redraw);
  on(fold, 'click', () => {
    if (searching) peek = !peek;
    else if (body.hidden) localStorage.removeItem(key);
    else localStorage.setItem(key, '1');
    showOpen();
  });

  showOpen();
  redraw();
  return {
    redraw,
    searching(yes) {
      if (yes === searching) return;
      searching = yes;
      peek = false;
      showOpen();
    },
    state: () => ({ searching, first, peek }),
    stop: () => { listening.abort(); sliding?.(); },
  };
}

if (typeof module !== 'undefined') module.exports = { startShelf };
