'use strict';

// Track the actual addition, not just a count or a position in the field list.
function mappingPractice({ links, fixed, target, restart, swap, rowsMoved, state }) {
  const progress = document.getElementById('practice-progress');
  const retry = document.getElementById('restart');
  const texts = {
    start: progress.textContent,
    swap: 'Total in Orders now feeds Sales / Amount in Ledger. Choose Swap amount rows and check which input stays connected.',
    undo: 'The rows moved. Total in Orders still feeds Sales / Amount in Ledger, not Returns / Amount. Choose Undo to remove just that connection.',
    done: 'Complete. Undo removed the connection from Total in Orders to Sales / Amount in Ledger. ID in Orders is still connected to Reference in Ledger.',
    early: 'You undid the connection before the swap. Reconnect Total in Orders to Sales / Amount in Ledger, then choose Swap amount rows.',
    correct: 'That connection doesn’t match the task. Choose Undo, then connect Total in Orders to Sales / Amount in Ledger.',
    extra: 'You added two connections. Choose Undo to remove the latest one, then check the one that remains.'
  };
  const current = () => links.length === 2 && fixed(links[0]) && target(links[1]) ? links[1] : null;
  let verified = null;

  // Invisible copies keep room for the longest step, so that the editor below never moves.
  const rooms = document.createElement('div');
  rooms.className = 'rooms';
  rooms.append(...Object.values(texts).map(text => Object.assign(document.createElement('p'), { textContent: text })));
  progress.after(rooms);

  function show(step) {
    if (progress.dataset.step !== step) {
      progress.dataset.step = step;
      progress.textContent = texts[step];
    }
    // Undo restores a connection, not the order of the input rows.
    retry.hidden = step !== 'done' && !rowsMoved();
    save();
  }

  function save() {
    window.practiceState?.save({ editor: state(), step: progress.dataset.step, verified: verified !== null });
  }

  function resume(saved) {
    verified = saved?.verified ? current() : null;
    show(saved?.step ?? 'start');
  }

  function update(removed) {
    if (links.length === 1 && fixed(links[0])) {
      const complete = verified !== null && removed === verified && target(removed);
      verified = null;
      if (complete) {
        show('done');
        // Not to Restart: a key held a moment too long would press it.
        progress.focus();
      } else if (removed && target(removed)) {
        show('early');
      } else {
        show('start');
      }
      return complete;
    }
    const pair = current();
    if (links.length > 2) {
      show('extra');
    } else if (!pair) {
      show('correct');
    } else if (verified !== pair) {
      show('swap');
    } else {
      show('undo');
    }
    return false;
  }

  document.getElementById('reorder').onclick = () => {
    const before = current();
    swap();
    if (before && before === current()) verified = before;
    update();
  };
  retry.onclick = () => {
    restart();
    update();
  };
  return { update, save, resume };
}
