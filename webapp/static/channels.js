/* The Channels page and its Archived page: favorite, archive, restore, delete, and Explore. */
'use strict';

// Browsers get these from tag-shared.js and shelf.js, loaded before this file.
if (typeof module !== 'undefined') Object.assign(globalThis, require('./tag-shared.js'), require('./shelf.js'));

const DELETE_WARNING = {
  title: 'Delete this channel permanently?',
  text: 'Its saved videos stay in your library. If it’s still in your Firefox bookmarks, importing them again will bring it back.',
};

function startChannels({ reload = () => location.reload() } = {}) {
  const listening = new AbortController();
  const on = (type, fn) => document.addEventListener(type, fn, { signal: listening.signal });
  let queue = Promise.resolve(), noticeTimer, undo = null;

  /** `onUndo` null shows no Undo button, and ends the last one's chance. */
  function say(message, onUndo = null) {
    undo = onUndo;
    document.getElementById('card-notice').innerHTML = message && html`<div><span>${message}</span>${!!onUndo && html`<button type="button">Undo</button>`}</div>`;
    clearTimeout(noticeTimer);
    if (message) noticeTimer = setTimeout(() => say(''), 10000);
  }

  /** Requests go one at a time, in the order asked. */
  const inTurn = job => { queue = queue.then(job).catch(err => say(err.message)); };
  const send = (path, card) => request(`/api/channel/${path}`, { url: card.url });

  const cards = (id, within = '') =>
    [...document.querySelectorAll(`${within} [data-channel-id="${CSS.escape(id)}"]`)];

  function showFavorite(id, favorite) {
    for (const card of cards(id)) {
      const button = card.querySelector('[data-act="favorite"]');
      button.classList.toggle('favorite-btn--active', favorite);
      button.setAttribute('aria-pressed', String(favorite));
      button.title = favorite ? 'Remove from favorites' : 'Add to favorites';
    }
  }
  const enableArchive = (id, enabled) => cards(id).forEach(card => {
    card.querySelector('[data-act="archive"]').disabled = !enabled;
  });

  /** Run the Explore shelf now on the page, unless it's already running. */
  let shelf = null, shelfElement = null;
  function showShelf(state) {
    const found = document.getElementById('explore-shelf');
    if (found === shelfElement) return;
    shelf?.stop();
    shelfElement = found;
    shelf = found && startShelf(found, state);
  }
  showShelf();
  // A search, or the browser's Back, replaces it. Not on htmx:oobAfterSwap: until it settles,
  // the new shelf has the old one's class, so it isn't yet collapsed or open as it will be.
  for (const type of ['htmx:afterSettle', 'htmx:historyRestore']) on(type, () => showShelf());

  /** The heading's count, and Explore. The list below keeps its loaded pages. */
  async function reloadTop(shelfState) {
    const query = new URLSearchParams(location.search);
    query.set('part', 'top');
    const response = await fetch(`/channels?${query}`, { headers: { 'HX-Request': 'true' } });
    if (!response.ok) throw new Error('Couldn’t update the page. Try reloading it.');
    const state = shelf?.state();
    document.getElementById('channel-top').innerHTML = await response.text();
    showShelf({ ...state, ...shelfState });
  }
  const reloadAll = () => htmx.ajax('GET', location.pathname + location.search, { target: '#channel-container' });

  /** Take a channel out of the list. Returns how to put it back where it was, which says
   * whether that worked: a search may have replaced the list since. */
  function takeOut(id) {
    const list = document.getElementById('channel-grid');
    const taken = cards(id, '#channel-grid').map(card => {
      const place = document.createComment('');
      card.replaceWith(place);
      return { card, place };
    });
    return () => {
      const back = taken.filter(t => t.place.isConnected);
      back.forEach(t => t.place.replaceWith(t.card));
      return !!list?.isConnected;  // even if none were taken: its page of the list isn't loaded
    };
  }

  function offerUndo(message, job) {
    const tryUndo = () => inTurn(async () => {
      try {
        await job();
      } catch (err) {
        say(err.message, tryUndo);
      }
    });
    say(message, tryUndo);
  }

  function setFavorite(card, favorite) {
    showFavorite(card.id, favorite);  // at once, so a second click asks for the opposite
    inTurn(async () => {
      try {
        await send(favorite ? 'favorite/add' : 'favorite/remove', card);
      } catch (err) {
        showFavorite(card.id, !favorite);
        throw err;
      }
      // In the list the card stays put, and a click takes it back. On Explore it leaves.
      if (card.place === 'explore') {
        if (!favorite) say('');
        else offerUndo(`Added ${card.name} to favorites`, async () => {
          await send('favorite/remove', card);
          say('');
          showFavorite(card.id, false);
          await reloadTop();
        });
      }
      await reloadTop();
    });
  }

  function archive(card) {
    enableArchive(card.id, false);
    inTurn(async () => {
      try {
        await send('hide', card);
      } catch (err) {
        enableArchive(card.id, true);
        throw err;
      }
      const putBack = takeOut(card.id);
      offerUndo(`Archived ${card.name}`, async () => {
        await send('unhide', card);
        say('');
        const isBack = putBack();
        enableArchive(card.id, true);
        await (isBack ? reloadTop() : reloadAll());
      });
      await reloadTop();
    });
  }

  const thenReload = (path, card) => inTurn(async () => {
    await send(path, card);
    reload();
  });

  const actions = {
    favorite: (card, button) => setFavorite(card, button.getAttribute('aria-pressed') !== 'true'),
    archive,
    restore: card => thenReload('unhide', card),
    delete: card => window.confirmDelete({ ...DELETE_WARNING, onConfirm: () => thenReload('delete', card) }),
    skip: card => inTurn(async () => {
      const response = await fetch(`/channels/${card.id}/explore/remove`, { method: 'POST' });
      if (!response.ok) throw new Error(`Couldn’t skip ${card.name}`);
      await reloadTop();
    }),
    refresh: () => inTurn(async () => {
      say('');
      const response = await fetch('/channels/explore/refresh', { method: 'POST' });
      if (!response.ok) throw new Error('Couldn’t refresh Explore');
      await reloadTop({ first: 0 });
    }),
  };

  // A middle click opens a tab too, and arrives as auxclick.
  for (const type of ['click', 'auxclick']) {
    on(type, e => {
      const visited = (type === 'click' || e.button <= 1) && e.target.closest('[data-visit]')?.closest('[data-channel-id]');
      if (!visited) return;
      for (const card of cards(visited.dataset.channelId)) {
        const opened = card.querySelector('.channel-opened');
        if (opened) opened.hidden = false;
      }
    });
  }
  on('click', e => {
    if (e.target.closest('#card-notice button')) return undo?.();
    const button = e.target.closest('[data-act]');
    if (!button || !(button.dataset.act in actions)) return;
    const el = button.closest('[data-channel-id]');
    actions[button.dataset.act](
      el && { id: el.dataset.channelId, url: el.dataset.channelUrl, name: el.dataset.name, place: el.dataset.place }, button);
  });

  return { stop: () => { listening.abort(); shelf?.stop(); clearTimeout(noticeTimer); } };
}

if (typeof module !== 'undefined') module.exports = { startChannels };
else startChannels();
