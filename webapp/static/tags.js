/* The tag page: where to look (left), a list of YouTube tags (middle), the detail (right).
 *
 * The browser only holds what is on screen. What an action does is decided by the server
 * (webapp/db/tag_actions.py); here the affected rows leave the list at once, and the page
 * asks the server for the real state when the answers are in.
 */
'use strict';

// Browsers get these from the files loaded before this one.
if (typeof module !== 'undefined') {
  Object.assign(globalThis, require('./tag-shared.js'), require('./notice.js'), require('./menu.js'));
}

const quoted = names => names.length === 1 ? `“${names[0]}”`
  : names.length === 2 ? `“${names[0]}” and “${names[1]}”` : count(names.length, 'YouTube tag');

const listed = (names, max = 3) => names.length > max
  ? `${names.slice(0, max).join(', ')} and ${names.length - max} more` : names.join(', ');

const DRAWN = 80, DRAWN_EDITS = 5;  // rows drawn before "Show all"
const DRAWN_VIDEOS = 60;
const VIEWS = { included: 'Included', could: 'Could include', excluded: 'Excluded' };

function startTagPage(root, data) {
  const listening = new AbortController();
  const on = (target, type, fn) => target.addEventListener(type, fn, { signal: listening.signal });

  root.innerHTML = html`<div class="tag-inbox">
      <nav class="tag-side" aria-label="Tags"></nav>
      <section class="tag-list" aria-label="YouTube tags">
        <header></header><div class="tag-rows"></div><div class="tag-bulk" role="toolbar" aria-label="Selected YouTube tags"></div>
      </section>
      <section class="tag-pane" aria-label="Details"></section>
    </div>
    <dialog class="tag-dialog"></dialog>`;
  const [side, header, rowsEl, bulk, pane, dialog] =
    ['.tag-side', '.tag-list header', '.tag-rows', '.tag-bulk', '.tag-pane', '.tag-dialog'].map(s => root.querySelector(s));

  const at = {};             // where we are: {box: 'unsorted'|'ignored'|'tag', tag, view}
  let rows = [];             // the list, in full; not all of it may be drawn
  let search = '', sharedOnly = false, drawAll = false;
  let picked = new Set(), anchor = null;
  const known = new Map();   // name -> the last row or detail shown for it here; sent with each action
  let open = null;           // the YouTube tag whose detail is showing
  let detail = null, tagDetail = null;
  // The videos of the open YouTube tag, or else of the open Tag
  let vids = { key: null, rows: [], all: false }, vidPicks = new Set(), vidAnchor = null;
  let paneKey = null, allEdits = null, asking = false, dragging = null, searchTimer;
  const skipped = [], folded = new Set();
  // Writes go one at a time, in order. While any is waiting, what the server says about
  // the lists is already out of date, so nothing is reloaded until the last one is done.
  let writing = Promise.resolve(), waiting = 0, undo = null, epoch = 0;

  const allTags = () => [...data.sidebar.groups.flatMap(g => g.tags), ...data.sidebar.ungrouped];
  const tagNamed = id => allTags().find(t => t.id === id)?.name ?? (tagDetail?.id === id ? tagDetail.name : 'that Tag');
  const groupOf = id => data.sidebar.groups.find(g => g.tags.some(t => t.id === id))?.id ?? null;
  const canPick = r => !r.own && !r.is_tag;
  /** Remember what is on screen, so the server can refuse to act on something another tab changed. */
  const remember = list => list.forEach(r => known.set(r.name, {
    in: [...(at.box === 'tag' && at.view === 'included' ? [tagNamed(at.tag)] : []), ...(r.also_in ?? [])],
    ...(at.box === 'unsorted' ? { ignored: false } : at.box === 'ignored' ? { ignored: true } : 'ignored' in r ? { ignored: r.ignored } : {}),
  }));
  const openRow = () => rows.find(r => r.name === open);
  const shownRows = () => sharedOnly ? rows.filter(r => r.also_in.length) : rows;

  // --- Saying things ---

  /** `more` is one more button, { label, run }. Undo is this page's own, which its U key shares. */
  function say(message, canUndo = false, more = null) {
    notify(message, [...(canUndo ? [{ label: 'Undo', run: undoLast }] : []),
      ...(more ? [{ label: more.label, run: () => { notify(''); more.run(); } }] : [])], more ? 20000 : 6000);
  }

  /** Ask in a dialog. `submit` may throw, and then the dialog stays open and says why. */
  function ask({ title, body = '', ok, danger = false, submit, setUp }) {
    dialog.innerHTML = html`<form method="dialog"><h2>${title}</h2>${body}<p role="alert"></p>
      <div class="modal-actions"><button type="button" class="secondary-btn" data-act="cancel">Cancel</button>
      ${ok && html`<button type="submit" class="${danger ? 'danger-btn' : 'primary-btn'}">${ok}</button>`}</div></form>`;
    const form = dialog.querySelector('form'), button = form.querySelector('[type=submit]');
    form.addEventListener('submit', async e => {
      e.preventDefault();
      if (button?.disabled) return;
      if (button) button.disabled = true;
      try {
        await submit(form);
        if (form.isConnected) dialog.close();
      } catch (err) {
        form.querySelector('[role=alert]').textContent = err.message;
      } finally {
        if (button) button.disabled = false;
      }
    });
    if (!dialog.open) dialog.showModal();
    setUp?.(form);
    form.querySelector('input, select')?.focus();
  }

  // --- Loading ---

  const orderUnsorted = list => [...list.filter(r => !skipped.includes(r.name)),
    ...skipped.map(n => list.find(r => r.name === n)).filter(Boolean)];

  async function loadList() {
    if (at.box === 'unsorted') {
      const q = search.trim().toLowerCase();
      return orderUnsorted(data.unsorted.filter(r => r.name.includes(q)));
    }
    const query = new URLSearchParams({ search });
    if (at.box === 'ignored') return request(`/tags/ignored?${query}`);
    query.set('view', at.view);
    return request(`/tags/${at.tag}/list?${query}`);
  }

  /** Get the real state again, unless something newer has happened by the time it arrives. */
  async function reload({ everything = true } = {}) {
    const mine = ++epoch;
    try {
      const [fresh, tag] = await Promise.all([
        everything ? request('/tags/data') : data,
        at.box === 'tag' ? request(`/tags/${at.tag}/data`) : null]);
      if (mine !== epoch) return;
      data = fresh;
      const list = await loadList();
      if (mine !== epoch) return;
      rows = list;
      tagDetail = tag;
      remember(at.box === 'unsorted' ? data.unsorted : rows);
    } catch (err) {
      if (mine !== epoch) return;
      say(err.message);
      if (err.status === 404 && at.box === 'tag') go({ box: 'unsorted' }, { replace: true });
      return;
    }
    if (at.box === 'unsorted' && !openRow()) open = rows[0]?.name ?? null;
    render();
    loadDetail(everything);
  }

  const vidKey = () => open === null && at.box !== 'tag' ? null : `${at.tag ?? ''}|${open ?? ''}`;

  async function loadVideos(again) {
    const key = vidKey();
    if (vids.key !== key) {
      vids = { key, rows: null, all: false };
      vidPicks.clear();
      vidAnchor = null;
      drawVideos();
    }
    if (key === null || (vids.rows && !again)) return;
    const query = new URLSearchParams();
    if (at.box === 'tag') query.set('tag', at.tag);
    if (open !== null) query.set('name', open);
    let found;
    try {
      found = await request(`/tags/videos?${query}`);
    } catch (err) {
      if (key === vidKey() && err.status !== 404) say(err.message);
      return;
    }
    if (key !== vidKey()) return;
    vids.rows = found;
    vidPicks = new Set(found.filter(v => vidPicks.has(v.video_id)).map(v => v.video_id));
    drawPane();
  }

  async function loadDetail(again = false) {
    loadVideos(again);
    const name = open;
    if (name === null) return;
    const query = new URLSearchParams({ name });
    if (at.box === 'tag') query.set('tag', at.tag);
    let found = null;
    try {
      found = await request(`/tags/youtube?${query}`);
    } catch (err) {
      if (name === open) say(err.message);
    }
    if (name !== open || !found) return;
    detail = found;
    if (known.has(name) || !waiting) known.set(name, { in: found.included_by.map(t => t.name), ignored: found.ignored });
    drawPane();
  }

  function go(where, { replace = false, push = true } = {}) {
    Object.assign(at, { tag: null, view: 'included' }, where);
    search = '';
    sharedOnly = drawAll = false;
    picked.clear();
    known.clear();
    anchor = open = detail = null;
    if (tagDetail?.id !== at.tag) tagDetail = null;
    rows = [];
    const query = new URLSearchParams();
    if (at.box === 'tag') query.set('tag', at.tag);
    if (at.box === 'tag' && at.view !== 'included') query.set('view', at.view);
    if (at.box === 'ignored') query.set('box', 'ignored');
    const url = `/tags${String(query) && `?${query}`}`;
    if (push) history[replace ? 'replaceState' : 'pushState'](null, '', url);
    drawHeader();
    render();
    rowsEl.scrollTop = pane.scrollTop = 0;
    return reload({ everything: false });
  }

  function goToAddress() {
    const query = new URLSearchParams(location.search);
    const tag = Number(query.get('tag')), first = allTags()[0];
    if (tag) return go({ box: 'tag', tag, view: VIEWS[query.get('view')] ? query.get('view') : 'included' }, { push: false });
    if (query.get('box') === 'ignored') return go({ box: 'ignored' }, { push: false });
    if (!data.unsorted.length && first) return go({ box: 'tag', tag: first.id }, { replace: true });
    return go({ box: 'unsorted' }, { push: false });
  }

  // --- Changing things ---

  /** Send writes in order, then reload once the last is done. Resolves to the answer, or
   * null after saying what went wrong. An earlier undo stays usable: the server refuses it
   * if it no longer applies. */
  function write(send, onError = err => say(err.message)) {
    waiting++;
    epoch++;
    const result = writing.then(send).catch(err => { onError(err); return null; });
    writing = result.then(() => { if (--waiting === 0) reload(); });
    return result;
  }

  async function act(action, names, extra = {}, done = '', { onError, orInclude, andThen } = {}) {
    names = names.filter(n => known.has(n));  // not again before the lists are reloaded
    if (!names.length) return;
    const seen = Object.fromEntries(names.map(n => [n, known.get(n)]));
    names.forEach(n => known.delete(n));
    const gone = new Set(names), from = rows.findIndex(r => gone.has(r.name));
    const nextOpen = gone.has(open) ? rows.slice(Math.max(from, 0)).find(r => !gone.has(r.name)) : openRow();
    rows = rows.filter(r => !gone.has(r.name));
    data.unsorted = data.unsorted.filter(r => !gone.has(r.name));
    names.forEach(n => picked.delete(n));
    if (gone.has(open)) {
      open = at.box === 'tag' ? null : (nextOpen ?? rows.at(-1))?.name ?? null;
      detail = null;
      loadDetail();
    }
    render();
    const answer = await write(async () => {
      const sent = await request('/tags/act', { action, names, seen, ...extra }).catch(err => {
        // Two rows can suggest the same new Tag; the first one made it.
        if (!orInclude || !err.data?.tag_id) throw err;
        return request('/tags/act', { action: 'include', names, seen, tag_id: err.data.tag_id });
      });
      undo = sent.names.length ? sent.undo : undo;
      return sent;
    }, onError);
    if (answer && andThen && answer.names.length) andThen(answer);
    else if (answer) say(answer.names.length ? done : 'Nothing needed changing', !!answer.names.length);
  }

  /** Tags other than the open one that include any of these, as far as the page has shown. */
  const otherTags = names => [...new Set(names.flatMap(n => known.get(n)?.in ?? []))]
    .filter(t => at.box !== 'tag' || t !== tagNamed(at.tag));

  function addTo(tagId, names) {
    const from = [...new Set(names.flatMap(n => known.get(n)?.in ?? []))].filter(t => t !== tagNamed(tagId));
    return act('include', names, { tag_id: tagId }, from.length
      ? `Moved ${quoted(names)} from ${listed(from)} to ${tagNamed(tagId)}` : `Added ${quoted(names)} to ${tagNamed(tagId)}`);
  }
  const addToNew = (name, names, { groupId, told, orInclude } = {}) => act('new', names,
    { new_name: name, ...(groupId ? { group_id: groupId } : {}), ...(told ? { told } : {}) }, `Created ${name} from ${quoted(names)}`,
    // It would change other videos too, so ask, in the dialog that says how.
    { orInclude, onError: err => err.data?.tell ? newTag({ names, name, groupId }) : say(err.message) });
  function exclude(names) {
    const tag = tagNamed(at.tag), was = names.filter(n => known.get(n)?.in.includes(tag)).length;
    const inUnsorted = `${was === names.length ? 'back ' : was ? '' : 'still '}in Unsorted`;
    return act('exclude', names, { tag_id: at.tag }, '', { andThen: answer => {
      const left = answer.unsorted ?? [], done = `${tag} excludes ${quoted(names)}`;
      if (!left.length) { say(done, true); return; }
      const one = left.length === 1, which = `${quoted(left)} ${one ? 'is' : 'are'}`;
      say(`${done}. ${which} ${inUnsorted}.`, true, {
        label: `Ignore ${one ? 'it' : 'them'} too`,
        run: () => {
          left.forEach(n => known.set(n, { in: [], ignored: false }));
          act('ignore', left, {}, '', { andThen: ignored => {
            // One Undo for both, unless another browser tab changed one of them in between.
            const { before, after } = ignored.undo, first = answer.undo;
            if (Object.keys(before).every(n => JSON.stringify(before[n]) === JSON.stringify(first.after[n]))) {
              undo = { before: { ...before, ...first.before }, after: { ...first.after, ...after } };
              say(`${done}. ${which} ignored.`, true);
            } else say(`Ignored ${quoted(left)}`, true);
          } });
        },
      });
    } });
  }

  function ignore(names) {
    const go = () => act('ignore', names, {}, `Ignored ${quoted(names)}`);
    const shared = names.filter(n => otherTags([n]).length);
    if (!shared.length) { go(); return; }
    ask({
      title: `Ignore ${quoted(names)}?`,
      ok: 'Ignore',
      body: html`<p>${listed(shared.map(n => `“${n}”`))} ${shared.length === 1 ? 'is' : 'are'} also included by ${listed(otherTags(shared))}.
        Ignoring takes ${shared.length === 1 ? 'it' : 'them'} out of every Tag.${at.box === 'tag' && at.view === 'included'
          && ` To take ${shared.length === 1 ? 'it' : 'them'} out of ${tagNamed(at.tag)} only, exclude ${shared.length === 1 ? 'it' : 'them'} instead.`}</p>`,
      submit: async () => { go(); },
    });
  }
  const unignore = names => act('unignore', names, {}, `${quoted(names)} no longer ignored`);

  async function editVideos(action, done, chosen = [...vidPicks]) {
    const tagId = at.tag, tag = tagNamed(tagId);
    chosen.forEach(v => vidPicks.delete(v));
    drawVideos();
    const answer = await write(async () => {
      const sent = await request('/tags/act', { action, tag_id: tagId, videos: chosen });
      undo = sent.changed ? sent.undo : undo;
      return sent;
    });
    if (answer) say(answer.changed ? done(tag, count(answer.changed, 'video')) : 'Nothing needed changing', !!answer.changed);
  }

  async function moveTag(tagId, groupId) {
    if (!waiting && groupOf(tagId) === groupId) return;
    const name = data.sidebar.groups.find(g => g.id === groupId)?.name ?? 'Ungrouped';
    const answer = await write(async () => {
      const sent = await request('/tags/act', { action: 'move', tag_id: tagId, group_id: groupId });
      undo = sent.undo;
      return sent;
    });
    if (answer) say(`Moved ${tagNamed(tagId)} to ${name}`, true);
  }

  async function undoLast() {
    let had = false;
    const answer = await write(async () => {
      if (!undo) return null;
      had = true;
      const last = undo;
      undo = null;
      try {
        return await request('/tags/undo', { undo: last });
      } catch (err) {
        if (err.status !== 409) undo = last;  // worth another try
        throw err;
      }
    });
    if (had && answer) say('Undone');
  }

  function skip() {
    if (open === null) return;
    const i = rows.findIndex(r => r.name === open);
    if (skipped.includes(open)) skipped.splice(skipped.indexOf(open), 1);
    skipped.push(open);
    rows = orderUnsorted(rows);
    open = (rows[i]?.name === open ? rows[0] : rows[i])?.name ?? null;
    detail = null;
    render();
    loadDetail();
  }

  function accept(row) {
    const s = row?.suggestion;
    if (!s) return;
    if (s.kind === 'tag') addTo(s.tag_id, [row.name]);
    else if (s.kind === 'new') addToNew(s.name, [row.name], { orInclude: true });
    else ignore([row.name]);
  }

  /** Up to three Tags to offer for the open row: the suggestion, then those common on its videos. */
  function choices() {
    const row = openRow(), s = row?.suggestion;
    const common = detail?.name === open ? detail.common_tags.filter(t => t.id !== s?.tag_id) : [];
    return [...(s ? [{ suggestion: s, choose: () => accept(row) }] : []),
      ...common.map(t => ({ tag: t, choose: () => addTo(t.id, [open]) }))].slice(0, 3);
  }

  async function suggest(retry) {
    if (asking) return;
    asking = true;
    drawHeaderParts();
    try {
      const answer = await request('/tags/suggest', { retry_none: retry });
      const got = answer.unsorted.filter(r => r.suggestion).length;
      say(got ? `${count(got, 'suggestion')} to go through` : 'No suggestions this time');
    } catch (err) {
      say(err.message);
    }
    asking = false;
    drawHeaderParts();
    if (!waiting) await reload();
  }

  async function suggestGroups() {
    if (asking) return;
    asking = true;
    drawSide();
    try {  // not through write(): the AI can take minutes, and sorting shouldn't wait for it
      const answer = await request('/tags/groups/suggest', {});
      undo = answer.undo ?? undo;
      say(answer.moved ? `Put ${count(answer.moved, 'Tag')} in groups` : 'No Tag clearly fits a group', !!answer.moved);
    } catch (err) {
      say(err.message);
    }
    asking = false;
    drawSide();
    if (!waiting) await reload();
  }

  // --- Dialogs ---

  const groupOptions = selected => html`<option value="">No group</option>${data.sidebar.groups.map(g =>
    html`<option value="${g.id}" ${g.id === selected ? html`selected` : ''}>${g.name}</option>`)}`;

  /** Under a name box, say what the name would do. Returns a check for submitting: it throws
   * unless what the name does now was already on screen, and gives those facts. */
  function previewName(form, extra, describe) {
    const input = form.elements.name, out = form.querySelector('.tag-preview');
    let timer, shown = null;  // the name and text on screen
    const draw = (found, name) => { out.innerHTML = describe(found, name); shown = `${name}\n${out.textContent}`; };
    const ask = name => request(`/tags/preview?${new URLSearchParams({ new: name, ...extra })}`);
    const look = async () => {
      const name = input.value.trim();
      if (!name) { out.innerHTML = ''; return; }
      try {
        const found = await ask(name);
        if (input.value.trim() === name) draw(found, name);
      } catch { /* only a preview; submitting reports the problem */ }
    };
    input.addEventListener('input', () => { clearTimeout(timer); timer = setTimeout(look, 200); });
    if (input.value) look();
    return async () => {
      clearTimeout(timer);
      const name = input.value.trim(), found = await ask(name), before = shown;
      draw(found, name);
      if (out.textContent.trim() && shown !== before) throw new Error('Check what this does, then press the button again.');
      if (found.existing_tag_id && found.existing_tag_id !== extra.rename) throw new Error(`“${name}” is already a Tag`);
      return found;
    };
  }
  const told = found => ({ told: { videos: found.videos, taken_from: found.taken_from } });

  function newTag({ names = [], groupId = null, name = '' } = {}) {
    let check;
    const moved = names.filter(n => known.get(n)?.in.length), from = [...new Set(moved.flatMap(n => known.get(n).in))];
    ask({
      title: names.length ? `New Tag from ${quoted(names)}` : 'New Tag',
      ok: 'Create Tag',
      body: html`<label>Name <input name="name" value="${name}" autocomplete="off" required></label>
        <label>Group <select name="group">${groupOptions(groupId)}</select></label>
        ${moved.length > 0 && html`<p>${quoted(moved)} will be moved from ${listed(from)}.</p>`}<p class="tag-preview"></p>`,
      setUp: form => { check = previewName(form, {}, found => {
        if (found.existing_tag_id) return html`That is already a Tag.`;
        return html`${found.videos > 0 && `${count(found.videos, 'video')} YouTube tagged with this will have the Tag too. `}
          ${found.taken_from && `It is included by ${found.taken_from} now, and will be taken from it.`}`;
      }); },
      submit: async form => {
        const wanted = form.elements.name.value.trim(), group = Number(form.elements.group.value) || null;
        const found = await check();
        if (names.length) {
          addToNew(wanted, names, { groupId: group, ...told(found) });
          return;
        }
        const { tag_id: id } = await request('/tags/new', { name: wanted, group_id: group, ...told(found) });
        undo = null;  // or U would reach past this to something older
        data = await request('/tags/data');
        await go({ box: 'tag', tag: id });
      },
    });
  }

  function renameTag() {
    const { id, name } = tagDetail;
    let check;
    ask({
      title: `Rename ${name}`,
      ok: 'Rename',
      body: html`<label>New name <input name="name" value="${name}" autocomplete="off" required></label>
        <p class="tag-preview"></p><p>“${name}” stays as one of its YouTube tags. This can’t be undone.</p>`,
      setUp: form => {
        form.elements.name.select();
        check = previewName(form, { rename: id }, (found, wanted) => {
          const third = found.third_tag;
          if (found.existing_tag_id === id) return '';
          if (found.existing_tag_id) {
            return html`That is already a Tag. <button type="button" class="secondary-btn" data-act="merge-into"
              data-id="${found.existing_tag_id}">Merge into “${wanted}”</button>`;
          }
          const from = found.taken_from !== name && found.taken_from;
          return html`${found.videos > 0 && found.taken_from !== name && `${count(found.videos, 'video')} YouTube tagged with this will have the Tag too. `}
            ${from && `It is included by ${from} now, and will be taken from it. `}
            ${third && `${third} includes “${name}” now, and that will be taken from it.`}`;
        });
      },
      submit: async form => {
        const found = await check();
        const { tag_id: renamed } = await request(`/tags/${id}/rename`,
          { name: form.elements.name.value.trim(), take_name: !!found.third_tag, ...told(found) });
        undo = null;
        data = await request('/tags/data');
        await go({ box: 'tag', tag: renamed }, { replace: true });
      },
    });
  }

  async function mergeInto(targetId) {
    const { id, name } = tagDetail, target = tagNamed(targetId);
    let found;
    try {
      found = await request(`/tags/preview?${new URLSearchParams({ merge: id, into: targetId })}`);
    } catch (err) {
      say(err.message);
      return;
    }
    ask({
      title: `Merge ${name} into ${target}?`,
      ok: 'Merge',
      danger: true,
      body: html`<p>${count(found.videos, 'video')} will show different Tags: ${target} takes over everything ${name} includes, and ${name} is gone.
        ${found.third_tag && `${found.third_tag} includes “${name}” now, and that will be taken from it.`} This can’t be undone.</p>`,
      submit: async () => {
        await request(`/tags/${id}/merge`, { into: targetId, take_name: !!found.third_tag });
        undo = null;
        data = await request('/tags/data');
        await go({ box: 'tag', tag: targetId }, { replace: true });
      },
    });
  }

  const chooseMerge = () => ask({
    title: `Merge ${tagDetail.name} into…`,
    body: html`<div class="tag-picker-slot"></div>`,
    setUp: form => tagPicker(form.querySelector('.tag-picker-slot'), {
      tags: () => allTags().filter(t => t.id !== at.tag), placeholder: 'Find a Tag', onPick: t => mergeInto(t.id),
    }),
  });

  const chooseGroup = () => {
    const { id, name, group_id: group } = tagDetail;
    ask({
      title: `Move ${name} to a group`,
      ok: 'Move',
      body: html`<label>Group <select name="group">${groupOptions(group)}</select></label>`,
      submit: async form => { moveTag(id, Number(form.elements.group.value) || null); },
    });
  };

  const chooseTag = (title, names) => ask({
    title,
    body: html`<div class="tag-picker-slot"></div>`,
    setUp: form => tagPicker(form.querySelector('.tag-picker-slot'), {
      tags: () => allTags().filter(t => t.id !== at.tag),
      placeholder: 'Find a Tag, or type a new name',
      onPick: t => { dialog.close(); addTo(t.id, names); },
      onCreate: name => newTag({ names, name }),
    }),
  });

  const deleteTag = () => ask({
    title: `Delete ${tagDetail.name}?`,
    ok: 'Delete Tag',
    danger: true,
    body: html`<p>${count(tagDetail.videos, 'video')} will lose it, and its YouTube tags go back to being unsorted. This can’t be undone.</p>`,
    submit: async () => {
      await request(`/tags/${tagDetail.id}/delete`, {});
      undo = null;
      data = await request('/tags/data');
      await go({ box: 'unsorted' }, { replace: true });
    },
  });

  const newGroup = () => ask({
    title: 'New group',
    ok: 'Create group',
    body: html`<label>Name <input name="name" autocomplete="off" required></label>`,
    submit: async form => { await request('/tags/groups', { name: form.elements.name.value }); undo = null; await reload(); },
  });

  const editGroup = group => ask({
    title: group.name,
    ok: 'Rename',
    body: html`<label>Name <input name="name" value="${group.name}" autocomplete="off" required></label>
      <p>Deleting the group keeps its Tags; they become ungrouped.
      <button type="button" class="secondary-btn" data-act="group-delete" data-id="${group.id}">Delete group</button></p>`,
    submit: async form => { await request(`/tags/groups/${group.id}/rename`, { name: form.elements.name.value }); undo = null; await reload(); },
  });

  // --- Drawing ---

  // A link, not a button: Firefox drags a button only by its text.
  const sideTag = t => html`<a href="/tags?tag=${t.id}" class="tag-side-item" data-act="tag" data-tag="${t.id}" title="${count(t.videos, 'video')}" draggable="true"
    aria-current="${at.tag === t.id ? 'page' : 'false'}"><span>${t.name}</span><span class="tag-count">${t.videos.toLocaleString('en-US')}</span></a>`;

  function drawSide() {
    const { unsorted, ignored, groups, ungrouped } = data.sidebar;
    document.querySelector('[data-count=tags]').textContent = allTags().length.toLocaleString('en-US');
    const focused = side.contains(document.activeElement) && document.activeElement.dataset;
    const box = (name, label, n) => html`<button type="button" class="tag-side-item" data-act="box" data-box="${name}"
      aria-current="${at.box === name ? 'page' : 'false'}"><span>${label}</span><span class="tag-count">${n.toLocaleString('en-US')}</span></button>`;
    side.innerHTML = html`${box('unsorted', 'Unsorted', unsorted)}${box('ignored', 'Ignored', ignored)}
      ${groups.map(g => html`<details data-group="${g.id}" ${folded.has(g.id) ? '' : html`open`}><summary><span>${g.name}</span>
        <button type="button" class="tag-group-menu" data-act="group-menu" data-id="${g.id}" aria-label="Rename or delete ${g.name}">•••</button></summary>
        ${g.tags.map(sideTag)}</details>`)}
      ${ungrouped.length > 0 && html`<details data-group="0" ${folded.has(0) ? '' : html`open`}><summary><span>Ungrouped</span></summary>${ungrouped.map(sideTag)}
        ${data.ai && groups.length > 0 && html`<button type="button" class="tag-side-action" data-act="suggest-groups" ${asking ? html`disabled` : ''}>Suggest groups</button>`}</details>`}
      <div class="tag-side-new"><button type="button" class="tag-side-action" data-act="new-tag">+ New Tag</button>
        <button type="button" class="tag-side-action" data-act="new-group">+ New group</button></div>`;
    if (focused?.tag) side.querySelector(`[data-tag="${focused.tag}"]`)?.focus();
    if (focused?.box) side.querySelector(`[data-box="${focused.box}"]`)?.focus();
  }

  /** Drawn on arriving somewhere, and otherwise only its changing parts, so the search box keeps its text. */
  function drawHeader() {
    header.innerHTML = html`<div class="tag-views"></div>
      <input type="search" class="tag-search" value="${search}" autocomplete="off">
      <div class="tag-tools"><label class="tag-all"><input type="checkbox"> <span></span></label><span class="tag-tools-end"></span></div>`;
    drawHeaderParts();
  }

  function drawHeaderParts() {
    const box = header.querySelector('.tag-search');
    const c = tagDetail?.counts;
    header.querySelector('.tag-views').innerHTML = at.box !== 'tag'
      ? html`<h2>${at.box === 'ignored' ? 'Ignored' : 'Unsorted'}</h2>`
      : html`${Object.entries(VIEWS).map(([view, label]) => html`<button type="button" data-act="view" data-view="${view}"
          aria-pressed="${at.view === view}">${label} <span class="tag-count">${c ? c[view].toLocaleString('en-US') : ''}</span></button>`)}`;
    box.placeholder = at.box === 'tag' && at.view === 'could' ? 'Search every YouTube tag' : 'Find in this list';
    box.setAttribute('aria-label', box.placeholder);
    let end = '';
    if (at.box === 'unsorted' && data.unsorted.length) {
      const fresh = data.unsorted.some(r => !r.asked), again = data.unsorted.some(r => !r.suggestion);
      if (!data.ai) end = html`<span class="tag-note">AI suggestions are off. The README says how to turn them on.</span>`;
      else if (asking) end = html`<button type="button" disabled>Asking…</button>`;
      else if (fresh) end = html`<button type="button" data-act="suggest">Suggest Tags</button>`;
      else if (again) end = html`<button type="button" data-act="suggest-again">Suggest again</button>`;
    } else if (at.box === 'tag' && at.view === 'included' && (c?.shared || sharedOnly)) {
      end = html`<button type="button" data-act="shared" aria-pressed="${sharedOnly}">In two Tags <span class="tag-count">${c?.shared ?? 0}</span></button>`;
    }
    header.querySelector('.tag-tools-end').innerHTML = end;
  }

  function rowAction(r) {
    if (at.box === 'ignored') return html`<button type="button" class="tag-row-act" data-act="unignore">Un-ignore</button>`;
    if (at.box === 'tag') {
      if (r.own) return html`<span class="tag-note">always included</span>`;
      if (r.is_tag) return html`<span class="tag-note">is a Tag</span>`;
      return at.view === 'included' ? html`<button type="button" class="tag-row-act" data-act="exclude">Exclude</button>`
        : html`<button type="button" class="tag-row-act" data-act="include">Include</button>`;
    }
    const s = r.suggestion;
    return s ? html`<button type="button" class="tag-row-act" data-act="accept">${
      s.kind === 'tag' ? `✓ ${s.name}` : s.kind === 'new' ? `✓ new: ${s.name}` : 'Ignore'}</button>` : '';
  }

  function rowNote(r) {
    const notes = [];
    if (r.also_in?.length) notes.push(`${at.view === 'included' ? 'also in' : 'in'} ${r.also_in.join(', ')}`);
    if (r.ignored) notes.push('Ignored');
    if (r.excluded) notes.push('Excluded');
    return notes.length ? html`<span class="tag-note">${notes.join(' · ')}</span>` : '';
  }

  function drawRows() {
    const list = shownRows(), drawn = drawAll ? list : list.slice(0, DRAWN);
    const focused = rowsEl.contains(document.activeElement);
    const empty = at.box === 'unsorted' && !search ? 'Nothing to sort. New YouTube tags show up here once two videos have them.'
      : at.view === 'excluded' && !search ? 'Nothing is excluded from this Tag.' : 'Nothing here.';
    rowsEl.innerHTML = html`${drawn.map((r, i) => html`<div class="tag-row" data-i="${i}" ${canPick(r) ? html`draggable="true"` : ''}
        aria-current="${r.name === open}">
        ${canPick(r) ? html`<span class="tag-row-pick" data-hit><input type="checkbox" aria-label="Select ${r.name}"></span>` : html`<span></span>`}
        <span class="tag-row-text"><button type="button" class="tag-row-name" data-act="open">${r.name}</button>
          <span class="tag-count">${count(r.videos, 'video')}</span>${rowNote(r)}</span>
        ${rowAction(r)}</div>`)}
      ${drawn.length < list.length && html`<button type="button" class="tag-show-all" data-act="show-all">Show all ${list.length.toLocaleString('en-US')}</button>`}
      ${!list.length && html`<p class="tag-note tag-empty">${empty}</p>`}`;
    if (focused) rowsEl.querySelector('[aria-current=true] .tag-row-name')?.focus();
    drawPicks();
  }

  function drawPicks() {
    const list = shownRows(), can = list.filter(canPick);
    for (const el of rowsEl.querySelectorAll('.tag-row')) {
      const box = el.querySelector('input'), is = picked.has(list[el.dataset.i].name);
      el.classList.toggle('tag-row--picked', is);
      if (box) box.checked = is;
    }
    const all = header.querySelector('.tag-all'), box = all.querySelector('input'), n = can.filter(r => picked.has(r.name)).length;
    all.hidden = !can.length;
    // The server lists at most this many matches from every YouTube tag.
    const cut = at.box === 'tag' && at.view === 'could' && search && list.length >= 500;
    all.querySelector('span').textContent = `Select ${cut ? 'the first' : 'all'} ${can.length.toLocaleString('en-US')}`;
    box.checked = n > 0 && n === can.length;
    box.indeterminate = n > 0 && n < can.length;

    const b = (act, label) => html`<button type="button" data-act="${act}">${label}</button>`;
    bulk.innerHTML = !picked.size ? '' : html`<strong>${picked.size.toLocaleString('en-US')} selected</strong>
      ${at.box === 'tag' && at.view !== 'included' && b('bulk-include', 'Include')}
      ${at.box === 'tag' && at.view !== 'excluded' && b('bulk-exclude', 'Exclude')}
      ${b('bulk-move', at.box === 'tag' ? 'Move to…' : 'Add to Tag…')}
      ${at.box === 'ignored' ? b('bulk-unignore', 'Un-ignore') : b('bulk-ignore', 'Ignore')}
      ${b('bulk-clear', 'Clear')}`;
  }

  function whyText(v) {
    if (v.edit === 'removed') return 'removed by you';
    if (!v.shown) return '';
    return v.via.length ? `has ${listed(v.via)}` : 'added by you';
  }

  function drawVideos() {
    const el = pane.querySelector('.tag-pane-videos');
    if (!el) return;
    const rows = vids.key === vidKey() ? vids.rows : null;
    if (!rows?.length) { el.innerHTML = ''; return; }
    const inTag = at.box === 'tag', can = rows.filter(canPickVideo), drawn = vids.all ? rows : rows.slice(0, DRAWN_VIDEOS);
    el.innerHTML = html`<h3>${count(rows.length, 'video')} with this ${open === null ? 'Tag' : 'YouTube tag'}</h3>
      ${can.length > 0 && html`<label class="tag-all tag-all-videos"><input type="checkbox"> Select all ${can.length.toLocaleString('en-US')}</label>`}
      <div class="tag-videos">${drawn.map((v, i) => html`<figure class="tag-video" data-v="${i}" data-hit>
        ${v.thumbnail_url ? html`<img src="${v.thumbnail_url}" alt="" loading="lazy">` : html`<div class="no-thumb"></div>`}
        ${inTag && canPickVideo(v) && html`<input type="checkbox" aria-label="Select ${v.title || v.video_id}">`}
        <figcaption>${v.title || v.video_id}</figcaption>${inTag && html`<span class="tag-note">${whyText(v)}</span>`}</figure>`)}</div>
      ${drawn.length < rows.length && html`<button type="button" class="tag-show-all" data-act="show-all-videos">Show all ${rows.length.toLocaleString('en-US')}</button>`}
      <div class="tag-video-bar" role="toolbar" aria-label="Selected videos"></div>`;
    drawVideoPicks();
  }

  const canPickVideo = v => at.box === 'tag' && (v.shown || v.edit === 'removed');

  function drawVideoPicks() {
    const el = pane.querySelector('.tag-pane-videos'), all = el.querySelector('.tag-all-videos input');
    if (!all) return;
    for (const fig of el.querySelectorAll('.tag-video')) {
      const box = fig.querySelector('input'), is = vidPicks.has(vids.rows[fig.dataset.v].video_id);
      fig.classList.toggle('tag-video--picked', is);
      if (box) box.checked = is;
    }
    all.checked = vidPicks.size > 0 && vidPicks.size === vids.rows.filter(canPickVideo).length;
    all.indeterminate = vidPicks.size > 0 && !all.checked;
    const chosen = vids.rows.filter(v => vidPicks.has(v.video_id)), tag = tagNamed(at.tag);
    el.querySelector('.tag-video-bar').innerHTML = !chosen.length ? '' : html`<strong>${chosen.length.toLocaleString('en-US')} selected</strong>
      ${chosen.some(v => v.shown) && html`<button type="button" data-act="videos-remove">Remove ${tag}</button>`}
      ${chosen.some(v => v.edit === 'removed') && html`<button type="button" data-act="videos-put-back">Put back ${tag}</button>`}
      <button type="button" data-act="videos-clear">Clear</button>`;
  }

  function pickVideo(fig, shift) {
    const i = Number(fig.dataset.v), v = vids.rows[i];
    if (!canPickVideo(v)) return;
    const on = !vidPicks.has(v.video_id), from = vids.rows.findIndex(r => r.video_id === vidAnchor);
    const range = shift && from >= 0 ? vids.rows.slice(Math.min(i, from), Math.max(i, from) + 1).filter(canPickVideo) : [v];
    range.forEach(r => on ? vidPicks.add(r.video_id) : vidPicks.delete(r.video_id));
    vidAnchor = v.video_id;
    drawVideoPicks();
  }

  function effectText(d) {
    const tag = tagDetail?.name ?? tagNamed(at.tag);
    if (d.is_tag) return 'This is a Tag. To combine the two, open it and merge it into this one.';
    if (d.included) {
      if (!d.videos) return 'No video in your library has it now.';
      const lose = d.effect ? `If you exclude it, ${count(d.effect, 'video')} will no longer have ${tag}.`
        : `If you exclude it, no video loses ${tag}.`;
      if (vids.key !== vidKey() || !vids.rows) return lose;
      const kept = vids.rows.filter(v => v.shown).map(v => ({ ...v, via: v.via.filter(n => n !== d.name) }));
      const byTag = kept.filter(v => v.via.length), byHand = kept.filter(v => !v.via.length && v.edit === 'added').length;
      const others = {};
      byTag.forEach(v => v.via.forEach(n => { others[n] = (others[n] ?? 0) + 1; }));
      const names = Object.keys(others).sort((a, b) => others[b] - others[a]).map(n => `“${n}”`);
      const videos = n => count(n, d.effect ? 'other video' : 'video');
      const has = byTag.length === 1 ? `it also has ${names.length === 2 ? names.join(' and ') : listed(names)}`
        : names.length === 1 ? `they also have ${names[0]}` : `each also has at least one of ${listed(names)}`;
      return `${lose}${byTag.length ? ` ${videos(byTag.length)} will keep it, because ${has}.` : ''}${
        byHand ? ` ${videos(byHand)} will keep it because you added it by hand.` : ''}`;
    }
    const others = d.included_by.map(t => t.name).join(' and ');
    return `${d.effect ? `If you include it, ${count(d.effect, 'more video')} will have ${tag}.` : `If you include it, no more videos will have ${tag}.`}${
      others ? ` ${others} will stop including it.` : ''}`;
  }

  function drawPane() {
    if (open === null && at.box !== 'tag') { pane.innerHTML = ''; paneKey = null; return; }
    if (open === null) { paneKey = null; drawTag(); return; }
    const row = openRow(), d = detail?.name === open ? detail : null;
    const key = [at.box, at.tag, at.view, open].join('|');
    if (paneKey !== key) {  // else keep the picker, which may have been typed into
      paneKey = key;
      pane.innerHTML = html`${at.box === 'tag' && html`<button type="button" class="tag-back" data-act="back">← ${tagNamed(at.tag)}</button>`}
        <p class="tag-note"></p><h2>${open}</h2><p class="tag-effect"></p>
        <div class="tag-choices"></div>${at.box === 'unsorted' && html`<div class="tag-picker-slot"></div>`}
        <div class="tag-pane-videos"></div><div class="tag-pane-more"></div>`;
      const slot = pane.querySelector('.tag-picker-slot');
      const name = open;
      if (slot) {
        tagPicker(slot, {
          tags: allTags, placeholder: 'Another Tag, or a new one ( / )',
          onPick: t => addTo(t.id, [name]), onCreate: wanted => newTag({ names: [name], name: wanted }),
        });
      }
      pane.scrollTop = 0;
    }
    const n = d?.videos ?? row?.videos;
    pane.querySelector('.tag-note').textContent = n === undefined ? 'YouTube tag' : `YouTube tag on ${count(n, 'video')}`;
    const b = (act, label, primary) => html`<button type="button" class="${primary ? 'primary-btn' : 'secondary-btn'}" data-act="${act}">${label}</button>`;
    let buttons;
    if (at.box === 'unsorted') {
      buttons = html`${choices().map((c, i) => html`<button type="button" class="${c.suggestion ? 'primary-btn' : 'secondary-btn'}" data-act="choice" data-i="${i}">
          ${c.tag ? c.tag.name : c.suggestion.kind === 'ignore' ? 'Ignore' : `${c.suggestion.kind === 'new' ? 'new: ' : ''}${c.suggestion.name}`}
          <kbd>${c.suggestion ? 'Enter' : i + 1}</kbd></button>`)}
        <button type="button" class="secondary-btn" data-act="ignore">Ignore <kbd>I</kbd></button>
        <button type="button" class="secondary-btn" data-act="skip">Skip <kbd>S</kbd></button>`;
    } else if (at.box === 'ignored') {
      buttons = html`${b('unignore', 'Un-ignore', true)}${b('move', 'Add to Tag…')}`;
    } else if (d && !d.is_tag && !row?.own) {
      pane.querySelector('.tag-effect').textContent = effectText(d);
      buttons = html`${d.included ? b('exclude', `Exclude from ${tagNamed(at.tag)}`, true) : b('include', `Include in ${tagNamed(at.tag)}`, true)}
        ${b('move', 'Move to…')}${b('ignore', 'Ignore')}`;
    } else {
      pane.querySelector('.tag-effect').textContent = d?.is_tag && !row?.own ? effectText(d) : row?.own ? 'The Tag’s own name is always included.' : '';
      buttons = '';
    }
    pane.querySelector('.tag-choices').innerHTML = html`${buttons}`;
    pane.querySelector('.tag-pane-more').innerHTML = !d ? '' : html`${d.related.length > 0 && html`<h3>Often on the same videos</h3><p class="tag-note">${d.related.join(', ')}</p>`}`;
    drawVideos();
  }

  function drawTag() {
    const t = tagDetail;
    if (!t) { pane.innerHTML = ''; return; }
    const removed = t.edits.filter(e => e.kind === 'removed').length;
    const edits = allEdits === t.id ? t.edits : t.edits.slice(0, DRAWN_EDITS);
    const hadKeyboard = document.activeElement?.matches('.tag-pane [data-act=menu]');
    const group = data.sidebar.groups.find(g => g.id === t.group_id);
    pane.innerHTML = html`<div class="tag-pane-heading"><h2>${t.name}</h2>
        <button type="button" class="more-btn" data-act="menu" aria-haspopup="menu" aria-expanded="false" aria-label="Actions for ${t.name}">•••</button></div>
      <p class="tag-tag-line">${count(t.videos, 'video')}${group && ` · ${group.name}`}</p>
      ${t.videos === 0 && html`<p class="tag-empty-why">No video has this Tag. ${removed
        ? `You removed it from ${count(removed, 'video')} by hand, listed below. New videos can still get it.` : t.counts.included
        ? 'None of the YouTube tags it includes is on a video in your library now.'
        : `It includes only its own name, so it fills when a video arrives that YouTube tagged “${t.name}”.`}
        ${!removed && 'Include something else, or delete it if you don’t need it.'}
        ${t.counts.could > 0 && at.view !== 'could' && html`<button type="button" class="secondary-btn" data-act="view" data-view="could">See what it could include</button>`}</p>`}
      ${t.edits.length > 0 && html`<h3>Changed by hand</h3><ul class="tag-edits">${edits.map(e => html`<li>
        <span>${e.kind === 'added' ? 'Added to' : 'Removed from'} “${e.title || e.video_id}”</span>
        <button type="button" class="secondary-btn" data-act="clear-edit" data-video="${e.video_id}">Undo my edit</button></li>`)}</ul>
        ${edits.length < t.edits.length && html`<button type="button" class="tag-show-all" data-act="show-all-edits">Show all ${t.edits.length.toLocaleString('en-US')}</button>`}`}
      <div class="tag-pane-videos"></div>`;
    if (hadKeyboard) pane.querySelector('[data-act=menu]').focus({ preventScroll: true });
    drawVideos();
  }

  function render() {
    drawSide();
    drawHeaderParts();
    drawRows();
    drawPane();
  }

  // --- What the user does ---

  const picks = () => [...picked];
  const ACTIONS = {
    cancel: () => dialog.close(),
    box: el => go({ box: el.dataset.box }),
    tag: el => go({ box: 'tag', tag: Number(el.dataset.tag) }),
    view: el => go({ box: 'tag', tag: at.tag, view: el.dataset.view }),
    open: (el, name) => { open = name; detail = null; render(); loadDetail(); },
    back: () => { open = detail = null; render(); loadDetail(); },
    shared: () => { sharedOnly = !sharedOnly; render(); },
    'show-all-videos': () => { vids.all = true; drawVideos(); },
    'videos-remove': () => editVideos('remove_from_videos', (tag, n) => `Removed ${tag} from ${n}`),
    'videos-put-back': () => editVideos('put_back_on_videos', (tag, n) => `Put ${tag} back on ${n}`),
    'videos-clear': () => { vidPicks.clear(); drawVideoPicks(); },
    'show-all': () => { drawAll = true; drawRows(); },
    suggest: () => suggest(false),
    'suggest-again': () => suggest(true),
    'suggest-groups': suggestGroups,
    'new-tag': () => newTag(),
    'new-group': newGroup,
    'group-menu': el => editGroup(data.sidebar.groups.find(g => g.id === Number(el.dataset.id))),
    'group-delete': async el => {
      dialog.close();
      undo = null;
      if (await write(() => request(`/tags/groups/${el.dataset.id}/delete`, {}))) say('Deleted the group');
    },
    accept: (el, name) => accept(rows.find(r => r.name === name)),
    choice: el => choices()[el.dataset.i]?.choose(),
    skip,
    include: (el, name) => addTo(at.tag, [name]),
    exclude: (el, name) => exclude([name]),
    ignore: (el, name) => ignore([name]),
    unignore: (el, name) => unignore([name]),
    move: (el, name) => chooseTag(`${at.box === 'tag' ? 'Move' : 'Add'} “${name}” to…`, [name]),
    'bulk-include': () => addTo(at.tag, picks()),
    'bulk-exclude': () => exclude(picks()),
    'bulk-ignore': () => ignore(picks()),
    'bulk-unignore': () => unignore(picks()),
    'bulk-move': () => chooseTag(`${at.box === 'tag' ? 'Move' : 'Add'} ${quoted(picks())} to…`, picks()),
    'bulk-clear': () => { picked.clear(); drawPicks(); },
    menu: el => openMenu(el, [
      { label: 'Rename', icon: 'pencil', act: renameTag },
      { label: 'Merge into…', icon: 'merge', act: chooseMerge },
      ...(data.sidebar.groups.length ? [{ label: 'Move to group…', icon: 'folder', act: chooseGroup }] : []),
      'line',
      { label: 'Delete Tag', icon: 'trash', danger: true, act: deleteTag },
    ]),
    'merge-into': el => mergeInto(Number(el.dataset.id)),
    'clear-edit': el => editVideos('forget_edits', () => 'Undid your edit', [el.dataset.video]),
    'show-all-edits': () => { allEdits = at.tag; drawTag(); },
  };

  function pick(box, name, shift) {
    const list = shownRows(), i = list.findIndex(r => r.name === name), from = list.findIndex(r => r.name === anchor);
    const range = shift && from >= 0 ? list.slice(Math.min(i, from), Math.max(i, from) + 1).filter(canPick) : [list[i]];
    range.forEach(r => box.checked ? picked.add(r.name) : picked.delete(r.name));
    anchor = name;
    drawPicks();
  }

  on(root, 'click', e => {
    const rowEl = e.target.closest('.tag-row'), name = rowEl ? shownRows()[rowEl.dataset.i].name : open;
    const near = e.target.closest('.tag-row-pick');  // the box, or close enough
    if (near) {
      const box = near.querySelector('input');
      if (e.target !== box) box.checked = !box.checked;
      pick(box, name, e.shiftKey);
      return;
    }
    if (e.target.matches('.tag-all-videos input')) {
      const all = vids.rows.filter(canPickVideo).map(v => v.video_id);
      vidPicks = new Set(e.target.checked ? all : []);
      drawVideoPicks();
      return;
    }
    const fig = e.target.closest('.tag-video');  // anywhere on it
    if (fig) { pickVideo(fig, e.shiftKey); return; }
    if (e.target.matches('.tag-all input')) {
      shownRows().filter(canPick).forEach(r => e.target.checked ? picked.add(r.name) : picked.delete(r.name));
      drawPicks();
      return;
    }
    const el = e.target.closest('button[data-act], a[data-act]');
    if (el) {
      if (el.matches('a') && (e.metaKey || e.ctrlKey || e.shiftKey)) return;  // open it in a new tab
      e.preventDefault();  // a button in a <summary> mustn't fold the group too
      ACTIONS[el.dataset.act](el, name);
      return;
    }
    const summary = e.target.closest('summary');
    if (summary) {
      e.preventDefault();
      const id = Number(summary.parentElement.dataset.group);
      if (!folded.delete(id)) folded.add(id);
      drawSide();
    } else if (rowEl) {
      ACTIONS.open(rowEl, name);
    }
  });

  on(root, 'input', e => {
    if (!e.target.matches('.tag-search')) return;
    search = e.target.value;
    clearTimeout(searchTimer);
    searchTimer = setTimeout(() => { drawAll = false; if (!waiting) reload({ everything: false }); }, at.box === 'unsorted' ? 0 : 200);
  });

  on(document, 'keydown', e => {
    if (dialog.open || e.metaKey || e.ctrlKey || e.altKey || e.defaultPrevented) return;
    if (e.target.closest?.('[role=menu]')) return;
    const field = e.target.closest?.('input, textarea, select');
    if (field && field.type !== 'checkbox') return;
    if (e.repeat) return;  // a held key would work through rows unseen
    const key = e.key.toLowerCase(), sorting = at.box === 'unsorted' && open !== null && !picked.size;
    if (key === 'escape') {
      if (vidPicks.size) ACTIONS['videos-clear'](); else if (picked.size) ACTIONS['bulk-clear'](); else if (at.box === 'tag' && open !== null) ACTIONS.back();
    } else if (key === 'u') {
      undoLast();
    } else if (key === '/') {
      (pane.querySelector('.tag-picker input') ?? header.querySelector('.tag-search')).focus();
    } else if (key === 'enter' && sorting && !e.target.closest?.('button:not(.tag-row-name), a, summary')) {
      accept(openRow());
    } else if (['1', '2', '3'].includes(key) && sorting) {
      choices()[key - 1]?.choose();
    } else if (key === 's' && sorting) {
      skip();
    } else if (key === 'i' && at.box === 'unsorted' && (picked.size || open !== null)) {
      ignore(picked.size ? picks() : [open]);
    } else {
      return;
    }
    e.preventDefault();
  });

  // --- Dragging. Everything here can also be done with a button. ---

  /** What dropping here would do, or null. */
  function dropOn(target) {
    const tagEl = target.closest?.('.tag-side [data-tag]'), groupEl = target.closest?.('.tag-side details');
    if (!dragging || !(tagEl || groupEl)) return null;
    const tagId = tagEl && Number(tagEl.dataset.tag), groupId = groupEl && (Number(groupEl.dataset.group) || null);
    if (dragging.tag) {
      return groupOf(dragging.tag) === groupId ? null : { el: groupEl, run: () => moveTag(dragging.tag, groupId) };
    }
    const { names } = dragging;
    if (tagEl) {
      return tagId === at.tag && at.view === 'included' ? null : { el: tagEl, run: () => addTo(tagId, names) };
    }
    return target.closest('summary') ? { el: groupEl, run: () => newTag({ names, groupId }) } : null;
  }
  const unmark = () => root.querySelectorAll('.tag-drop').forEach(el => el.classList.remove('tag-drop'));

  on(root, 'dragstart', e => {
    const rowEl = e.target.closest?.('.tag-row'), tagEl = e.target.closest?.('.tag-side [data-tag]');
    if (rowEl) {
      const { name } = shownRows()[rowEl.dataset.i];
      dragging = { names: picked.has(name) ? picks() : [name] };
      if (dragging.names.length > 1) {
        const badge = Object.assign(document.createElement('div'), { className: 'tag-drag-badge', textContent: quoted(dragging.names) });
        document.body.append(badge);
        e.dataTransfer.setDragImage(badge, 0, 0);
        setTimeout(() => badge.remove());
      }
    } else if (tagEl) {
      dragging = { tag: Number(tagEl.dataset.tag) };
    } else {
      return;
    }
    e.dataTransfer.effectAllowed = 'move';
    e.dataTransfer.setData('text/plain', dragging.names?.join('\n') ?? tagNamed(dragging.tag));  // Firefox needs some data
  });
  on(root, 'dragover', e => {
    const drop = dropOn(e.target);
    unmark();
    if (!drop) return;
    e.preventDefault();
    drop.el.classList.add('tag-drop');
  });
  on(root, 'drop', e => {
    const drop = dropOn(e.target);
    if (!drop) return;
    e.preventDefault();
    drop.run();
  });
  on(root, 'dragend', () => { dragging = null; unmark(); });

  on(window, 'beforeunload', e => { if (waiting) e.preventDefault(); });
  on(window, 'popstate', goToAddress);
  goToAddress();
  return { stop: () => { listening.abort(); clearTimeout(searchTimer); } };
}

if (typeof module === 'undefined') {
  startTagPage(document.getElementById('tag-page'), JSON.parse(document.getElementById('tag-page-data').textContent));
} else {
  module.exports = { startTagPage };
}
