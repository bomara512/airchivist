/* The message at the bottom of the page after a change, with its Undo. */
'use strict';

if (typeof module !== 'undefined') Object.assign(globalThis, require('./tag-shared.js'));

let noticeTimer, inTurnQueue = Promise.resolve();

/** Show a message for 6 seconds, longer while it is being pointed at. It replaces the last one,
 * and that one's Undo. `undo` may throw: then it says why, and can be tried again. */
function say(message, undo) {
  const notice = document.getElementById('card-notice');
  const clear = () => {
    if (notice.matches(':hover, :focus-within')) noticeTimer = setTimeout(clear, 1000);
    else notice.innerHTML = '';
  };
  clearTimeout(noticeTimer);
  notice.innerHTML = message && html`<div><span>${message}</span>${!!undo && html`<button type="button">Undo</button>`}</div>`;
  if (!message) return;
  noticeTimer = setTimeout(clear, 6000);
  notice.querySelector('button')?.addEventListener('click', () => inTurn(async () => {
    try {
      await undo();
    } catch (err) {
      say(err.message, undo);
      return;
    }
    say('Undone');
  }), { once: true });
}

/** Run one job at a time, in the order asked, so that two quick clicks end where the last one meant. */
function inTurn(job) {
  inTurnQueue = inTurnQueue.then(job).catch(err => say(err.message));
  return inTurnQueue;
}

if (typeof module !== 'undefined') module.exports = { say, inTurn };
