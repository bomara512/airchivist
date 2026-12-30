/* On every page: the theme, the counts in the left menu, and asking before a deletion. */
'use strict';

function startPage() {
  const listening = new AbortController();
  const on = (el, type, fn) => el.addEventListener(type, fn, { signal: listening.signal });

  const theme = document.getElementById('theme');
  theme.value = localStorage.getItem('theme') ?? 'system';
  on(theme, 'change', () => {
    if (theme.value === 'system') {
      delete document.documentElement.dataset.theme;
      localStorage.removeItem('theme');
    } else {
      document.documentElement.dataset.theme = theme.value;
      localStorage.setItem('theme', theme.value);
    }
  });

  const dialog = document.getElementById('delete-dialog');
  let onConfirm = null;
  window.confirmDelete = ask => {
    dialog.querySelector('h2').textContent = ask.title;
    dialog.querySelector('p').textContent = ask.text;
    onConfirm = ask.onConfirm;
    dialog.showModal();
  };
  function answer(yes) {
    const confirmed = yes && onConfirm;
    onConfirm = null;
    dialog.close();
    if (confirmed) confirmed();
  }
  on(dialog, 'click', e => {
    if (e.target === dialog) answer(false);  // the page behind it
    else if (e.target.value) answer(e.target.value === 'delete');
  });
  on(dialog, 'close', () => { onConfirm = null; });  // Escape

  return { stop: () => listening.abort() };
}

/** After a change. Not worth a message if it fails: the next page load corrects them. */
async function refreshCounts() {
  let counts;
  try {
    counts = await (await fetch('/counts')).json();
  } catch {
    return;
  }
  for (const el of document.querySelectorAll('[data-count]')) {
    if (el.dataset.count in counts) el.textContent = counts[el.dataset.count].toLocaleString('en-US');
  }
}

if (typeof module !== 'undefined') module.exports = { startPage, refreshCounts };
else startPage();
