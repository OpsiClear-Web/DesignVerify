/* Interactive controller for views/examples.html. */
(() => {
  // Double presses are guarded by demos.js. The reader works without it, if it doesn't arrive.
  // On a slow connection someone may have been reading for seconds before this runs. Keep their place.
  // The browser itself puts the focus on a title that the address names.
  const nobody = element => element === document.body || element.matches(':target');
  const arrived = { y: scrollY, focus: nobody(document.activeElement) ? null : document.activeElement };
  function keepPlace() {
    window.scrollTo(0, arrived.y);
    arrived.focus?.focus({ preventScroll: true });
  }
  const siteHeader = document.querySelector('.site-header');
  const rulesTab = siteHeader.querySelector('a[href="rules.html"]');
  const casesTab = siteHeader.querySelector('a[href="cases.html"]');
  const masthead = document.querySelector('.masthead');
  const skip = document.querySelector('.site-skip');
  // The continuous guide starts with other views. For a single comparison, put
  // those links after the article, beside it on wide screens.
  const contextBar = document.querySelector('.context-bar');
  document.getElementById('content').after(contextBar);
  const subject = document.querySelector('.subject');
  const subjectTitle = subject.querySelector('h1');
  const copyIdButton = subject.querySelector('.copy-id');
  copyIdButton?.addEventListener('click', () => {
    const id = copyIdButton.dataset.copyId;
    if (!id) return;
    const done = () => {
      copyIdButton.textContent = 'Copied';
      setTimeout(() => { copyIdButton.textContent = 'Copy ID'; }, 1400);
    };
    if (navigator.clipboard?.writeText) navigator.clipboard.writeText(id).then(done, done);
    else {
      const sel = getSelection();
      const range = document.createRange();
      range.selectNodeContents(subject.querySelector('.subject-id'));
      sel.removeAllRanges();
      sel.addRange(range);
      done();
    }
  });
  const tabs = subject.querySelector('.domains');
  const ruleLink = document.getElementById('rule-link');
  const casesLink = document.getElementById('cases-link');
  const exampleLink = document.getElementById('example-link');
  const screenLink = document.getElementById('screen-link');
  const steps = document.querySelector('.steps');
  const previous = document.getElementById('previous');
  const next = document.getElementById('next');
  const missing = document.getElementById('missing');
  const referenceBack = document.getElementById('reference-back');
  let goingBack = false;
  referenceBack.addEventListener('click', () => {
    if (!goingBack) history.back();
    goingBack = true;
  });

  const domains = new Map();
  for (const link of tabs.children) {
    const key = link.dataset.domain;
    domains.set(key, {
      key, name: link.textContent, link, prefix: key === 'rail' ? '#' : `#${key}-`,
      lessons: [], cases: new Map(), screens: [], journeys: []
    });
  }
  const positions = new Map();

  function register(position) {
    const { section } = position;
    position.heading = section.querySelector('h2');
    positions.set('#' + section.id, position);
    positions.set('#' + position.heading.id, position);
    section.hidden = true;
  }
  // Legacy fragments are destinations, never additional examples.
  for (const section of document.querySelectorAll('main > section')) {
    const domain = domains.get(section.dataset.domain);
    const { element: chapter, rule, screen } = section.dataset;
    const level = chapter ? 'lessons' : screen ? 'screens' : 'journeys';
    const topic = rule ?? section.querySelector('.kicker .topic').textContent;
    const items = domain[level];
    const position = { domain, chapter, level, section, topic, items };
    register(position);
    if (section.dataset.products.includes(' ')) {
      section.setAttribute('role', 'tabpanel');
      section.setAttribute('aria-labelledby', domain.link.id);
    }
    if (chapter) {
      if (!domain.cases.has(rule)) domain.cases.set(rule, []);
      domain.cases.get(rule).push(position);
      for (const origin of section.querySelectorAll(':scope > .example-origin')) {
        positions.set('#' + origin.id, position);
        positions.set('#' + origin.id + '-title', position);
      }
    } else {
      position.i = items.push(position) - 1;
    }
  }

  // References are shared by all products. In the continuous guide the same
  // fragments reveal their article via :target, including a line in the Lean file.
  for (const heading of document.querySelectorAll('.reference [id]')) {
    const section = heading.closest('.reference');
    section.hidden = true;
    positions.set('#' + heading.id, { heading, section, level: 'reference' });
  }
  function lookup(hash) {
    const decoded = decodeHash(hash);
    const direct = positions.get(decoded);
    if (direct) return direct;
    if (decoded.startsWith('#rule-')) {
      const rid = decoded.slice('#rule-'.length);
      const rule = rules.get(rid);
      if (rule) return rule.first;
    }
    return undefined;
  }
  function address(position) {
    return '#' + (position.level === 'reference' ? encodeURIComponent(position.heading.id) : position.section.id);
  }

  const lastVariantByRule = new Map();
  function counterpart(position, domain) {
    if (position.chapter) {
      const { rule, variant } = position.section.dataset;
      const cases = domain.cases.get(rule);
      const preferred = variant ?? lastVariantByRule.get(rule);
      return (preferred ? cases?.find(item => item.section.dataset.variant === preferred) : null)
        ?? cases?.find(item => item.section.dataset.variant === variant)
        ?? cases?.[0];
    }
    const key = address(position).slice(position.domain.prefix.length);
    return positions.get(domain.prefix + key);
  }

  // What a rule says about itself is in the page once. It follows the reader to each of its examples.
  function bringBasis(section) {
    const link = section.querySelector('.basis-link');
    if (!link) return;
    const { basis } = rules.get(section.dataset.rule);
    const mark = new Comment();
    link.replaceWith(mark);
    basis.replaceWith(link);
    mark.replaceWith(basis);
  }

  function showContents(position) {
    const { domain, level, chapter, section } = position;
    if (level === 'reference' || level === 'missing') return;
    if (chapter) bringBasis(section);
    showSubject(section);
    for (const target of domains.values()) {
      const item = target === domain ? position : counterpart(position, target);
      if (!item) continue;
      target.link.href = address(item);
      target.link.setAttribute('aria-controls', item.section.id);
    }
    const firstScreen = address(domain.screens[0]);
    screenLink.hidden = level === 'screens' || !!section.querySelector(`a[href="${firstScreen}"]`);
    if (!screenLink.hidden) {
      screenLink.href = firstScreen;
      screenLink.textContent = `Browse ${domain.name} screens`;
    }
    ruleLink.hidden = !chapter;
    casesLink.hidden = !!chapter;
    exampleLink.hidden = !!chapter;
    if (chapter) {
      ruleLink.href = section.querySelector('.rule-id').getAttribute('href');
      // The tabs and the numbered links already lead to some examples. Other products use the rule elsewhere.
      for (const link of section.querySelectorAll('.applications a')) {
        const { domain: product, for: user } = link.dataset;
        link.classList.toggle('compared', user ? user !== domain.key
          : product === domain.key || link.hash === domains.get(product).link.hash);
      }
    } else {
      casesLink.href = 'cases.html#case-' + domain.key;
      const saved = lookup(history.state?.example);
      const item = saved?.chapter ? counterpart(saved, domain) ?? saved : lookup(section.querySelector('.journey-rule')?.hash);
      exampleLink.hidden = !item;
      if (item) {
        exampleLink.href = address(item);
        exampleLink.querySelector('span').textContent = item === saved ? 'Back to example'
          : saved?.chapter ? `Same rule in ${item.domain.name}` : 'Related example';
        exampleLink.querySelector('small').textContent = `${item.domain.name} · ${item.heading.textContent}`;
      }
    }
  }

  // Where a new subject starts. A reference has no tabs, so its own heading comes first.
  function opening(position) {
    return position.level === 'reference' || position === nowhere ? position.heading : subjectTitle;
  }
  // Within one subject only the example is new, unless it is a journey, which has its own title.
  function landing(position, lastTopic) {
    return position.topic === lastTopic && position.level !== 'journeys' ? position.heading : opening(position);
  }

  // An address that leads nowhere says so, and offers the nearest one if it is a slip of a few letters.
  function editDistance(a, b) {
    let row = Array.from({ length: b.length + 1 }, (_, i) => i);
    for (let i = 1; i <= a.length; i++) {
      const next = [i];
      for (let j = 1; j <= b.length; j++) {
        next.push(Math.min(next[j - 1] + 1, row[j] + 1, row[j - 1] + (a[i - 1] !== b[j - 1])));
      }
      row = next;
    }
    return row[b.length];
  }
  function explainMissing(hash) {
    const [, name, guess] = missing.children;
    const wanted = (decodeHash(hash) || hash).slice(1);
    name.querySelector('strong').textContent = `“${wanted.length > 80 ? wanted.slice(0, 80) + '…' : wanted}”`;
    let nearest, distance = 1 + Math.min(4, wanted.length / 5);
    if (wanted.length <= 80) for (const position of positions.values()) {
      const away = position.section.id ? editDistance(wanted.toLowerCase(), position.section.id) : distance;
      if (away < distance) [nearest, distance] = [position, away];
    }
    guess.hidden = !nearest;
    if (!nearest) return;
    const link = guess.querySelector('a');
    const { domain, chapter, level, section } = nearest;
    link.href = address(nearest);
    link.textContent = `${section.querySelector(chapter ? '.rule-title' : level === 'journeys' ? 'h2' : '.topic').textContent} · ${domain.name}`;
  }

  // Safari doesn't focus a link that is pressed, so remember which one was followed.
  let followed = null;
  let lastKeyNav = false;
  document.addEventListener('pointerdown', () => { lastKeyNav = false; }, true);
  document.addEventListener('keydown', event => {
    if (['Tab', 'Enter', ' ', 'ArrowUp', 'ArrowDown', 'ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) {
      lastKeyNav = true;
    }
  }, true);
  document.addEventListener('click', event => { followed = event.target.closest('a'); }, true);

  // Each step in the tab's history remembers its scroll position, open details, focused link and open search.
  history.scrollRestoration = 'manual';
  const placesKey = `design-verify:places:v1:${location.pathname}`;
  let places = new Map();
  try { places = new Map(JSON.parse(sessionStorage.getItem(placesKey))); } catch { /* Storage may be blocked. */ }
  let visit;
  function newVisit() {
    return Date.now().toString(36) + Math.random().toString(36).slice(2, 8);
  }
  function enterVisit() {
    visit = history.state?.visit;
    if (visit) return places.get(visit);
    visit = newVisit();
    history.replaceState({ ...history.state, visit }, '');
  }
  function focusTargets(section) {
    return [
      ...masthead.querySelectorAll('a, button'),
      ...subject.querySelectorAll('button'),
      ...section.querySelectorAll('a, button, summary'),
      ...contextBar.querySelectorAll('a, button'),
    ];
  }
  function leaveVisit() {
    if (!current) {
      followed = null;
      return;
    }
    const { section } = current;
    const candidate = followed ?? document.activeElement;
    places.delete(visit);
    places.set(visit, {
      y: Math.round(scrollY),
      open: Array.from(section.querySelectorAll('details'), details => details.open),
      focus: focusTargets(section).indexOf(candidate),
      search: index.open && !search.exactID
    });
    followed = null;
  }

  let current;
  function showPosition(position, focusHeading = false, place = undefined) {
    // Navigation owns focus now, even if a dialog's close event is still queued.
    opener = null;
    if (index.open) index.close();
    position ??= location.hash ? nowhere : firstLesson;
    if (position === nowhere) explainMissing(location.hash);
    const lastDomain = current?.domain;
    const lastTopic = current?.topic;
    const reference = position.level === 'reference';
    const steppable = !reference && position !== nowhere;
    // Keep the opening product for search after reload.
    if (!steppable) position.domain = domains.get(history.state?.domain) ?? lastDomain ?? firstLesson.domain;
    const { domain, chapter, level, section, heading, topic, items, i } = position;
    const switched = lastDomain !== domain;
    const [tab, other] = chapter || !steppable ? [rulesTab, casesTab] : [casesTab, rulesTab];
    tab.setAttribute('aria-current', 'location');
    other.removeAttribute('aria-current');
    if (switched) document.documentElement.dataset.domain = domain.key;
    if (level !== current?.level) document.documentElement.dataset.level = level;
    if (steppable && (switched || level !== current?.level)) {
      const unit = chapter ? 'example' : level === 'screens' ? 'screen' : 'journey';
      steps.setAttribute('aria-label', `Browse ${unit}s in ${domain.name}`);
      previous.setAttribute('aria-label', `Previous ${unit}`);
      next.setAttribute('aria-label', `Next ${unit}`);
    }
    if (current && current !== position) current.section.hidden = true;
    current = position;
    if (chapter && section.dataset.variant) lastVariantByRule.set(section.dataset.rule, section.dataset.variant);
    else if (chapter && !lastVariantByRule.has(section.dataset.rule)) lastVariantByRule.set(section.dataset.rule, '');
    section.hidden = false;
    showContents(position);
    const title = heading.dataset.location ? `${heading.id.slice('lean-'.length)} — ${heading.dataset.location}`
      : !steppable ? heading.textContent : `${subjectTitle.textContent} — ${domain.name}`;
    document.title = `${title} · Example reader · DesignVerify`;
    referenceBack.hidden = !reference || !history.state?.from;
    goingBack = false;
    steps.hidden = !steppable;
    previous.disabled = !steppable || i === 0;
    next.disabled = !steppable || i === items.length - 1;
    sizeMasthead();
    if (place) {
      section.querySelectorAll('details').forEach((details, n) => { details.open = place.open[n]; });
      const savedTarget = focusTargets(section)[place.focus];
      const usable = savedTarget && !savedTarget.disabled && !savedTarget.hidden && !savedTarget.closest('[hidden]');
      const target = usable ? savedTarget : (focusHeading ? landing(position, lastTopic) : null);
      target?.focus({ preventScroll: true });
      window.scrollTo(0, place.y);
      return;
    }
    if (!focusHeading) return;
    const target = landing(position, lastTopic);
    target.focus({ preventScroll: true });
    // Don't jump back over the site header.
    if (!heading.dataset.location) window.scrollTo(0, Math.min(window.scrollY, siteHeader.offsetHeight));
    target.scrollIntoView({ block: heading.dataset.location ? 'start' : 'nearest' });
  }

  function navigate(position, link) {
    const hash = address(position);
    if (location.hash !== hash) {
      leaveVisit();
      visit = newVisit();
      const state = { visit };
      if (!position.chapter) state.example = current.chapter ? address(current) : history.state?.example;
      if (position.level === 'reference') {
        state.domain = current.domain.key;
        state.from = address(current);
      }
      history.pushState(state, '', hash);
    }
    // A tab keeps focus and the page stays where it is, ready for the next comparison.
    const tab = tabs.contains(link);
    showPosition(position, !tab);
    if (tab) link.focus({ preventScroll: true });
  }

  // The arrow keys only move between the tabs. Enter, a link's own key, or Space opens one.
  tabs.addEventListener('keydown', event => {
    if (event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return;
    const shown = Array.from(tabs.children).filter(tab => !tab.hidden);
    const at = shown.indexOf(event.target);
    const to = { ArrowLeft: at - 1, ArrowRight: at + 1, Home: 0, End: -1, ' ': at }[event.key];
    if (to === undefined) return;
    event.preventDefault();
    const tab = shown.at(to % shown.length);
    if (event.key === ' ') navigate(lookup(tab.hash), tab);
    else tab.focus();
  });

  previous.addEventListener('click', () => navigate(current.items[current.i - 1]));
  next.addEventListener('click', () => navigate(current.items[current.i + 1]));
  window.addEventListener('hashchange', () => {
    const rawId = decodeHash(location.hash).slice(1);
    if (/^(check|principle|evidence)-/.test(rawId)) {
      location.replace('references.html#' + encodeURIComponent(rawId));
      return;
    }
    if (/^lean-/.test(rawId)) {
      location.replace('lean.html#' + encodeURIComponent(rawId));
      return;
    }
    if (rawId.startsWith('rule-') && !rules.has(rawId.slice('rule-'.length))) {
      location.replace('rules.html#' + encodeURIComponent(rawId));
      return;
    }
    leaveVisit();
    const place = enterVisit();
    showPosition(lookup(location.hash), true, place);
    if (place?.search) openIndex(openButton);
    window.pressGuard?.answered();
  });

  const index = document.getElementById('rule-index');
  const openButton = document.getElementById('open-index');
  const closeIndex = document.getElementById('close-index');
  const { indexed, includesAll, ruleFields, caseEntry, searchDialog } = window.DesignVerifySearch;
  const principles = new Map();

  // Follow the same links as the reader. Works whether references are inline or in references.html.
  function sourcesFor({ basis }) {
    return Array.from(basis.querySelectorAll('a[href^="#evidence-"], a[href^="references.html#evidence-"]'), link => {
      const refId = decodeHash(link.hash).slice('#evidence-'.length);
      const source = lookup(link.hash);
      const name = source ? source.heading.textContent : link.textContent;
      const cite = source ? source.section.querySelector('.citation').textContent.replace(/\b(?:\w+:\/\/|www\.)\S+/gi, '') : '';
      const text = source ? (source.names ??= indexed(name, refId, cite)) : indexed(name, refId);
      return { text, hint: `Rule source: ${name}` };
    });
  }

  const rules = new Map();
  for (const row of document.querySelectorAll('#rule-list li')) {
    const id = row.querySelector('code').textContent;
    const goalID = row.dataset.goal;
    const link = row.querySelector('a');
    // Follow the rule index within each product, keeping variants together.
    for (const domain of domains.values()) {
      const local = domain.cases.get(id);
      if (!local) continue;
      const chapter = domain.prefix + local[0].chapter;
      if (!positions.has(chapter)) positions.set(chapter, local[0]);
      for (const item of local) item.i = domain.lessons.push(item) - 1;
    }
    const first = lookup(link.hash);
    const basis = first.section.querySelector('.rule-details');
    const principleIDs = Array.from(basis.querySelectorAll('a[href^="#principle-"], a[href^="references.html#principle-"]'), ref => {
      const heading = lookup(ref.hash)?.heading;
      const key = heading ? heading.id.slice('principle-'.length) : decodeHash(ref.hash).slice('#principle-'.length);
      principles.set(key, heading ? heading.textContent : ref.textContent);
      return key;
    });
    if (!positions.has(`#basis-${id}`)) positions.set(`#basis-${id}`, first);
    const [, tier, axiom] = first.section.dataset.meta.split(' ');
    rules.set(id, {
      row, id, goalID, principleIDs, tier, axiom: axiom || 'none',
      first, basis, link, title: link.querySelector('span')
    });
  }
  const firstLesson = lookup('#' + document.querySelector('[data-first]').id);

  function fieldsFor({ row, id, goalID, principleIDs, basis, first, tier, axiom }, goal, names) {
    return ruleFields(row.querySelector('p').textContent, id, goal, basis.querySelector('.rule-statement').textContent,
      first.chapter, goalID, names, ...principleIDs, tier, axiom === 'none' ? '' : axiom, row.dataset.auto,
      row.querySelector('.obligation').textContent, row.querySelector('.source-kind').textContent);
  }

  function pointTo(rule, example) {
    rule.link.href = address(example);
    rule.link.firstChild.data = `View ${example.domain.name} example`;
    rule.title.textContent = example.heading.textContent;
  }

  // Neighbouring labels in a drawing are separate words, though nothing stands between them in the page.
  function textOf(node) {
    const texts = document.createTreeWalker(node, NodeFilter.SHOW_TEXT);
    const words = [];
    while (texts.nextNode()) words.push(texts.currentNode.data);
    return words.join(' ');
  }
  function exampleText(section) {
    const parts = section.querySelectorAll(':scope > h2, :scope > p, .pair figcaption, .pair .sample');
    const labels = Array.from(section.querySelectorAll('.pair .sample svg[role="img"][aria-label]'), svg => svg.getAttribute('aria-label'));
    const { domain, rule, variant } = section.dataset;
    return indexed(domains.get(domain).name, section.id, variant ? `${rule}--${variant}` : '', ...Array.from(parts, textOf), ...labels);
  }

  function matchingExample(examples, terms) {
    if (!examples) return;
    for (const example of examples) {
      example.text ??= exampleText(example.section);
      if (includesAll(example.text, terms)) return example;
    }
  }

  function exampleFor(rule, terms) {
    const local = current.domain.cases.get(rule.id);
    if (!terms.length) return local?.[0] ?? rule.first;
    const preferred = matchingExample(local, terms);
    if (preferred) return preferred;
    for (const domain of domains.values()) {
      if (domain === current.domain) continue;
      const example = matchingExample(domain.cases.get(rule.id), terms);
      if (example) return example;
    }
  }

  function casesFor() {
    return Array.from(document.querySelectorAll('.screen, .journey'), section => {
      const { domain, topic, heading } = positions.get('#' + section.id);
      return caseEntry(domain, section.id, section.dataset.kicker, topic, heading.textContent,
        section.querySelector('.site-lead').textContent, textOf(section));
    });
  }

  const search = searchDialog(index, { rules, principles, fieldsFor, sourcesFor, exampleFor, pointTo, casesFor });
  const { query, matches, saved, rememberScroll } = search;
  // In the continuous, script-free guide the key introduces all the examples.
  const help = document.querySelector('main > .help');
  matches.append(help);
  let opener;

  function openIndex(button) {
    opener = button;
    search.open(current.domain, button.dataset.rule, current);
    // On short screens the search field can be above the restored results.
    if (index.scrollTop > 0) {
      const { top, bottom } = index.getBoundingClientRect();
      if (query.getBoundingClientRect().top < top) {
        for (const link of matches.querySelectorAll('li:not([hidden]) a')) {
          const rect = link.getBoundingClientRect();
          if (rect.top >= top && rect.bottom <= bottom) {
            link.focus({ preventScroll: true });
            return;
          }
        }
        matches.focus({ preventScroll: true });
      }
    }
  }
  for (const button of document.querySelectorAll('#open-index, #missing > button, .rule')) {
    button.setAttribute('aria-haspopup', 'dialog');
    button.setAttribute('aria-controls', index.id);
    if (button.dataset.rule) button.setAttribute('aria-label', `${button.dataset.rule} — find in all rules`);
    button.addEventListener('click', () => openIndex(button));
  }
  document.addEventListener('keydown', event => {
    if (event.key !== '/' || event.isComposing || event.metaKey || event.ctrlKey || event.altKey || event.shiftKey) return;
    if (index.open || openButton.disabled) return;
    const tag = event.target?.tagName;
    if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || event.target?.isContentEditable) return;
    event.preventDefault();
    openIndex(openButton);
  });
  index.addEventListener('keydown', event => {
    if (event.key !== 'Tab' || event.isComposing || event.metaKey || event.ctrlKey || event.altKey) return;
    const last = help.querySelector('summary');
    if (event.target === (event.shiftKey ? closeIndex : last)) {
      event.preventDefault();
      (event.shiftKey ? last : closeIndex).focus();
    }
  });
  function restoreOpener() {
    if (index.open || !opener) return;
    const button = opener;
    opener = null;
    button.focus({ preventScroll: true });
    window.pressGuard?.answered();
    const { top, bottom } = button.getBoundingClientRect();
    if (top < 0 || bottom > innerHeight || (button.dataset.rule && top < masthead.getBoundingClientRect().bottom)) {
      button.scrollIntoView({ block: 'nearest' });
    }
  }
  index.addEventListener('close', restoreOpener);
  document.addEventListener('click', event => {
    const link = event.target.closest('a[href^="#"]');
    if (!link || event.defaultPrevented || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    if (link === skip) {
      event.preventDefault();
      const start = opening(current);
      start.focus({ preventScroll: true });
      start.scrollIntoView({ block: 'start' });
      return;
    }
    const position = lookup(link.hash);
    if (!position) return;
    event.preventDefault();
    navigate(position, link);
  });

  for (const pair of document.querySelectorAll('[data-screen="restraint"] .pair')) {
    const demo = document.createElement('div');
    demo.className = 'cue-demo';
    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'site-action quiet replay';
    button.textContent = 'Replay cues';
    pair.before(demo);
    demo.append(button, pair);
    button.addEventListener('click', () => {
      pair.classList.add('replaying');
      for (const cue of pair.getAnimations({ subtree: true })) cue.currentTime = 0;
    });
    const reset = () => pair.classList.remove('replaying');
    pair.addEventListener('animationend', reset);
    pair.addEventListener('animationcancel', reset);
  }

  function enhanceSample(lesson, demo) {
    // Index the authored still, never the controls or the current state of the demo.
    positions.get('#' + lesson.id).text = exampleText(lesson);
    lesson.querySelector('.do .sample').append(demo);
  }

  const toolbarLesson = document.getElementById('ehr-shape-icons--compact-toolbar');
  if (toolbarLesson) {
    const demo = document.getElementById('toolbar-demo').content.firstElementChild;
    const button = demo.querySelector('button');
    const hint = demo.querySelector('[role="tooltip"]');
    button.addEventListener('click', () => {
      button.setAttribute('aria-pressed', button.getAttribute('aria-pressed') === 'false');
    });
    // Escape also works on pure hover, when focus is elsewhere. Only a new
    // hover or focus should reveal the label again.
    const reset = () => button.removeAttribute('data-dismissed');
    button.addEventListener('pointerenter', reset);
    button.addEventListener('focus', reset);
    document.addEventListener('keydown', event => {
      if (event.key === 'Escape' && !event.isComposing && !index.open &&
          (button.matches(':hover, :focus') || hint.matches(':hover'))) {
        button.setAttribute('data-dismissed', '');
      }
    });
    enhanceSample(toolbarLesson, demo);
  }

  const demos = document.getElementById('motion-demos').content;
  const motionMode = document.getElementById('motion-mode').content;
  for (const lesson of document.querySelectorAll('.lesson[data-rule="time-motion"]:not([data-variant])')) {
    const demo = demos.querySelector(`[data-domain="${lesson.dataset.domain}"]`);
    const button = demo.querySelector('button');
    const state = demo.querySelector('.motion-state');
    const off = state.textContent;
    const drawer = demo.querySelector('.bag-stage .motion-cue');
    const notice = demo.querySelector('.bag-notice');
    const attribute = drawer ? 'aria-expanded' : 'aria-pressed';
    button.addEventListener('click', () => {
      const on = button.getAttribute(attribute) === 'false';
      button.setAttribute(attribute, on);
      state.textContent = on ? state.dataset.on : off;
      if (drawer) {
        drawer.inert = !on;
        notice.inert = on;
      }
    });
    demo.append(motionMode.cloneNode(true));
    if (drawer) enhanceSample(lesson, demo);
    else lesson.querySelector('.do .scene').append(demo);
  }

  const nowhere = { level: 'missing', section: missing, heading: missing.querySelector('h1'), items: [] };
  // Legacy #rule-{id} redirect for retired or unknown rule IDs.
  {
    const rawId = decodeHash(location.hash).slice(1);
    if (rawId.startsWith('rule-') && !rules.has(rawId.slice('rule-'.length))) {
      location.replace('rules.html#' + encodeURIComponent(rawId));
    }
  }
  // Launch instructions belong to this entry only, not to copied lesson links.
  const initial = lookup(location.hash);
  const launch = new URL(location.href);
  const findRules = launch.searchParams.get('find') === 'rules';
  if (findRules) {
    launch.searchParams.delete('find');
    history.replaceState({ ...history.state, find: true }, '', launch);
  }
  // Closing a search that another page opened returns to that page.
  index.addEventListener('close', () => {
    if (!index.open && history.state?.find && !location.hash && history.length > 1) history.back();
  });
  entry.disconnect();
  entryStyle.remove();
  const reading = arrived.y > 0 || arrived.focus;
  const resumed = enterVisit();
  showPosition(initial, false, resumed);
  if (reading) keepPlace();
  // The title of a journey is above its headings, not among them.
  for (const heading of document.querySelectorAll('.journey :is(h3, h4)')) heading.setAttribute('aria-level', heading.localName[1] - 1);
  openButton.disabled = false;
  document.documentElement.classList.remove('loading');
  function sizeMasthead() {
    document.documentElement.style.setProperty('--bar-height', `${masthead.offsetHeight}px`);
  }
  // The browser can scroll to an initial fragment before the first resize callback.
  sizeMasthead();
  new ResizeObserver(sizeMasthead).observe(masthead);
  // At entry the site header still touches the viewport. Let a wrapping bar
  // push the article down; once the reader scrolls on, anchor their place.
  new IntersectionObserver(([header]) => {
    document.documentElement.classList.toggle('at-entry', header.isIntersecting);
  }).observe(siteHeader);

  // Rows wrap differently until their monospace font arrives. Wait for it, or its stand-in, before restoring a scroll position.
  const indexFont = new Promise(chosen => {
    const root = document.documentElement;
    if (root.dataset.font) return chosen();
    new MutationObserver(chosen).observe(root, { attributeFilter: ['data-font'] });
    setTimeout(chosen, 1000);
  });
  // Hand off just this guide's general search to a same-tab reload.
  const indexKey = `design-verify:index:v7:${location.pathname}`;
  window.addEventListener('pagehide', () => {
    leaveVisit();
    try { sessionStorage.setItem(placesKey, JSON.stringify(Array.from(places).slice(-100))); } catch { /* As above. */ }
    rememberScroll();
    const state = search.cleanState(saved);
    if (!search.publicQuery(saved)) {
      state.query = '';
      state.scroll = 0;
    }
    try {
      if (state.goal || state.principle || state.tier || state.axiom || state.query || state.scroll) sessionStorage.setItem(indexKey, JSON.stringify(state));
      else sessionStorage.removeItem(indexKey);
    } catch { /* Storage may be blocked or full. */ }
  });

  window.addEventListener('pageshow', () => {
    function settle() {
      if (reading) keepPlace();
      else if (location.hash && !index.open && nobody(document.activeElement)) {
        // The next Tab continues from the title.
        const start = opening(current);
        if (!lastKeyNav) {
          start.classList.add('opened');
          start.addEventListener('blur', () => start.classList.remove('opened'), { once: true });
        }
        start.focus({ preventScroll: true });
      }
      if (resumed && !reading) window.scrollTo(0, resumed.y);
    }
    if (findRules) openIndex(openButton);
    // The browser goes to the address again once everything has loaded, at the latest when it next draws the page.
    settle();
    requestAnimationFrame(() => setTimeout(settle));
    let state;
    try {
      const raw = resumed && !findRules && sessionStorage.getItem(indexKey);
      sessionStorage.removeItem(indexKey);
      if (raw && raw.length <= 1024) state = JSON.parse(raw);
    } catch { /* As above. */ }
    if (state && Object.keys(state).length === 6) {
      const clean = search.cleanState(state);
      if (Object.keys(clean).every(key => clean[key] === state[key]) && search.publicQuery(clean)) Object.assign(saved, clean);
    }
    if (resumed?.search && !findRules) indexFont.finally(() => openIndex(openButton));
  }, { once: true });
})();
