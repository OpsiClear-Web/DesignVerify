/* Instant offline-safe rule and case search modal for views/rules.html. */
(() => {
  const core = window.DesignVerifySearch;
  const data = window.DesignVerifySearchData;
  const openButton = document.getElementById('open-index');
  if (!core || !data || !openButton) return;

  const { indexed, includesAll, ruleFields, caseEntry, searchDialog } = core;
  const domains = data.domains.map(([, name]) => ({ name }));

  // Build <dialog id="rule-index"> outside <main> so no-JS directory checks remain clean.
  const dialog = document.createElement('dialog');
  dialog.id = 'rule-index';
  dialog.setAttribute('aria-labelledby', 'index-title');
  dialog.setAttribute('closedby', 'any');
  dialog.innerHTML = `<div class="index-head">
  <header>
    <h2 id="index-title">Search all rules</h2>
    <button class="site-label close" id="close-index" type="button">Close</button>
  </header>
  <input id="query" type="search" aria-labelledby="index-title" aria-describedby="query-help" autocomplete="off" spellcheck="false" autofocus>
  <p class="site-note" id="query-help">Finds rules, with their sources, screens and journeys that have every word you type, or its start. Capitals, Latin accents and hyphens don’t matter.</p>
  <details class="index-filters">
    <summary>Filter by goal, principle, tier or axiom</summary>
    <div>
      <label>Design goal
        <select id="goal" autocomplete="off"><option value="">All goals</option></select>
      </label>
      <label>Design principle
        <select id="principle" autocomplete="off"><option value="">All principles</option></select>
      </label>
      <label>Tier
        <select id="tier" autocomplete="off"><option value="">All tiers</option></select>
      </label>
      <label>Axiom
        <select id="axiom" autocomplete="off"><option value="">All axioms</option></select>
      </label>
    </div>
  </details>
  <div class="index-status">
    <p class="site-note" id="count" role="status"></p>
    <button class="site-action quiet" id="show-all" type="button">Show all</button>
  </div>
</div>
<div id="active-filters"></div>
<div id="matches" role="region" aria-label="Results" tabindex="0">
  <ul id="rule-list"></ul>
  <section id="case-matches" aria-labelledby="case-title" hidden>
    <h3 id="case-title">Whole screens and journeys</h3>
    <ul></ul>
  </section>
  <p id="empty" hidden></p>
</div>`;

  document.body.append(dialog);

  const goal = dialog.querySelector('#goal');
  for (const [groupLabel, items] of data.goals) {
    const optgroup = document.createElement('optgroup');
    optgroup.label = groupLabel;
    for (const [id, symptom, intent] of items) {
      const option = new Option(intent, id);
      option.dataset.symptom = symptom;
      optgroup.append(option);
    }
    goal.append(optgroup);
  }

  const rules = new Map();
  const fragment = document.createDocumentFragment();
  for (const raw of data.rules) {
    const row = document.createElement('li');
    const titleEl = document.createElement('p');
    titleEl.textContent = raw.t;
    const codeEl = document.createElement('code');
    codeEl.textContent = raw.id;
    const obligationEl = document.createElement('span');
    obligationEl.className = 'obligation site-note';
    const levelStrong = document.createElement('strong');
    levelStrong.textContent = raw.l;
    obligationEl.append(levelStrong, document.createTextNode(` · ${raw.sc}`));
    const sourceKindEl = document.createElement('span');
    sourceKindEl.className = 'source-kind site-kicker';
    sourceKindEl.textContent = raw.b;

    const link = document.createElement('a');
    link.append('', document.createElement('span'));
    row.append(titleEl, codeEl, obligationEl, sourceKindEl, link);
    fragment.append(row);

    const rule = {
      raw, row, link, target: raw.ex[0], goalID: raw.g, principleIDs: raw.p, tier: raw.ti, axiom: raw.ax || 'none'
    };
    pointTo(rule, rule.target);
    rules.set(raw.id, rule);
  }
  dialog.querySelector('#rule-list').append(fragment);

  function fieldsFor({ raw, axiom }, goal, names) {
    return ruleFields(raw.t, raw.id, goal, raw.r, raw.e, raw.g, names, ...raw.p, raw.ti, axiom, raw.au, raw.l, raw.sc, raw.b);
  }

  const sources = new Map();
  function sourcesFor({ raw }) {
    return raw.s.map(id => {
      if (!sources.has(id)) {
        const [name, cite] = data.sources[id];
        sources.set(id, { text: indexed(name, id, cite), hint: `Rule source: ${name}` });
      }
      return sources.get(id);
    });
  }

  function exampleFor(rule, terms) {
    const { id, ex } = rule.raw;
    if (!terms.length) return ex[0];
    const texts = rule.texts ??= [];
    for (let i = 0; i < ex.length; i++) {
      if (!texts[i]) {
        const [product, anchor, title, variant, rawText] = ex[i];
        texts[i] = indexed(domains[product].name, anchor, variant ? `${id}--${variant}` : '', title, rawText);
      }
      if (includesAll(texts[i], terms)) return ex[i];
    }
  }

  function pointTo({ link }, [product, anchor, title]) {
    link.href = `examples.html#${anchor}`;
    link.firstChild.data = `View ${domains[product].name} example`;
    link.lastElementChild.textContent = title;
  }

  function casesFor() {
    return data.cases.map(([anchor, product, kicker, topic, title, lead, text]) =>
      caseEntry(domains[product], anchor, kicker, topic, title, lead, text, `examples.html#${anchor}`));
  }

  const storageKey = `design-verify:rules-search:v1:${location.pathname}`;
  const search = searchDialog(dialog, {
    rules, principles: new Map(Object.entries(data.principles)), fieldsFor, sourcesFor, exampleFor, pointTo, casesFor,
    onChange: () => persist(dialog.open)
  });
  const { saved, rememberScroll } = search;
  let navigating = false;
  let opener = null;

  function persist(reopen) {
    try {
      if (reopen || saved.query || saved.goal || saved.principle || saved.tier || saved.axiom || saved.scroll) {
        sessionStorage.setItem(storageKey, JSON.stringify({ ...saved, reopen }));
      } else sessionStorage.removeItem(storageKey);
    } catch { /* Storage may be blocked or full. */ }
  }

  function openIndex(button) {
    opener = button || openButton;
    navigating = false;
    search.open(domains[0]);
    history.replaceState({ ...history.state, searchOpen: true }, '');
  }

  openButton.addEventListener('click', () => openIndex(openButton));

  dialog.addEventListener('click', event => {
    if (event.target.closest('a[href^="examples.html#"]')) {
      rememberScroll();
      navigating = true;
      history.replaceState({ ...history.state, searchOpen: true }, '');
      persist(true);
    }
  });

  dialog.addEventListener('keydown', event => {
    if (event.isComposing || event.metaKey || event.ctrlKey || event.altKey) return;
    if (event.key === 'Tab') {
      const focusables = Array.from(
        dialog.querySelectorAll('a[href], button:not(:disabled), input:not(:disabled), select:not(:disabled), summary, [tabindex="0"]')
      ).filter(el => !el.hidden && el.offsetParent !== null && !el.closest('[hidden]'));
      if (!focusables.length) return;
      const first = focusables[0];
      const last = focusables[focusables.length - 1];
      if (event.shiftKey && event.target === first) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && event.target === last) {
        event.preventDefault();
        first.focus();
      }
    }
  });

  dialog.addEventListener('close', () => {
    if (dialog.open) return;
    if (!navigating) {
      history.replaceState({ ...history.state, searchOpen: false }, '');
      persist(false);
      if (history.state?.find && history.length > 1) {
        history.back();
        return;
      }
    }
    if (opener) {
      const button = opener;
      opener = null;
      button.focus({ preventScroll: true });
      window.pressGuard?.answered();
    }
  });

  document.addEventListener('keydown', event => {
    if (event.key !== '/' || event.isComposing || event.metaKey || event.ctrlKey || event.altKey || event.shiftKey) return;
    if (dialog.open || openButton.disabled) return;
    const tag = event.target?.tagName;
    if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || event.target?.isContentEditable) return;
    event.preventDefault();
    openIndex(openButton);
  });

  window.addEventListener('pagehide', () => {
    rememberScroll();
    persist(navigating || dialog.open);
  });

  function loadSaved() {
    try {
      const raw = sessionStorage.getItem(storageKey);
      if (!raw || raw.length > 2048) return;
      const state = JSON.parse(raw);
      if (!state || typeof state !== 'object') return;
      Object.assign(saved, search.cleanState(state));
      return state.reopen;
    } catch { /* Storage may be blocked or malformed. */ }
  }

  openButton.disabled = false;

  const launch = new URL(location.href);
  const findRules = launch.searchParams.get('find') === 'rules';
  if (findRules) {
    launch.searchParams.delete('find');
    history.replaceState({ ...history.state, find: true }, '', launch);
    openIndex(openButton);
  } else if (loadSaved() && history.state?.searchOpen) openIndex(openButton);

  window.addEventListener('pageshow', event => {
    if (!event.persisted) return;
    navigating = false;
    if (history.state?.searchOpen) {
      loadSaved();
      if (!dialog.open) openIndex(openButton);
    }
  });
})();
