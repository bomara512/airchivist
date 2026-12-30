/* What the user can do with a video on its card: the ••• menu, its tags, and Watch Later's order. */
'use strict';

if (typeof module !== 'undefined') {
  Object.assign(globalThis, require('./tag-shared.js'), require('./page.js'), require('./notice.js'),
    require('./menu.js'), require('./tag-panel.js'));
}

/* What each change says, the mark it sets on every copy of the card, and the places it takes the card out of. */
const VIDEO_CHANGES = {
  favorite: { done: 'Added to favorites', mark: ['favorite', true], leaves: [] },
  unfavorite: { done: 'Removed from favorites', mark: ['favorite', false], leaves: ['favorites'] },
  queue: { done: 'Added to Watch Later', mark: ['queued', true], leaves: ['rediscover'] },
  unqueue: { done: 'Removed from Watch Later', mark: ['queued', false], leaves: ['watch_later'] },
  unshelve: { done: 'Removed from Rediscover', leaves: ['rediscover'] },
  archive: { done: 'Archived', leaves: ['list', 'favorites', 'rediscover', 'watch_later'] },
  restore: { done: 'Restored', leaves: ['archived'] },
};

const menuButton = card => card?.querySelector('[data-act=menu]');
const focusOn = el => el?.focus({ preventScroll: true });
/** A shelf adds copies of its end cards, to go round. Those come and go with it. */
const realCards = list => [...list.children].filter(el => el.matches('.video-card:not([data-clone])'));

function cardsChanged() {
  document.querySelectorAll('.video-card[data-place=watch_later] .queue-position-badge')
    .forEach((badge, i) => { badge.textContent = i + 1; });
  document.dispatchEvent(new Event('cards-changed'));
}

/** Take cards off the page. The keyboard goes from the first of them to the card after it. Returns
 * how to put them back, which says whether it could: the list may have been replaced since. */
