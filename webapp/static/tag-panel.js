/* A video's tags: why each is there, filtering the library by it, removing it, and adding more. */
'use strict';

if (typeof module !== 'undefined') Object.assign(globalThis, require('./tag-shared.js'), require('./notice.js'), require('./menu.js'));

let openedPanel = null;  // { anchor, close }

function whyTagged(tag) {
  if (tag.by_hand && !tag.via.length) return 'Added by you';
  const more = tag.via.length - 1;
  return `Has YouTube tag “${tag.via[0]}”${more > 0 ? ` and ${more} more` : ''}`;
}

/** `tagNames` is every Tag's name, and gains the ones made here. `show(pills)` updates the cards.
 * `back()` is what gets the keyboard afterwards. */
async function openTagPanel(anchor, { videoId, title, tagNames, show, back }) {
  const again = openedPanel?.anchor === anchor;
  openedPanel?.close(again);
  if (again) return;

  const path = `/videos/${encodeURIComponent(videoId)}/tags`;
  const panel = document.createElement('div'), closing = new AbortController();
  let shown = [];
  panel.className = 'tag-panel';
  panel.setAttribute('role', 'dialog');
  panel.setAttribute('aria-label', `Tags on ${title}`);
  panel.innerHTML = html`<h2>Tags</h2><ul class="tag-panel-list"></ul><div class="tag-picker-slot"></div><div class="tag-panel-note"></div>`;
  document.body.append(panel);
  const list = panel.querySelector('ul'), note = panel.querySelector('.tag-panel-note');

  function close(refocus) {
    openedPanel = null;
    closing.abort();
    panel.remove();
    if (refocus) (anchor.isConnected ? anchor : back())?.focus({ preventScroll: true });
  }
  openedPanel = { anchor, close };

  async function draw() {
    const tags = await request(path);
    shown = tags.shown.map(t => t.name);
    const link = tag => html`<a href="/?tag=${encodeURIComponent(tag.name)}">${tag.name}</a>`;  // as on the card
    const row = (tag, name, why, act, label) => html`<li><span><b>${name}</b> <small>${why}</small></span>
      <button type="button" class="secondary-btn" data-act="${act}" data-id="${tag.id}" data-name="${tag.name}"
        aria-label="${label} ${tag.name}">${label}</button></li>`;
    list.innerHTML = html`${tags.shown.map(t => row(t, link(t), whyTagged(t), 'remove', 'Remove'))}
      ${tags.removed.map(t => row(t, t.name, 'You removed it', 'add', 'Put back'))}`;
    placeFloating(panel, anchor.isConnected ? anchor : back() ?? document.body);
  }

  const change = (what, body) => inTurn(async () => {
    note.innerHTML = '';
    show((await request(`${path}/${what}`, body)).pills);
    if (body.create && !tagNames.includes(body.name)) tagNames.push(body.name);
    if (!panel.isConnected) return;
    await draw();
    panel.querySelector('input').focus({ preventScroll: true });
  });

  /** Making a Tag of a name YouTube already uses puts it on other videos too, so say so first. */
  async function create(name) {
    let found;
    try {
      found = await request(`/tags/preview?${new URLSearchParams({ new: name })}`);
    } catch (err) {
      say(err.message);
      return;
    }
    const { videos, taken_from } = found;
    if (!videos && !taken_from) { change('add', { name, create: true }); return; }
    note.innerHTML = html`<p>${videos > 0 && `${count(videos, 'video')} YouTube tagged “${name}” will have this Tag too. `}
      ${taken_from && `It is included by ${taken_from} now, and will be taken from it.`}</p>
      <button type="button" class="primary-btn">Create Tag</button>`;
    const button = note.querySelector('button');
    button.addEventListener('click', () => change('add', { name, create: true, told: { videos, taken_from } }));
    button.focus();
  }

  tagPicker(panel.querySelector('.tag-picker-slot'), {
    tags: () => tagNames.filter(name => !shown.includes(name)).map(name => ({ name })), placeholder: 'Add a tag',
    onPick: tag => change('add', { name: tag.name }), onCreate: create,
  });
  list.addEventListener('click', e => {
    const { act, id, name } = e.target.dataset;
    if (act) change(act, act === 'add' ? { name } : { tag_id: Number(id) });
  });
  document.addEventListener('keydown', e => { if (e.key === 'Escape') close(true); }, { signal: closing.signal });
  // On the way down, so that the click that opened the panel isn't heard here.
  document.addEventListener('click', e => {
    if (!panel.contains(e.target) && !anchor.contains(e.target)) close(false);
  }, { capture: true, signal: closing.signal });

  placeFloating(panel, anchor);
  panel.querySelector('input').focus({ preventScroll: true });
  try {
    await draw();
  } catch (err) {
    if (panel.isConnected) close(true);  // empty, it would look as if the video had no tags
    say(err.message);
  }
}

function closeTagPanel() { openedPanel?.close(false); }

if (typeof module !== 'undefined') module.exports = { openTagPanel, closeTagPanel };
