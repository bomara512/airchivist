const { startPage, refreshCounts } = require('../../webapp/static/page.js');

const $ = s => document.querySelector(s);
let page;

beforeEach(() => {
  localStorage.clear();
  delete document.documentElement.dataset.theme;
  document.body.innerHTML = `
    <b data-count="favorites">1</b><b data-count="tags">1</b>
    <select id="theme"><option value="system"></option><option value="light"></option><option value="dark"></option></select>
    <dialog id="delete-dialog"><h2></h2><p></p><button value="cancel"></button><button value="delete"></button></dialog>`;
  const dialog = $('dialog');  // jsdom has no dialogs to show
  dialog.showModal = () => { dialog.open = true; };
  dialog.close = () => { dialog.open = false; };
  global.fetch = jest.fn();
  page = startPage();
});
afterEach(() => { page.stop(); delete global.fetch; delete window.confirmDelete; });

function choose(theme) {
  $('#theme').value = theme;
  $('#theme').dispatchEvent(new Event('change', { bubbles: true }));
}

test('the theme is applied and remembered, and System forgets it', () => {
  expect($('#theme').value).toBe('system');
  choose('dark');
  expect(document.documentElement.dataset.theme).toBe('dark');
  expect(localStorage.getItem('theme')).toBe('dark');
  page.stop();
  page = startPage();
  expect($('#theme').value).toBe('dark');
  choose('system');
  expect(document.documentElement.dataset.theme).toBeUndefined();
  expect(localStorage.getItem('theme')).toBeNull();
});

test('refreshing fills the counts in the menu', async () => {
  fetch.mockResolvedValue({ ok: true, json: async () => ({ favorites: 1234, tags: 0 }) });
  await refreshCounts();
  expect($('[data-count=favorites]').textContent).toBe('1,234');
  expect($('[data-count=tags]').textContent).toBe('0');
});

test('counts stay as they were when Airchivist can’t be reached', async () => {
  fetch.mockRejectedValue(new TypeError());
  await refreshCounts();
  expect($('[data-count=favorites]').textContent).toBe('1');
});

describe('deleting', () => {
  let onConfirm;
  beforeEach(() => {
    onConfirm = jest.fn();
    window.confirmDelete({ title: 'Delete it?', text: '<b>Gone</b>', onConfirm });
  });

  test('asks, showing the text as text', () => {
    expect($('dialog').open).toBe(true);
    expect($('dialog h2').textContent).toBe('Delete it?');
    expect($('dialog p').textContent).toBe('<b>Gone</b>');
    expect(onConfirm).not.toHaveBeenCalled();
  });

  test('happens once, after a yes', () => {
    $('[value=delete]').click();
    $('[value=delete]').click();
    expect(onConfirm).toHaveBeenCalledTimes(1);
    expect($('dialog').open).toBe(false);
  });

  test.each(['button', 'Escape', 'outside'])('is called off with %s', how => {
    if (how === 'button') $('[value=cancel]').click();
    if (how === 'Escape') { $('dialog').open = false; $('dialog').dispatchEvent(new Event('close')); }
    if (how === 'outside') $('dialog').click();
    expect($('dialog').open).toBe(false);
    $('[value=delete]').click();
    expect(onConfirm).not.toHaveBeenCalled();
  });
});
