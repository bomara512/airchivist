/* The library's search, filter panel and sort. htmx sends the form; this keeps the page around it right. */
'use strict';

const FILTERS = ['tag', 'channel', 'duration', 'opened', 'added_within', 'fetch_status'];

function startFilters() {
  const listening = new AbortController();
  const on = (el, type, fn) => el.addEventListener(type, fn, { signal: listening.signal });
  const form = document.getElementById('filter-form');
  const button = document.getElementById('filters-button');
  const panel = document.getElementById('filter-panel');
  const state = () => JSON.parse(document.getElementById('filter-state').textContent);
  let focusNext = null, countTimer;

  function set(name, value) {
    const control = form.elements[name];
    // Not `control.value = ''` for radio buttons: Chrome ignores it.
    if (control instanceof RadioNodeList) {
      for (const radio of control) radio.checked = radio.value === value;
      return;
    }
    if (value && control.options && ![...control.options].some(o => o.value === value)) {
      control.add(new Option(value, value));  // a tag or channel with no videos now
    }
    control.value = value;
  }

  /** Every choice of each filter, with the element that names it. */
  function choices(name) {
    const control = form.elements[name];
    if (control.options) return [...control.options].map(o => ({ el: o, label: o, on: o.selected }));
    return [...control].map(o => ({ el: o, label: o.parentElement.querySelector('span'), on: o.checked }));
  }

  function showCounts() {
    const { counts, active } = state();
    button.textContent = active ? `Filters (${active})` : 'Filters';
    for (const name of FILTERS) {
      if (!form.elements[name]) continue;
      for (const { el, label, on: chosen } of choices(name)) {
        if (!label.dataset.label) continue;
        const count = counts[name]?.[el.value] ?? 0;
        label.textContent = `${label.dataset.label} (${count.toLocaleString('en-US')})`;
        el.disabled = !count && !chosen;
      }
    }
  }

  function open(yes) {
    panel.hidden = !yes;
    button.setAttribute('aria-expanded', String(yes));
  }

  // Firefox fills a form in again after a reload, with what it had before.
  for (const [name, value] of Object.entries(state().values)) if (form.elements[name]) set(name, value);
  showCounts();

  on(button, 'click', () => open(panel.hidden));
  on(document, 'keydown', e => {
    if (e.key !== 'Escape' || panel.hidden) return;
    open(false);
    button.focus();
  });
  on(document, 'click', e => {
    if (panel.hidden || panel.contains(e.target) || button.contains(e.target)) return;
    open(false);
    // Unless the click was on something that took the focus.
    if (document.activeElement.matches('body, main') || panel.contains(document.activeElement)) button.focus();
  });

  /** Clear these and ask again. The keyboard goes to what then stands where the clicked label did. */
  function clear(names, place) {
    for (const name of names) if (form.elements[name]) set(name, '');
    focusNext = place;
    form.requestSubmit();
  }
  on(document, 'click', e => {
    const label = e.target.closest('[data-remove]');
    if (label) clear([label.dataset.remove], [...form.querySelectorAll('[data-remove]')].indexOf(label));
    else if (e.target.closest('[data-clear]') && !(e.metaKey || e.ctrlKey || e.shiftKey)) {
      e.preventDefault();
      clear(['search', ...FILTERS], 0);
    }
  });

  on(form, 'htmx:configRequest', e => {
    const { parameters } = e.detail;
    for (const [name, value] of Object.entries(parameters)) if (!value) delete parameters[name];
    if (parameters.sort === 'newest') delete parameters.sort;
  });

  // Not the controls' values: the user may have typed or chosen more since this was asked for.
  on(document, 'htmx:afterSettle', () => {
    showCounts();
    if (focusNext === null) return;
    const labels = form.querySelectorAll('[data-remove]');
    (labels[Math.min(focusNext, labels.length - 1)] ?? button).focus();
    focusNext = null;
  });

  on(document, 'cards-changed', () => {
    clearTimeout(countTimer);
    countTimer = setTimeout(() => {
      const query = new URLSearchParams(location.search);
      query.set('part', 'filters');
      htmx.ajax('GET', `/?${query}`, { swap: 'none' });
    });
  });

  return { stop: () => { listening.abort(); clearTimeout(countTimer); } };
}

if (typeof module !== 'undefined') module.exports = { startFilters };
else startFilters();
