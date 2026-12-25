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
  const caseAnchors = {
    ehr: 'case-ehr',
    rail: 'case-rail',
    shop: 'case-shop',
    studio: 'case-studio',
    counterexample: 'case-mapping'
  };
  const pageCase = () => {
    const product = document.body?.dataset?.product;
    if (product && caseAnchors[product]) return caseAnchors[product];
    const match = /\/([a-z0-9-]+)\.html$/.exec(location.pathname);
    return match ? caseAnchors[match[1]] : null;
  };
  const caseAnchorRe = /^case-(?:ehr|rail|shop|studio|mapping)$/;
  const journeyRe = /^(?:(?:ehr|shop|studio)-)?journey(?:-[a-z0-9]+)*$/;
  const screenRe = /^(?:(?:ehr|shop|studio)-)?screen(?:-[a-z0-9]+)+(?:--[a-z0-9]+(?:-[a-z0-9]+)*)?$/;
  const exampleRe = /^(?:(?:ehr|shop|studio)-)?(?:type|color|space|shape|depth|time|state)(?:-[a-z0-9]+)+(?:--[a-z0-9]+(?:-[a-z0-9]+)*)?$/;

  function wireHistoryBack(link) {
    link.addEventListener('click', event => {
      if (event.defaultPrevented || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
      if (!document.referrer) return;
      try {
        const target = new URL(link.getAttribute('href'), location.href).href;
        const referrer = new URL(document.referrer).href;
        if (referrer === target) {
          event.preventDefault();
          history.back();
        }
      } catch {
        // Fall back to regular navigation if URL parsing fails.
      }
    });
  }

  function resolveReturn(from) {
    if (from === 'cases' || caseAnchorRe.test(from)) {
      const anchor = from === 'cases' ? pageCase() : from;
      return {
        href: anchor ? `../views/cases.html#${anchor}` : '../views/cases.html',
        label: 'Back to cases'
      };
    }
    if (journeyRe.test(from)) return { href: `../views/examples.html#${from}`, label: 'Back to journey' };
    if (screenRe.test(from)) return { href: `../views/examples.html#${from}`, label: 'Back to screen' };
    if (exampleRe.test(from)) return { href: `../views/examples.html#${from}`, label: 'Back to the example' };
    return null;
  }

  const sources = new URLSearchParams(location.search).getAll('from');
  const from = sources.length === 1 ? sources[0] : null;

  // Pages load this file before, between or after their links.
  addEventListener('DOMContentLoaded', () => {
    const dest = from ? resolveReturn(from) : null;
    const isCounterexample = /\/counterexample\.html$/.test(location.pathname);
    let fromCasesReferrer = false;
    if (!dest && isCounterexample && document.referrer) {
      try {
        const casesUrl = new URL('../views/cases.html', location.href).href;
        fromCasesReferrer = new URL(document.referrer).href.split('#')[0] === casesUrl;
      } catch {
        fromCasesReferrer = false;
      }
    }

    for (const link of document.querySelectorAll('a[data-return]')) {
      if (dest) {
        link.setAttribute('href', dest.href);
        link.textContent = dest.label;
        link.hidden = false;
      } else if (fromCasesReferrer) {
        link.setAttribute('href', '../views/cases.html#case-mapping');
        link.textContent = 'Back to cases';
        link.hidden = false;
      }
      wireHistoryBack(link);
    }

    if (dest) {
      for (const link of document.querySelectorAll('a[data-practice]')) {
        const [page, fragment] = link.getAttribute('href').split('#');
        link.setAttribute('href', `${page}?from=${from}${fragment ? '#' + fragment : ''}`);
      }
    }
  });
})();
