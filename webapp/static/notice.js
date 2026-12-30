/* The message at the bottom of the page after a change, with its Undo. */
'use strict';

if (typeof module !== 'undefined') Object.assign(globalThis, require('./tag-shared.js'));

let noticeTimer, inTurnQueue = Promise.resolve();

/** Show a message, longer while it is being pointed at, with `buttons` ({ label, run }). It replaces
 * the last one, and that one's buttons. */
function notify(message, buttons = [], time = 6000) {
  const notice = document.getElementById('card-notice');
  const clear = () => {
    if (notice.matches(':hover, :focus-within')) noticeTimer = setTimeout(clear, 1000);
    else notice.innerHTML = '';
  };
  clearTimeout(noticeTimer);
  notice.innerHTML = message && html`<div><span>${message}</span>${buttons.map(b => html`<button type="button">${b.label}</button>`)}</div>`;
  if (!message) return;
  noticeTimer = setTimeout(clear, time);
  notice.querySelectorAll('button').forEach((el, i) => el.addEventListener('click', buttons[i].run, { once: true }));
}

/** Say what was done. `undo` may throw: then it says why, and can be tried again. */
function say(message, undo) {
  notify(message, undo ? [{ label: 'Undo', run: () => inTurn(async () => {
    try {
      await undo();
    } catch (err) {
      say(err.message, undo);
      return;
    }
    say('Undone');
  }) }] : []);
}

/** Run one job at a time, in the order asked, so that two quick clicks end where the last one meant. */
function inTurn(job) {
  inTurnQueue = inTurnQueue.then(job).catch(err => say(err.message));
  return inTurnQueue;
}

if (typeof module !== 'undefined') module.exports = { notify, say, inTurn };
