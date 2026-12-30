/* The Channels page and its Archived page: what the user can do with a channel, the filters, and Explore. */
'use strict';

// Browsers get these from the files loaded before this one.
if (typeof module !== 'undefined') {
  Object.assign(globalThis, require('./tag-shared.js'), require('./page.js'), require('./notice.js'),
    require('./cards.js'), require('./shelf.js'));
}

const DELETE_WARNING = {
  title: 'Delete this channel permanently?',
  text: 'Its saved videos stay in your library. If it’s still in your Firefox bookmarks, importing them again will bring it back.',
};

function startChannels() {
  const listening = new AbortController();
  const on = (type, fn) => document.addEventListener(type, fn, { signal: listening.signal });

  /** The same channel can be in the list and in Explore. */
  const copiesOf = (id, within = '') =>
    [...document.querySelectorAll(`${within} .channel-card[data-channel-id="${CSS.escape(id)}"]`)];
  const send = (path, card) => request(`/api/channel/${path}`, { url: card.dataset.channelUrl });
  const pathOf = card => `/channels/${encodeURIComponent(card.dataset.channelId)}`;
  const markFavorite = (id, yes) => copiesOf(id).forEach(copy => copy.toggleAttribute('data-favorite', yes));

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
  // A search replaces it.
  on('htmx:afterSettle', () => showShelf());

  /** Replace the count and Explore. The list below keeps its loaded pages. The keyboard stays on its
   * card in Explore, or goes to the one now in its place. */
  async function reloadTop(shelfState) {
    if (!document.getElementById('channel-top')) return;  // the Archived page
    const query = new URLSearchParams(location.search);
    query.set('part', 'top');
    const response = await reach(`/channels?${query}`, { headers: { 'HX-Request': 'true' } });
    if (!response.ok) throw new Error('Couldn’t update the page. Try reloading it.');
    const fresh = document.createElement('template');
    fresh.innerHTML = await response.text();
    const state = shelf?.state(), exploring = () => [...document.querySelectorAll('.channel-card[data-place=explore]')];
    const place = exploring().findIndex(card => card.contains(document.activeElement));
    const id = exploring()[place]?.dataset.channelId;
    for (const name of ['channel-count', 'channel-top']) {
      document.getElementById(name).innerHTML = fresh.content.getElementById(name).innerHTML;
    }
    showShelf({ ...state, ...shelfState });
    if (place >= 0) {
      const now = exploring();
      focusOn(menuButton(now.find(card => card.dataset.channelId === id) ?? now[place] ?? now.at(-1))
        ?? document.querySelector('main'));
    }
  }

  /** Take a channel out of the list. Returns how to put it back. */
  function leaveList(card) {
    const list = document.querySelector('.card-grid');
    const putBack = takeOut(copiesOf(card.dataset.channelId, '.card-grid'));
    return () => {
      // The list may have been replaced since, perhaps when this channel's part of it wasn't loaded.
      if (putBack() && list.isConnected) return;
      htmx.ajax('GET', location.pathname + location.search, { target: '#channel-container' });
    };
  }

  /** After a change or its undo. The left menu's counts, then what is above the list. */
  function refresh() {
    refreshCounts();
    return reloadTop();
  }
  const focusCard = card => focusOn(menuButton(copiesOf(card.dataset.channelId).find(c => c.dataset.place === card.dataset.place)));

  function setFavorite(card, yes) {
    const { channelId: id } = card.dataset;
    markFavorite(id, yes);  // at once, so that a second click asks for the opposite
    inTurn(async () => {
      try {
        await send(yes ? 'favorite/add' : 'favorite/remove', card);
      } catch (err) {
        markFavorite(id, !yes);
        throw err;
      }
      const putBack = !yes && document.querySelector('.card-grid [data-place=favorites]') ? leaveList(card) : () => {};
      say(yes ? 'Added to favorites' : 'Removed from favorites', async () => {
        await send(yes ? 'favorite/remove' : 'favorite/add', card);
        putBack();
        markFavorite(id, !yes);
        await refresh();
        focusCard(card);
      });
      await refresh();
    });
  }

  function archive(card) {
    inTurn(async () => {
      if (!copiesOf(card.dataset.channelId).length) return;  // a second click, and the first one did it
      await send('hide', card);
      const putBack = leaveList(card);
      say('Archived', async () => {
        await send('unhide', card);
        putBack();
        await refresh();
        focusCard(card);
      });
      await refresh();
    });
  }

  function skip(card) {
    inTurn(async () => {
      const { was } = await request(`${pathOf(card)}/explore/remove`, {});
      say('Another is shown instead', Object.keys(was).length ? async () => {
        await request(`${pathOf(card)}/put-back`, { was });
        await reloadTop();
        focusCard(card);
      } : undefined);
      await reloadTop();
    });
  }

  function restore(card) {
    inTurn(async () => {
      if (!card.isConnected) return;
      await send('unhide', card);
      const putBack = takeOut([card]);
      refreshCounts();
      say('Restored', async () => {
        await request(`${pathOf(card)}/put-back`, { was: { date_hidden: card.dataset.archivedAt ?? null } });
        putBack();
        refreshCounts();
        focusOn(menuButton(card));
      });
    });
  }

  const deleteForGood = card => window.confirmDelete({
    ...DELETE_WARNING,
    onConfirm: () => inTurn(async () => {
      await send('delete', card);
      takeOut([card]);
      refreshCounts();
      say('Deleted');
    }),
  });

  function itemsFor(card) {
    const { place } = card.dataset, favorite = 'favorite' in card.dataset;
    if (place === 'archived') {
      return [{ label: 'Delete permanently', icon: 'trash', danger: true, act: () => deleteForGood(card) }];
    }
    return [
      { label: favorite ? 'Remove from favorites' : 'Add to favorites', icon: 'star', on: favorite,
        act: () => setFavorite(card, !favorite) },
      'line',
      place === 'explore' && { label: 'Not now, show another', icon: 'remove', act: () => skip(card) },
      { label: 'Archive', icon: 'archive', act: () => archive(card) },
    ].filter(Boolean);
  }
  onCardButtons('.channel-card', listening.signal, itemsFor, { restore });

  on('click', e => {
    if (!e.target.closest('[data-act=refresh]')) return;
    inTurn(async () => {
      say('');  // what it would undo is about to leave
      const response = await reach('/channels/explore/refresh', { method: 'POST' });
      if (!response.ok) throw new Error('Couldn’t show others. Try again.');
      await reloadTop({ first: 0 });
      document.querySelector('#channel-top [data-act=refresh]')?.focus();
    });
  });

  // A middle click opens a tab too, and arrives as auxclick.
  for (const type of ['click', 'auxclick']) {
    on(type, e => {
      const visited = e.button <= 1 && e.target.closest('[data-visit]')?.closest('.channel-card');
      if (!visited) return;
      for (const card of copiesOf(visited.dataset.channelId)) {
        const opened = card.querySelector('.channel-opened');
        if (opened) opened.hidden = false;
      }
    });
  }

  // --- The filters

  on('click', e => {
    const filter = e.target.closest('button[data-filter]');
    if (!filter) return;
    filter.setAttribute('aria-pressed', String(filter.getAttribute('aria-pressed') !== 'true'));
    filter.form.requestSubmit();
  });
  on('htmx:configRequest', e => {
    if (e.target.id !== 'channel-filter-form') return;
    const { parameters } = e.detail;
    if (!parameters.search) delete parameters.search;
    if (parameters.sort === 'video_count') delete parameters.sort;
    for (const filter of e.target.querySelectorAll('[data-filter][aria-pressed=true]')) parameters[filter.dataset.filter] = '1';
  });

  return { stop: () => { listening.abort(); shelf?.stop(); } };
}

if (typeof module !== 'undefined') module.exports = { startChannels };
else startChannels();