function takeOut(cards) {
  const gone = cards.map(card => {
    const list = card.parentElement, siblings = realCards(list), i = siblings.indexOf(card);
    return { card, list, before: siblings[i - 1], after: siblings[i + 1] };
  });
  if (gone.length) {
    const siblings = realCards(gone[0].list), i = siblings.indexOf(cards[0]);
    const staying = card => !cards.includes(card);
    const next = siblings.slice(i).find(staying) ?? siblings.slice(0, i).findLast(staying);
    cards.forEach(card => card.remove());
    focusOn(menuButton(next) ?? document.querySelector('main'));
  }
  cardsChanged();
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

function startVideoCards(tagNames) {
  const listening = new AbortController();
  const on = (type, fn) => document.addEventListener(type, fn, { signal: listening.signal });
  const pathOf = card => `/videos/${encodeURIComponent(card.dataset.videoId)}`;
  /** The same video can be on the page more than once. */
  const copiesOf = card => [...document.querySelectorAll(`.video-card[data-video-id="${CSS.escape(card.dataset.videoId)}"]`)];
  const mark = (card, [name, value]) => copiesOf(card).forEach(copy => copy.toggleAttribute(`data-${name}`, value));

  function change(card, name) {
    const { done, mark: marked, leaves } = VIDEO_CHANGES[name];
    if (marked) mark(card, marked);  // at once, so that a second click asks for the opposite
    return inTurn(async () => {
      let was;
      try {
        ({ was } = await request(`${pathOf(card)}/change`, { change: name }));
      } catch (err) {
        if (marked) mark(card, [marked[0], !marked[1]]);
        throw err;
      }
      const going = copiesOf(card).filter(c => !c.dataset.clone && leaves.includes(c.dataset.place));
      const putBack = going.length ? takeOut(going.sort((a, b) => (b === card) - (a === card))) : () => true;
      refreshCounts();
      const undo = async () => {
        await request(`${pathOf(card)}/put-back`, { was });
        if (!putBack()) showAgain();
        if (marked) mark(card, [marked[0], !marked[1]]);
        focusOn(menuButton(card.isConnected ? card : copiesOf(card)[0]));
        refreshCounts();
      };
      say(done, Object.keys(was).length ? undo : undefined);
    });
  }

  /** The list was replaced while a card was out of it, so ask for it again. */
  function showAgain() {
    if (document.getElementById('video-container')) {
      htmx.ajax('GET', location.pathname + location.search, { target: '#video-container' });
    }
  }

  function deleteForGood(card) {
    window.confirmDelete({
      title: 'Delete permanently?',
      text: `“${card.dataset.title}” will be removed from your library and cannot be restored.`,
      onConfirm: () => inTurn(async () => {
        const response = await fetch(`${pathOf(card)}/delete`, { method: 'POST' });
        if (!response.ok) throw new Error('Couldn’t delete it. Try again.');
        takeOut(copiesOf(card));
        refreshCounts();
        say('Deleted');
      }),
    });
  }

  // --- Watch Later's order

  function putAt(card, place) {
    const list = card.parentElement, others = realCards(list).filter(c => c !== card);
    if (place <= others.length) others[place - 1].before(card); else others.at(-1)?.after(card);
    cardsChanged();
  }
  const placeOf = card => realCards(card.parentElement).indexOf(card) + 1;

  function saveMove(card, from) {
    const to = placeOf(card), path = `${pathOf(card)}/watch-later/reorder`;
    if (to === from) return;
    inTurn(async () => {
      try {
        await request(path, { position: to });
      } catch (err) {
        putAt(card, from);
        throw err;
      }
      say(`Moved to number ${to}`, async () => {
        await request(path, { position: from });
        putAt(card, from);
        focusOn(menuButton(card));
      });
    });
  }
  function moveTo(card, place) {
    const from = placeOf(card);
    putAt(card, place);
    focusOn(menuButton(card));
    saveMove(card, from);
  }

  // --- The menu

  const editTags = (card, anchor) => openTagPanel(anchor, {
    videoId: card.dataset.videoId, title: card.dataset.title, tagNames,
    show: pills => copiesOf(card).forEach(copy => { copy.querySelector('.video-tags').outerHTML = pills; }),
    back: () => menuButton(card),
  });

  function itemsFor(card) {
    const { place, channelId } = card.dataset, favorite = 'favorite' in card.dataset, queued = 'queued' in card.dataset;
    const item = (label, icon, act, more) => ({ label, icon, act, ...more });
    const does = (label, icon, name, isOn) => item(label, icon, () => change(card, name), { on: isOn });
    const at = place === 'watch_later' && placeOf(card), last = at && realCards(card.parentElement).length;
    const about = [
      item('Edit tags', 'tag', () => editTags(card, menuButton(card))),
      channelId && item('Open channel on YouTube', 'open',
        () => window.open(`https://www.youtube.com/channel/${encodeURIComponent(channelId)}`, '_blank', 'noopener')),
    ];
    if (place === 'archived') {
      return [...about, 'line', item('Delete permanently', 'trash', () => deleteForGood(card), { danger: true })].filter(Boolean);
    }
    return [
      favorite ? does('Remove from favorites', 'star', 'unfavorite', true) : does('Add to favorites', 'star', 'favorite'),
      queued ? does('Remove from Watch Later', 'clock', 'unqueue', true) : does('Add to Watch Later', 'clock', 'queue'),
      last > 1 && 'line',
      at > 1 && item('Move to top', 'top', () => moveTo(card, 1)),
      at > 1 && item('Move up', 'up', () => moveTo(card, at - 1)),
      at < last && item('Move down', 'down', () => moveTo(card, at + 1)),
      'line', ...about, 'line',
      place === 'rediscover' && does('Remove from Rediscover', 'remove', 'unshelve'),
      does('Archive', 'archive', 'archive'),
    ].filter(Boolean);
  }

  on('click', e => {
    const card = e.target.closest('.video-card'), button = e.target.closest('button[data-act]');
    if (!card || !button) return;
    const { act } = button.dataset;
    if (act === 'menu') openMenu(button, itemsFor(card));
    else if (act === 'tags') editTags(card, button);
    else if (act === 'restore') change(card, 'restore');
  });
  on('contextmenu', e => {
    const card = e.target.closest('.video-card');
    if (!card) return;
    e.preventDefault();
    openMenu(menuButton(card), itemsFor(card), { x: e.clientX, y: e.clientY });
  });

  /** Opening a video takes it out of Rediscover, as the server does. Afterwards, so the link still works. */
  const opened = e => {
    const card = e.target.closest('[data-visit]')?.closest('.video-card[data-place=rediscover]');
    if (!card || e.button > 1) return;
    setTimeout(() => takeOut(copiesOf(card).filter(c => !c.dataset.clone && c.dataset.place === 'rediscover')));
  };
  on('click', opened);
  on('auxclick', opened);

  let dragging = null, draggedFrom;
  on('dragstart', e => {
    const card = e.target.closest?.('.video-card[data-place=watch_later]');
    if (!card) return;
    dragging = card;
    draggedFrom = placeOf(card);
    card.classList.add('dragging');
    e.dataTransfer.effectAllowed = 'move';
    e.dataTransfer.setData?.('text/plain', card.dataset.title);  // Firefox needs some data
  });
  on('dragover', e => {
    if (!dragging) return;
    e.preventDefault();
    const card = e.target.closest('.video-card');
    if (card && card !== dragging && card.parentElement === dragging.parentElement) putAt(dragging, placeOf(card));
  });
  on('drop', e => { if (dragging) e.preventDefault(); });
  on('dragend', () => {
    if (!dragging) return;
    dragging.classList.remove('dragging');
    saveMove(dragging, draggedFrom);
    dragging = null;
  });

  return { stop: () => { listening.abort(); closeTagPanel(); } };
}

if (typeof module !== 'undefined') module.exports = { startVideoCards, takeOut };
else startVideoCards(JSON.parse(document.getElementById('tag-names').textContent));
