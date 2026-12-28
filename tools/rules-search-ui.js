/* Instant offline-safe rule and case search modal for views/rules.html. */
(() => {
  const search = window.DesignVerifySearch;
  const data = window.DesignVerifySearchData;
  const openButton = document.getElementById('open-index');
  if (!search || !data || !openButton) return;

  const { indexed, searchTerms, quality, TIER_ORDER } = search;
  const domains = data.domains.map(([key, name]) => ({ key, name }));
  const goalMap = new Map();
  const symptoms = new Map();
  const principles = new Map(Object.entries(data.principles));
  const sources = new Map(
    Object.entries(data.sources).map(([id, [name, cite]]) => [id, { name, text: indexed(name, id, cite) }])
  );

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

  const closeIndex = dialog.querySelector('#close-index');
  const query = dialog.querySelector('#query');
  const filters = dialog.querySelector('.index-filters');
  const goal = dialog.querySelector('#goal');
  const principle = dialog.querySelector('#principle');
  const tier = dialog.querySelector('#tier');
  const axiom = dialog.querySelector('#axiom');
  const activeFilters = dialog.querySelector('#active-filters');
  const matches = dialog.querySelector('#matches');
  const list = dialog.querySelector('#rule-list');
  const caseMatches = dialog.querySelector('#case-matches');
  const caseList = caseMatches.querySelector('ul');
  const count = dialog.querySelector('#count');
  const showAll = dialog.querySelector('#show-all');
  const empty = dialog.querySelector('#empty');

  filters.open = matchMedia('(min-width: 38rem) and (min-height: 42rem)').matches;

  goalMap.set('', goal.options[0].textContent);
  for (const [groupLabel, items] of data.goals) {
    const optgroup = document.createElement('optgroup');
    optgroup.label = groupLabel;
    for (const [id, symptom, intent] of items) {
      const option = new Option(intent, id);
      option.dataset.symptom = symptom;
      optgroup.append(option);
      goalMap.set(id, intent);
      symptoms.set(id, symptom);
    }
    goal.append(optgroup);
  }

  const principleLabels = new Map([['', principle.options[0].text]]);
  for (const [key, name] of Array.from(principles).sort((a, b) => a[1].localeCompare(b[1]))) {
    principleLabels.set(key, name);
    principle.add(new Option(name, key));
  }

  const tiers = new Map([['', tier.options[0].text]]);
  const axioms = new Map([['', axiom.options[0].text]]);
  const rules = new Map();
  const fragment = document.createDocumentFragment();

  data.rules.forEach((raw, order) => {
    const tierVal = raw.ti || '';
    const axiomVal = raw.ax || 'none';
    if (tierVal) tiers.set(tierVal, tierVal);
    axioms.set(axiomVal, axiomVal === 'none' ? 'Ungrounded (none)' : axiomVal);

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

    const firstEx = raw.ex[0];
    const link = document.createElement('a');
    link.href = `examples.html#${firstEx[1]}`;
    const linkTitle = document.createElement('span');
    linkTitle.textContent = firstEx[2];
    link.append(document.createTextNode(`View ${domains[firstEx[0]].name} example`), linkTitle);

    const hint = document.createElement('small');
    hint.className = 'site-note';
    hint.hidden = true;

    row.append(titleEl, codeEl, obligationEl, sourceKindEl, link, hint);
    fragment.append(row);

    const principleNames = raw.p.map(pid => principles.get(pid) || '').join(', ');
    const rule = {
      id: raw.id,
      order,
      row,
      link,
      linkTitle,
      hint,
      goalID: raw.g,
      principleIDs: raw.p,
      tier: tierVal,
      axiom: axiomVal,
      target: firstEx,
      sourceIDs: raw.s,
      examples: raw.ex.map(([dIdx, anchor, title, variant, rawText]) => ({
        dIdx,
        anchor,
        title,
        variant,
        rawText,
        indexedText: null,
      })),
      fields: [
        [10, indexed(raw.t)],
        [8, indexed(raw.id)],
        [5, indexed(symptoms.get(raw.g) || '', goalMap.get(raw.g) || '')],
        [4, indexed(raw.r)],
        [3, indexed(raw.e, raw.g, principleNames, ...raw.p, tierVal, axiomVal, raw.au, `${raw.l} ${raw.sc}`, raw.b)],
      ],
    };
    rules.set(raw.id, rule);
  });
  list.append(fragment);

  for (const key of Array.from(tiers.keys()).sort((a, b) => {
    if (!a) return -1;
    if (!b) return 1;
    const ia = TIER_ORDER.indexOf(a), ib = TIER_ORDER.indexOf(b);
    return (ia < 0 ? 99 : ia) - (ib < 0 ? 99 : ib) || a.localeCompare(b);
  })) {
    if (key) tier.add(new Option(tiers.get(key), key));
  }
  for (const key of Array.from(axioms.keys()).sort((a, b) => {
    if (!a) return -1;
    if (!b) return 1;
    if (a === 'none') return 1;
    if (b === 'none') return -1;
    return a.localeCompare(b);
  })) {
    if (key) axiom.add(new Option(axioms.get(key), key));
  }

  const cases = data.cases.map(([anchor, dIdx, kicker, topic, title, lead, rawText]) => ({
    anchor,
    dIdx,
    kicker,
    topic,
    title,
    lead,
    rawText,
    fields: null,
  }));

  function ensureCaseFields(item) {
    if (item.fields) return item.fields;
    item.fields = [
      [10, indexed(item.title)],
      [8, indexed(item.topic, item.kicker)],
      [4, indexed(domains[item.dIdx].name, item.lead)],
      [1, indexed(item.anchor, item.rawText)],
    ];
    return item.fields;
  }

  function pointTo(rule, example) {
    if (rule.target === example) return;
    rule.target = example;
    rule.link.href = `examples.html#${example.anchor}`;
    rule.link.firstChild.data = `View ${domains[example.dIdx].name} example`;
    rule.linkTitle.textContent = example.title;
  }

  const storageKey = `design-verify:rules-search:v1:${location.pathname}`;
  let saved = { query: '', goal: '', principle: '', tier: '', axiom: '', scroll: 0 };
  let navigating = false;
  let opener = null;

  function persist(reopen) {
    const state = {
      query: saved.query,
      goal: saved.goal,
      principle: saved.principle,
      tier: saved.tier,
      axiom: saved.axiom,
      scroll: saved.scroll,
      reopen: Boolean(reopen),
    };
    try {
      if (state.query || state.goal || state.principle || state.tier || state.axiom || state.scroll || state.reopen) {
        sessionStorage.setItem(storageKey, JSON.stringify(state));
      } else {
        sessionStorage.removeItem(storageKey);
      }
    } catch { /* Storage may be blocked or full. */ }
  }

  function searchMatch(rule, terms, filtersState, hints) {
    if (filtersState.goal && rule.goalID !== filtersState.goal) return;
    if (filtersState.principle && !rule.principleIDs.includes(filtersState.principle)) return;
    if (filtersState.tier && rule.tier !== filtersState.tier) return;
    if (filtersState.axiom && rule.axiom !== filtersState.axiom) return;

    let score = 0;
    let caseTerms;
    for (const term of terms) {
      const found = rule.fields.map(([weight, text]) => weight * quality(text, term));
      const best = Math.max(...found);
      score += best + 0.2 * found.reduce((sum, value) => sum + value, -best);
      if (best) continue;
      let matchedSource;
      for (const sid of rule.sourceIDs) {
        const src = sources.get(sid);
        if (src && quality(src.text, term)) {
          matchedSource = src;
          break;
        }
      }
      if (matchedSource) {
        hints.add(`Rule source: ${matchedSource.name}`);
        score += 1.5;
      } else {
        (caseTerms ??= []).push(term);
      }
    }

    for (const [weight, text] of rule.fields.slice(0, 2)) {
      score += weight * terms.filter(term => quality(text, term) >= 0.5).length / (text.trim().split(' ').length + 1);
    }

    if (!caseTerms) return { score, example: rule.examples[0] };
    hints.add('Match in example');
    for (const ex of rule.examples) {
      if (!ex.indexedText) {
        const suffix = ex.variant ? `${rule.id}--${ex.variant}` : '';
        ex.indexedText = indexed(domains[ex.dIdx].name, ex.anchor, suffix, ex.rawText);
      }
      if (caseTerms.every(term => quality(ex.indexedText, term))) {
        return { score: score + caseTerms.length, example: ex };
      }
    }
  }

  function searchCases(terms, filtersState) {
    if (!terms.length || filtersState.goal || filtersState.principle || filtersState.tier || filtersState.axiom) return [];
    const found = [];
    for (const item of cases) {
      const fields = ensureCaseFields(item);
      let score = item.dIdx === 0 ? 0.5 : 0;
      if (terms.every(term => {
        const best = Math.max(...fields.map(([weight, text]) => weight * quality(text, term)));
        score += best;
        return best;
      })) {
        found.push({ item, score });
      }
    }
    return found.sort((a, b) => b.score - a.score);
  }

  function showCases(found, first) {
    caseMatches.hidden = !found.length;
    caseList.replaceChildren(...found.map(({ item }) => {
      const row = document.createElement('li');
      const link = document.createElement('a');
      link.href = `examples.html#${item.anchor}`;
      link.textContent = item.title;
      const note = document.createElement('span');
      note.className = 'site-note';
      note.textContent = `${item.kicker} · ${domains[item.dIdx].name} · ${item.topic}`;
      row.append(link, note);
      return row;
    }));
    list[first ? 'before' : 'after'](caseMatches);
  }

  function showActiveFilters() {
    activeFilters.replaceChildren(
      ...[[goal, 'goal'], [principle, 'principle'], [tier, 'tier'], [axiom, 'axiom']]
        .filter(([field]) => field.value)
        .map(([field, label]) => {
          const button = document.createElement('button');
          button.type = 'button';
          button.textContent = button.title = `Remove ${label}: ${field.selectedOptions[0].text}`;
          button.addEventListener('click', () => {
            field.value = '';
            filterRules();
            (activeFilters.querySelector('button') ?? query).focus();
          });
          return button;
        })
    );
  }

  function explainEmpty(typed) {
    const set = [
      goal.value && `the goal “${goalMap.get(goal.value)}”`,
      principle.value && `the principle “${principleLabels.get(principle.value)}”`,
      tier.value && `the tier “${tiers.get(tier.value)}”`,
      axiom.value && `the axiom “${axioms.get(axiom.value)}”`,
    ].filter(Boolean).join(' and ');
    const words = `“${query.value.trim()}”`;
    empty.textContent = !typed
      ? `No rule has both ${set}. Remove one of them above.`
      : set
        ? `No rule with ${set} matches ${words}. Remove a filter above, or ${typed === 1 ? 'check the spelling' : 'try fewer words'}.`
        : typed === 1
          ? `No rule, screen or journey has the word ${words}. Check the spelling, or Show all.`
          : `No rule, screen or journey has every word in ${words}. Try fewer words, or Show all.`;
  }

  function filterRules(offset = 0) {
    saved.query = query.value;
    saved.goal = goal.value;
    saved.principle = principle.value;
    saved.tier = tier.value;
    saved.axiom = axiom.value;
    saved.scroll = offset;

    const terms = searchTerms(query.value, rules);
    const hints = new Set();
    const found = [];
    for (const rule of rules.values()) {
      hints.clear();
      const match = searchMatch(rule, terms, saved, hints);
      rule.row.hidden = !match;
      if (!match) continue;
      found.push({ rule, score: match.score });
      pointTo(rule, match.example);
      rule.hint.hidden = !hints.size;
      if (hints.size) rule.hint.textContent = Array.from(hints).join(' · ');
    }

    found.sort((a, b) => b.score - a.score || a.rule.order - b.rule.order);
    list.prepend(...found.map(({ rule }) => rule.row));
    const foundCases = searchCases(terms, saved);
    showCases(foundCases, foundCases[0]?.score > (found[0]?.score ?? 0));

    const total = found.length + foundCases.length;
    const amounts = [found.length === rules.size ? `All ${rules.size} rules` : `${found.length} ${found.length === 1 ? 'rule' : 'rules'}`];
    if (foundCases.length) amounts.push(`${foundCases.length} ${foundCases.length === 1 ? 'case' : 'cases'}`);
    if (total > 1) amounts.push(terms.length ? 'best first' : 'in reading order');
    count.textContent = total ? amounts.join(', ') : 'Nothing found';
    empty.hidden = total !== 0;
    if (!total) explainEmpty(terms.length);
    showActiveFilters();
    showAll.disabled = !query.value && !goal.value && !principle.value && !tier.value && !axiom.value;
    matches.scrollTop = offset;
    persist(dialog.open);
  }

  function rememberScroll() {
    if (dialog.open && dialog.clientHeight) {
      saved.scroll = Math.max(0, matches.scrollTop + dialog.scrollTop);
    }
  }
  dialog.addEventListener('scroll', rememberScroll, true);
  dialog.addEventListener('beforetoggle', rememberScroll);

  function openIndex(button) {
    opener = button || openButton;
    navigating = false;
    query.value = saved.query;
    goal.value = saved.goal;
    principle.value = saved.principle;
    tier.value = saved.tier;
    axiom.value = saved.axiom;
    if (!dialog.open) dialog.showModal();
    query.focus();
    query.select();
    filterRules(saved.scroll);
    dialog.scrollTop = saved.scroll;
    history.replaceState({ ...history.state, searchOpen: true }, '');
    persist(true);
  }

  openButton.addEventListener('click', () => openIndex(openButton));
  query.addEventListener('input', () => filterRules());
  query.addEventListener('keydown', event => {
    if (event.key !== 'Enter' || event.isComposing || event.metaKey || event.ctrlKey || event.altKey) return;
    filterRules();
    const first = matches.querySelector('li:not([hidden]) a');
    if (first) {
      event.preventDefault();
      first.click();
    }
  });
  for (const field of [goal, principle, tier, axiom]) {
    field.addEventListener('change', () => filterRules());
  }
  showAll.addEventListener('click', () => {
    query.value = '';
    goal.value = '';
    principle.value = '';
    tier.value = '';
    axiom.value = '';
    filterRules();
    query.focus();
  });
  closeIndex.addEventListener('click', () => dialog.close());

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
    if (event.key === 'Escape' && event.target === query) {
      event.preventDefault();
      dialog.close();
    } else if (event.key === 'Tab') {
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

  dialog.addEventListener('cancel', event => {
    if (window.pressGuard?.stray) event.preventDefault();
  });

  dialog.addEventListener('close', () => {
    if (dialog.open) return;
    if (!navigating && history.state?.find && history.length > 1) {
      persist(false);
      history.replaceState({ ...history.state, searchOpen: false }, '');
      history.back();
      return;
    }
    if (!navigating) {
      history.replaceState({ ...history.state, searchOpen: false }, '');
      persist(false);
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
      if (!raw || raw.length > 2048) return null;
      const parsed = JSON.parse(raw);
      if (!parsed || typeof parsed !== 'object') return null;
      return {
        query: typeof parsed.query === 'string' && parsed.query.length <= 128 ? parsed.query : '',
        goal: goalMap.has(parsed.goal) ? parsed.goal : '',
        principle: principleLabels.has(parsed.principle) ? parsed.principle : '',
        tier: tiers.has(parsed.tier) ? parsed.tier : '',
        axiom: axioms.has(parsed.axiom) ? parsed.axiom : '',
        scroll: Number.isFinite(parsed.scroll) && parsed.scroll >= 0 ? parsed.scroll : 0,
        reopen: Boolean(parsed.reopen),
      };
    } catch {
      return null;
    }
  }

  openButton.disabled = false;

  const launch = new URL(location.href);
  const findRules = launch.searchParams.get('find') === 'rules';
  if (findRules) {
    launch.searchParams.delete('find');
    history.replaceState({ ...history.state, find: true }, '', launch);
    openIndex(openButton);
  } else {
    const restored = loadSaved();
    if (restored) {
      saved = {
        query: restored.query,
        goal: restored.goal,
        principle: restored.principle,
        tier: restored.tier,
        axiom: restored.axiom,
        scroll: restored.scroll,
      };
      if (history.state?.searchOpen && restored.reopen) {
        openIndex(openButton);
      }
    }
  }

  window.addEventListener('pageshow', event => {
    if (!event.persisted) return;
    navigating = false;
    if (history.state?.searchOpen) {
      const restored = loadSaved();
      if (restored) {
        saved = {
          query: restored.query,
          goal: restored.goal,
          principle: restored.principle,
          tier: restored.tier,
          axiom: restored.axiom,
          scroll: restored.scroll,
        };
      }
      if (!dialog.open) openIndex(openButton);
    }
  });
})();
