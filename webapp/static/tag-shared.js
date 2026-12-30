/* Shared by the tag page and the video cards. */
'use strict';

/* Everything interpolated into html`` is escaped, unless it came from html`` itself. */
class Html { constructor(text) { this.text = text; } toString() { return this.text; } }
const escapeHtml = s => String(s ?? '').replace(/[&<>"']/g, c => `&#${c.charCodeAt(0)};`);
const toHtml = v => v instanceof Html ? v.text : Array.isArray(v) ? v.map(toHtml).join('') : v === false ? '' : escapeHtml(v);
const html = (parts, ...values) => new Html(parts.reduce((out, p, i) => out + toHtml(values[i - 1]) + p));

const count = (n, word) => `${n.toLocaleString('en-US')} ${word}${n === 1 ? '' : 's'}`;

const UNREACHABLE = 'Couldn’t reach Airchivist. Is it still running?';

/** `fetch`, with words for the user if there is no answer. The browser's own differ and don't help. */
async function reach(path, options = {}) {
  try {
    return await fetch(path, options);
  } catch {
    throw new Error(UNREACHABLE);
  }
}

/** Ask for JSON, or send `body` as JSON. */
async function request(path, body) {
  const response = await reach(path, body === undefined ? {} : {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
  });
  let data = {};
  try {
    if (response.status !== 204) data = await response.json();
  } catch {
    if (response.ok) throw new Error(UNREACHABLE);
  }
  if (!response.ok) throw Object.assign(new Error(data.error || 'Something went wrong'), { status: response.status, data });
  return data;
}

/** A box that filters Tags as you type. onPick(tag), or onCreate(name) if given. */
function tagPicker(slot, { tags, placeholder, onPick, onCreate }) {
  slot.innerHTML = html`<div class="tag-picker">
    <input type="text" role="combobox" aria-expanded="false" autocomplete="off" placeholder="${placeholder}" aria-label="${placeholder}">
    <ul role="listbox" hidden></ul></div>`;
  const input = slot.querySelector('input'), list = slot.querySelector('ul');
  let options = [], at = 0;

  function draw() {
    list.innerHTML = html`${options.map((o, i) => html`<li role="option" data-i="${i}" aria-selected="${i === at}">
      ${o.create ? html`Create new Tag “${o.create}”` : o.tag.name}</li>`)}`;
    list.hidden = !options.length;
    input.setAttribute('aria-expanded', String(!!options.length));
  }
  function filter() {
    const q = input.value.trim().toLowerCase();
    const rank = t => t.name === q ? 0 : t.name.startsWith(q) ? 1 : 2;
    options = !q ? [] : tags().filter(t => t.name.includes(q)).sort((a, b) => rank(a) - rank(b)).slice(0, 8).map(tag => ({ tag }));
    if (q && onCreate && !tags().some(t => t.name === q)) options.push({ create: q });
    at = 0;
    draw();
  }
  function choose(option) {
    if (!option) return;
    input.value = '';
    filter();
    if (option.create) onCreate(option.create); else onPick(option.tag);
  }
  input.addEventListener('input', filter);
  input.addEventListener('keydown', e => {
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      at = (at + (e.key === 'ArrowDown' ? 1 : -1) + options.length) % (options.length || 1);
      draw();
    } else if (e.key === 'Enter') {
      choose(options[at]);
    } else if (e.key === 'Escape' && input.value) {
      e.stopPropagation();
      input.value = '';
      filter();
    } else {
      return;
    }
    e.preventDefault();
  });
  list.addEventListener('mousedown', e => e.preventDefault());  // keep the box focused
  list.addEventListener('click', e => choose(options[e.target.closest('li')?.dataset.i]));
}

if (typeof module !== 'undefined') module.exports = { Html, html, count, reach, request, tagPicker };
