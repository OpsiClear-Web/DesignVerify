'use strict';

// Track the actual addition, not just a count or a position in the field list.
function mappingPractice({ links, fixed, target, restart, swap, rowsMoved }) {
  const progress = document.getElementById('practice-progress');
  const retry = document.getElementById('restart');
  const prompt = progress.textContent;
  const amount = swap ? 'Sales / Amount' : 'Amount';
  const current = () => links.length === 2 && fixed(links[0]) && target(links[1]) ? links[1] : null;
  let verified = null;

  function show(step, text) {
    if (progress.dataset.step !== step) {
      progress.dataset.step = step;
      progress.textContent = text;
    }
    // Undo restores a connection, not the order of the input rows.
    retry.hidden = step !== 'done' && !rowsMoved?.();
  }

  function update(removed) {
    if (links.length === 1 && fixed(links[0])) {
      const complete = verified !== null && removed === verified && target(removed);
      verified = null;
      if (complete) {
        show('done', `Complete. Undo removed Total → ${amount}. Only ID → Reference remains.`);
        retry.focus();
      } else if (swap && removed && target(removed)) {
        show('early', 'You undid the link before the swap. Reconnect Total to Sales / Amount, then choose Swap amount rows.');
      } else {
        show('start', prompt);
      }
      return complete;
    }
    const pair = current();
    if (links.length > 2) {
      show('extra', 'You added two links. Choose Undo to remove the latest one, then check the remaining link.');
    } else if (!pair) {
      show('correct', `That link doesn’t match the task. Choose Undo, then connect Orders Total to Ledger ${amount}.`);
    } else if (swap && verified !== pair) {
      show('swap', 'From Orders Total to Ledger Sales / Amount. Choose Swap amount rows and check which input stays connected.');
    } else {
      verified = pair;
      show('undo', swap
        ? 'The rows moved. Total still feeds Sales / Amount, not Returns / Amount. Choose Undo to remove just that link.'
        : 'From Orders Total to Ledger Amount. Check the direction in Connections, then choose Undo to remove just that link.');
    }
    return false;
  }

  if (swap) {
    document.getElementById('reorder').onclick = () => {
      const before = current();
      swap();
      if (before && before === current()) verified = before;
      update();
    };
  }
  retry.onclick = () => {
    restart();
    update();
  };
  return update;
}
