/* The library's Rediscover shelf: new picks, and closing while filters or a search are on. */
'use strict';

if (typeof module !== 'undefined') Object.assign(globalThis, require('./shelf.js'), require('./notice.js'));

function startRediscover() {
  const listening = new AbortController();
  const on = (type, fn) => document.addEventListener(type, fn, { signal: listening.signal });
  const element = () => document.getElementById('rediscover-shelf');
  const searching = () => {
    const { active, values } = JSON.parse(document.getElementById('filter-state').textContent);
    return !!(active || values.search);
  };
  let shelf = startShelf(element(), { searching: searching() });

  on('cards-changed', () => shelf.redraw());
  on('htmx:afterSettle', () => shelf.searching(searching()));
  on('click', e => {
    if (!e.target.closest('[data-act=new-picks]')) return;
    inTurn(async () => {
      const response = await fetch('/rediscover-shelf/refresh', { method: 'POST' });
      if (!response.ok) throw new Error('Couldn’t get new picks. Try again.');
      const state = shelf.state();
      shelf.stop();
      element().outerHTML = await response.text();
      shelf = startShelf(element(), { ...state, first: 0 });
      element().querySelector('[data-act=new-picks]')?.focus();
      const count = element().querySelectorAll('.video-card').length;
      say(`${count} new pick${count === 1 ? '' : 's'}`);
    });
  });

  return { stop: () => { listening.abort(); shelf.stop(); } };
}

if (typeof module !== 'undefined') module.exports = { startRediscover };
else startRediscover();
