// A practice step, kept for this tab. A page script that uses it loads this file just before itself.
window.practiceState = (() => {
  const key = `practice:${location.pathname}`;
  // Reading or writing throws when the browser blocks storage. The practice then works without it.
  const attempt = action => {
    try { return action(); } catch { return null; }
  };
  return {
    load: () => attempt(() => JSON.parse(sessionStorage.getItem(key))),
    save: state => { attempt(() => sessionStorage.setItem(key, JSON.stringify(state))); },
    clear: () => { attempt(() => sessionStorage.removeItem(key)); }
  };
})();

// One press can put another control under the finger, or move the focus to one. The rest of a double press isn't for it,
// and a held Enter counts once. The same link with a new address counts as another control. So does the same button once
// the press has moved the focus: a second press would replace an answer nobody has read yet. Buttons with data-step, such
// as Next, are there to be pressed again and again.
window.pressGuard = (() => {
  const doublePress = 500; // The usual double-click time, in ms.
  const controls = 'a, button, summary, input, select, textarea';
  let last = null, stray = false;

  const soon = event => last && event.timeStamp - last.time < doublePress;
  function under({ clientX: x, clientY: y }) {
    const { left, right, top, bottom } = last.box;
    return !last.byKey && x >= left && x <= right && y >= top && y <= bottom;
  }
  function answered() { if (last) last.focused = document.activeElement; }

  addEventListener('click', event => {
    if (!event.isTrusted) return;
    const control = event.target.closest('label')?.control ?? event.target.closest(controls);
    if (!control) return;
    const byKey = event.detail === 0, href = control.getAttribute('href');
    if (soon(event) && (control !== last.control || href !== last.href || last.moved && !('step' in control.dataset)) && byKey === last.byKey
        && (byKey ? control === last.focused : under(event))) {
      last.time = event.timeStamp;
      event.preventDefault();
      event.stopImmediatePropagation();
      return;
    }
    last = { control, href, byKey, time: event.timeStamp, box: control.getBoundingClientRect(), before: document.activeElement };
  }, true);
  // The page has handled the press by now, so this is where it left the focus.
  addEventListener('click', event => {
    if (!event.isTrusted) return;
    answered();
    if (last?.time === event.timeStamp) last.moved = last.focused !== last.before;
  });
  addEventListener('pointerdown', event => { stray = soon(event) && under(event); }, true);

  addEventListener('keydown', event => {
    stray = false;
    if (event.key === 'Enter' && event.repeat && event.target.matches(controls) && !event.target.matches('textarea')) event.preventDefault();
  }, true);

  return {
    // A page that moves the focus later than the press says so once it has.
    answered,
    // Whether the pointer last went down for the rest of a double press. Such a press mustn't close a dialog either.
    get stray() { return stray; }
  };
})();

(() => {
  const sources = new URLSearchParams(location.search).getAll('from');
  if (sources.length !== 1) return;
  const from = sources[0];
  // Only guide section IDs, including the optional product and example variant.
  const section = /^(?:(?:ehr|shop|studio)-)?(?:journey(?:-[a-z0-9]+)*|(?:screen|type|color|space|shape|depth|time|state)(?:-[a-z0-9]+)+(?:--[a-z0-9]+(?:-[a-z0-9]+)*)?)$/;
  if (!section.test(from)) return;

  // Pages load this file before, between or after their links.
  addEventListener('DOMContentLoaded', () => {
    for (const link of document.querySelectorAll('a[data-return]')) {
      link.setAttribute('href', `../views/examples.html#${from}`);
      link.textContent = 'Back to the example';
      link.hidden = false;
    }
    for (const link of document.querySelectorAll('a[data-practice]')) {
      const [page, fragment] = link.getAttribute('href').split('#');
      link.setAttribute('href', `${page}?from=${from}${fragment ? '#' + fragment : ''}`);
    }
  });
})();
