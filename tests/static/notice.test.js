const { notify, say, inTurn } = require('../../webapp/static/notice.js');

const $ = s => document.querySelector(s);
const tick = async () => { for (let i = 0; i < 20; i++) await Promise.resolve(); };

beforeEach(() => { jest.useFakeTimers(); document.body.innerHTML = '<div id="card-notice"></div>'; });
afterEach(() => { say(''); jest.useRealTimers(); });

test('a message is text, and goes after 6 seconds with its Undo', () => {
  say('Archived <b>Riffs</b>', async () => {});
  expect($('#card-notice').textContent).toContain('Archived <b>Riffs</b>');
  expect($('#card-notice button').textContent).toBe('Undo');
  jest.advanceTimersByTime(5900);
  expect($('#card-notice button')).not.toBeNull();
  jest.advanceTimersByTime(200);
  expect($('#card-notice').textContent).toBe('');
});

test('without anything to undo there is no button', () => {
  say('Hello');
  expect($('#card-notice button')).toBeNull();
});

test('Undo is for the latest message', async () => {
  const first = jest.fn(), second = jest.fn();
  say('One', first);
  say('Two', second);
  $('#card-notice button').click();
  await tick();
  expect(first).not.toHaveBeenCalled();
  expect(second).toHaveBeenCalledTimes(1);
  expect($('#card-notice').textContent).toBe('Undone');
});

test('a failed Undo says why and can be tried again', async () => {
  const undo = jest.fn().mockRejectedValueOnce(new Error('Not now')).mockResolvedValueOnce();
  say('One', undo);
  $('#card-notice button').click();
  await tick();
  expect($('#card-notice').textContent).toContain('Not now');
  $('#card-notice button').click();
  await tick();
  expect(undo).toHaveBeenCalledTimes(2);
  expect($('#card-notice').textContent).toBe('Undone');
});

test('it stays while the pointer or keyboard is on it', () => {
  say('One', async () => {});
  $('#card-notice button').focus();
  jest.advanceTimersByTime(20000);
  expect($('#card-notice button')).not.toBeNull();
  $('#card-notice button').blur();
  jest.advanceTimersByTime(6100);
  expect($('#card-notice').textContent).toBe('');
});

test('jobs run one at a time, and a failure doesn’t stop the next', async () => {
  const order = [];
  let finish;
  inTurn(() => new Promise((_, fail) => { order.push('a'); finish = () => fail(new Error('Broken')); }));
  inTurn(async () => { order.push('b'); });
  await tick();
  expect(order).toEqual(['a']);
  finish();
  await tick();
  expect(order).toEqual(['a', 'b']);
  expect($('#card-notice').textContent).toBe('Broken');
});

test('other buttons can be offered, for longer', () => {
  const run = jest.fn();
  notify('Excluded it', [{ label: 'Ignore it too', run }], 20000);
  jest.advanceTimersByTime(19000);
  $('#card-notice button').click();
  expect(run).toHaveBeenCalledTimes(1);
  jest.advanceTimersByTime(2000);
  expect($('#card-notice').textContent).toBe('');
});
