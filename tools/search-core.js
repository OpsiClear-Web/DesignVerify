/* Shared offline-safe search normalization and ranking engine for DesignVerify. */
(() => {
  const TIER_ORDER = ['tier0', 'tier0-normative', 'tier1', 'H1', 'H2', 'H3', 'H4', 'H5', 'H6'];
  function fold(text) {
    return text.toLowerCase().replaceAll('’', "'").normalize('NFD').replace(/(\p{Script=Latin})\p{M}+/gu, '$1').normalize('NFC');
  }

  // One spelling for each word, whichever one was typed.
  const spellings = [
    [/gray/g, 'grey'], [/(col|behavi|fav|hon|neighb)our/g, '$1or'], [/([a-z]{3})is(e|es|ed|er|ing|ation)\b/g, '$1iz$2'],
    [/\bcentre/g, 'center'], [/(catal|dial)ogue/g, '$1og'], [/([ae]l)l(ed|ing|ation)\b/g, '$1$2']
  ];
  // Two words that people also write as one.
  const compounds = /^(color|white|pop|drop|tool|check|time|bread|auto|sign|log|short|type|scroll|work) ?(blind|space|up|downs?|tips?|box|boxes|out|crumbs?|save|in|cuts?|face|bars?|flow)$/;
  // What people type for something the rules call by another name.
  const kin = new Map(Object.entries({
    'accessibility': ['screen reader', 'keyboard'], 'ads': ['paid', 'sponsored'], 'ai': ['agent', 'assistant'],
    'alttext': ['text alternative', 'alternative text', 'accessible name'],
    'arialabel': ['accessible name'], 'autosave': ['draft', 'unsaved'], 'big': ['large', 'size'], 'breadcrumb': ['location'],
    'chatbot': ['agent', 'assistant'], 'click': ['tap', 'press', 'link'], 'clickable': ['tapped', 'tap'],
    'colorblind': ['color not alone'], 'cookie': ['consent'], 'cost': ['price'], 'delete': ['undo'], 'double': ['twice', 'duplicate'], 'dropdown': ['menu', 'popover'],
    'faint': ['contrast', 'pale'], 'fee': ['charge', 'price'], 'font': ['typeface', 'text'], 'hidden': ['full'],
    'jump': ['move', 'shift'], 'login': ['sign in', 'password'], 'lost': ['lose', 'loss', 'unsaved'], 'menu': ['popup'],
    'misleading': ['true', 'distort', 'honest'], 'mobile': ['phone', 'touch'], 'modal': ['dialog'], 'must': ['required'],
    'placeholder': ['label', 'hint'], 'popup': ['dialog', 'overlay', 'tooltip', 'layer'], 'skeleton': ['loading', 'progress'],
    'screenreader': ['assistive technology'], 'spacing': ['gap', 'padding'], 'touchscreen': ['touch'], 'tiny': ['small'], 'tooltip': ['hover'], 'twice': ['duplicate'],
    'validation': ['error', 'invalid'], 'vanish': ['disappear', 'close', 'dismiss'], 'whitespace': ['empty space', 'gap']
  }));
  const fillers = new Set(('a an and are at be by can cant could do does dont for from here how i im in is it its me my of on or our ' +
    'should so that the they this to too many was we what when where which why will with you your').split(' '));

  // Lower case, no accents or punctuation, and a space before and after every word.
  function plain(text) {
    let words = fold(text).replaceAll("'", '')
      .replace(/[\p{Script=Han}\p{Script=Hiragana}\p{Script=Katakana}]/gu, ' $& ')
      .replace(/[^\p{L}\p{M}\p{N}]+/gu, ' ');
    for (const [from, to] of spellings) words = words.replace(from, to);
    return ` ${words.trim()} `;
  }
  function indexed(...texts) {
    return plain(texts.join(' '));
  }
  // Finds a word that the text writes as two. The parts are whole words, so "form" isn't in "for more".
  function apart(word) {
    if (!/^\p{L}{5,}$/u.test(word)) return null;
    const splits = [];
    for (let at = 3; at <= word.length - 2; at++) {
      const end = word.slice(at);
      if (end.length > 2 || end === 'up' || end === 'in') splits.push(`${word.slice(0, at)} ${end}`);
    }
    return splits.length ? new RegExp(` (?:${splits.join('|')})(?:e?s)? `) : null;
  }
  const closed = words => words.replaceAll(' ', '');
  // Each term is the forms that satisfy it, with what each is worth. "check-box", "check box" and "checkbox" are one word.
  function searchTerms(text, knownIds) {
    const all = [];
    if (!text) return all;
    function addWord(token) {
      const word = plain(token).trim().replace(compounds, '$1 $2');
      if (!word) return;
      const pair = `${all.at(-1)} ${word}`;
      if (compounds.test(pair) || kin.has(closed(pair))) all[all.length - 1] = pair;
      else all.push(word);
    }
    // A single hyphen is like a space. The ID of a rule stays together.
    for (const token of text.trim().split(/\s+/)) {
      if (/^\p{L}+-\p{L}+$/u.test(token) && !knownIds.has(token.toLowerCase())) token.split('-').forEach(addWord);
      else addWord(token);
    }
    const telling = all.filter(word => !fillers.has(word));
    const words = telling.length ? telling : all;
    return words.map((word, i) => {
      const stem = word.replace(/(?<=sh|ch|x|ss)es$|(?<=\p{L}{3}[^s])(?:ing|ed)$|(?<=\p{L}{2}[^s])(?<!(?:sh|ch|x|ss)e)s$/u, '');
      const forms = new Map([[word, 1]]);
      const add = (form, worth) => { if (!forms.has(form)) forms.set(form, worth); };
      add(stem, .8);
      if (/^\p{L}+ \p{L}+$/u.test(word)) {
        add(closed(word), 1);
        add(closed(stem), .8);
      }
      // Any two neighbours can be one word in the text.
      if (/^\p{L}{2,}$/u.test(word)) {
        if (i && /^\p{L}{2,}$/u.test(words[i - 1])) add(words[i - 1] + word, .9);
        if (i + 1 < words.length && /^\p{L}{2,}$/u.test(words[i + 1])) add(word + words[i + 1], .9);
      }
      for (const other of kin.get(closed(word)) ?? kin.get(closed(stem)) ?? []) add(other, .5);
      return Array.from(forms, ([form, worth]) => [form, worth, apart(form)]);
    });
  }
  // How well a text answers one term: a whole word beats the start of one.
  function quality(text, term) {
    let best = 0;
    for (const [form, worth, split] of term) {
      if (worth <= best) continue;
      const found = text.includes(` ${form} `) || split?.test(text) ? 1 : text.includes(` ${form}`) ? .7 : 0;
      best = Math.max(best, worth * found);
    }
    return best;
  }

  function includesAll(text, terms) {
    for (const term of terms) if (!quality(text, term)) return false;
    return true;
  }

  function ruleFields(title, id, goal, statement, ...metadata) {
    title = plain(title);
    id = plain(id);
    return {
      title, id, goal, statement: plain(statement), metadata: plain(metadata.join(' ')),
      titleSize: title.trim().split(' ').length + 1, idSize: id.trim().split(' ').length + 1
    };
  }

  function caseEntry(domain, anchor, kicker, topic, title, lead, text, href = '#' + anchor) {
    return {
      domain, href, title, note: `${kicker} · ${domain.name} · ${topic}`,
      heading: plain(title), subject: indexed(topic, kicker), intro: indexed(domain.name, lead), text: indexed(anchor, text)
    };
  }

  function caseRow(item) {
    const row = document.createElement('li'), link = document.createElement('a'), note = document.createElement('span');
    link.href = item.href;
    link.textContent = item.title;
    note.className = 'site-note';
    note.textContent = item.note;
    row.append(link, note);
    return row;
  }

  function resultCount(rules, all, cases, typed) {
    const total = rules + cases;
    if (!total) return 'Nothing found';
    let text = rules === all ? `All ${all} rules` : `${rules} ${rules === 1 ? 'rule' : 'rules'}`;
    if (cases) text += `, ${cases} ${cases === 1 ? 'case' : 'cases'}`;
    if (total > 1) text += typed ? ', best first' : ', in reading order';
    return text;
  }

  function explainEmpty(query, filters, typed) {
    const set = filters.filter(field => field.value)
      .map(field => `the ${field.id} “${field.selectedOptions[0].text}”`).join(' and ');
    const words = `“${query.trim()}”`;
    return !typed ? `No rule has both ${set}. Remove one of them above.`
      : set ? `No rule with ${set} matches ${words}. Remove a filter above, or ${typed === 1 ? 'check the spelling' : 'try fewer words'}.`
      : typed === 1 ? `No rule, screen or journey has the word ${words}. Check the spelling, or Show all.`
      : `No rule, screen or journey has every word in ${words}. Try fewer words, or Show all.`;
  }

  // Both dialogs search the same catalogue. The directory reads its compact data;
  // the reader supplies live destinations and indexes the authored page on demand.
  function searchDialog(dialog, { rules, principles, fieldsFor, sourcesFor, exampleFor, pointTo, casesFor, onChange }) {
    const query = dialog.querySelector('#query');
    const filters = Array.from(dialog.querySelectorAll('.index-filters select'));
    const [goal, principle, tier, axiom] = filters;
    const activeFilters = dialog.querySelector('#active-filters');
    const matches = dialog.querySelector('#matches');
    const list = dialog.querySelector('#rule-list');
    const caseMatches = dialog.querySelector('#case-matches');
    const caseList = caseMatches.querySelector('ul');
    const count = dialog.querySelector('#count');
    const showAll = dialog.querySelector('#show-all');
    const empty = dialog.querySelector('#empty');
    dialog.querySelector('.index-filters').open = matchMedia('(min-width: 38rem) and (min-height: 42rem)').matches;

    const goals = new Map(), tiers = new Set(), axioms = new Set();
    for (const option of goal.options) goals.set(option.value, { option });
    for (const rule of rules.values()) {
      if (rule.tier) tiers.add(rule.tier);
      axioms.add(rule.axiom);
      rule.hint = document.createElement('small');
      rule.hint.className = 'site-note';
      rule.hint.hidden = true;
      rule.row.append(rule.hint);
    }
    for (const [key, name] of Array.from(principles).sort((a, b) => a[1].localeCompare(b[1]))) {
      principle.add(new Option(name, key));
    }
    for (const key of Array.from(tiers).sort((a, b) => {
      const ia = TIER_ORDER.indexOf(a), ib = TIER_ORDER.indexOf(b);
      return (ia < 0 ? 99 : ia) - (ib < 0 ? 99 : ib) || a.localeCompare(b);
    })) tier.add(new Option(key, key));
    for (const key of Array.from(axioms).sort((a, b) => a === 'none' ? 1 : b === 'none' ? -1 : a.localeCompare(b))) {
      axiom.add(new Option(key === 'none' ? 'Ungrounded (none)' : key, key));
    }

    const choices = { goal: goals, principle: principles, tier: tiers, axiom: axioms };
    const saved = { query: '', goal: '', principle: '', tier: '', axiom: '', scroll: 0 };
    function cleanState(state) {
      const clean = {
        query: typeof state.query === 'string' && state.query.length <= 128 ? state.query : '',
        scroll: Number.isFinite(state.scroll) && state.scroll >= 0 ? state.scroll : 0
      };
      for (const { id } of filters) clean[id] = choices[id].has(state[id]) ? state[id] : '';
      return clean;
    }

    const missing = [], hints = new Set();
    function match(rule, terms, state, showHints) {
      if (state.goal && rule.goalID !== state.goal) return;
      if (state.principle && !rule.principleIDs.includes(state.principle)) return;
      if (state.tier && rule.tier !== state.tier) return;
      if (state.axiom && rule.axiom !== state.axiom) return;
      missing.length = 0;
      if (!terms.length) return exampleFor(rule, missing);
      if (!rule.fields) {
        const group = goals.get(rule.goalID);
        group.text ??= indexed(group.option.dataset.symptom, group.option.textContent);
        rule.fields = fieldsFor(rule, group.text, rule.principleIDs.map(key => principles.get(key)).join(', '));
      }
      const fields = rule.fields;
      let score = 0, titleHits = 0, idHits = 0;
      for (const term of terms) {
        const title = quality(fields.title, term), id = quality(fields.id, term);
        if (title >= .5) titleHits++;
        if (id >= .5) idHits++;
        const a = 10 * title, b = 8 * id, c = 5 * quality(fields.goal, term);
        const d = 4 * quality(fields.statement, term), e = 3 * quality(fields.metadata, term);
        const best = Math.max(a, b, c, d, e);
        if (best) {
          // Keep the order of addition for ties: best plus one fifth of the other hits.
          score += best + .2 * (-best + a + b + c + d + e);
          continue;
        }
        rule.sources ??= sourcesFor(rule);
        const source = rule.sources.find(item => quality(item.text, term));
        if (source) {
          if (showHints) hints.add(source.hint);
          score += 1.5;
        } else missing.push(term);
      }
      // Among titles with the same words, prefer the one that says little else.
      score += 10 * titleHits / fields.titleSize;
      score += 8 * idHits / fields.idSize;
      rule.score = score + missing.length;
      if (showHints && missing.length) hints.add('Match in example');
      // One example, not the union of its siblings, must supply all remaining words.
      return exampleFor(rule, missing);
    }

    let cases, domain, exactID;
    const found = [], foundCases = [];
    function findCases(terms, state) {
      foundCases.length = 0;
      if (!terms.length || state.goal || state.principle || state.tier || state.axiom) return;
      cases ??= casesFor();
      for (const item of cases) {
        let score = item.domain === domain ? .5 : 0;
        for (const term of terms) {
          const best = Math.max(10 * quality(item.heading, term), 8 * quality(item.subject, term),
            4 * quality(item.intro, term), quality(item.text, term));
          if (!best) { score = 0; break; }
          score += best;
        }
        if (score) {
          item.score = score;
          foundCases.push(item);
        }
      }
    }

    function publicQuery(state) {
      if (!state.query) return true;
      if (state.query.length > 128 || /[\u0000-\u001f\u007f]/.test(state.query)) return false;
      const terms = searchTerms(state.query, rules);
      if (!terms.length) return false;
      for (const rule of rules.values()) if (match(rule, terms, state, false)) return true;
      findCases(terms, state);
      return foundCases.length > 0;
    }

    function filterRules(id, target, offset = 0) {
      exactID = id;
      if (!id) {
        saved.query = query.value;
        for (const field of filters) saved[field.id] = field.value;
        saved.scroll = offset;
      }
      const terms = id ? [] : searchTerms(query.value, rules);
      found.length = 0;
      for (const rule of rules.values()) {
        hints.clear();
        const example = id ? rule.id === id && target : match(rule, terms, saved, true);
        if (rule.row.hidden === !!example) rule.row.hidden = !example;
        if (!example) continue;
        found.push(rule);
        if (rule.target !== example) {
          pointTo(rule, example);
          rule.target = example;
        }
        rule.hint.hidden = !hints.size;
        if (hints.size) rule.hint.textContent = Array.from(hints).join(' · ');
      }
      // Map iteration and stable sort preserve reading order for equal matches.
      if (terms.length) found.sort((a, b) => b.score - a.score);
      let next = list.firstElementChild;
      for (const { row } of found) {
        if (row === next) next = next.nextElementSibling;
        else list.insertBefore(row, next);
      }
      findCases(terms, saved);
      foundCases.sort((a, b) => b.score - a.score);
      caseMatches.hidden = !foundCases.length;
      caseList.replaceChildren(...foundCases.map(item => item.row ??= caseRow(item)));
      const first = foundCases[0]?.score > (found[0]?.score ?? 0);
      if (first !== (list.previousElementSibling === caseMatches)) list[first ? 'before' : 'after'](caseMatches);

      count.textContent = resultCount(found.length, rules.size, foundCases.length, terms.length);
      empty.hidden = !!(found.length || foundCases.length);
      if (!empty.hidden) empty.textContent = explainEmpty(query.value, filters, terms.length);
      showAll.disabled = !query.value && !activeFilters.firstChild;
      matches.scrollTop = offset;
      onChange?.();
    }

    function showActiveFilters() {
      activeFilters.replaceChildren();
      for (const field of filters) {
        if (!field.value) continue;
        const button = document.createElement('button');
        button.type = 'button';
        button.textContent = button.title = `Remove ${field.id}: ${field.selectedOptions[0].text}`;
        button.addEventListener('click', () => {
          field.value = '';
          changeFilters();
          (activeFilters.firstChild ?? query).focus();
        });
        activeFilters.append(button);
      }
    }
    function changeFilters() {
      if (exactID) query.value = '';
      showActiveFilters();
      filterRules();
    }
    for (const field of filters) field.addEventListener('change', changeFilters);
    showAll.addEventListener('click', () => {
      query.value = '';
      for (const field of filters) field.value = '';
      changeFilters();
      query.focus();
    });
    query.addEventListener('input', () => filterRules());
    query.addEventListener('keydown', event => {
      if (event.isComposing || event.metaKey || event.ctrlKey || event.altKey) return;
      if (event.key === 'Escape') {
        // Dismiss the dialog rather than clearing the native search field.
        event.preventDefault();
        dialog.close();
      } else if (event.key === 'Enter') {
        filterRules();
        const first = matches.querySelector('li:not([hidden]) a');
        if (first) {
          event.preventDefault();
          first.click();
        }
      }
    });
    dialog.querySelector('#close-index').addEventListener('click', () => dialog.close());
    dialog.addEventListener('cancel', event => { if (window.pressGuard?.stray) event.preventDefault(); });

    // Either the dialog or its results scroll. An exact-ID visit never replaces the general search.
    function rememberScroll() {
      if (dialog.open && !exactID && dialog.clientHeight) saved.scroll = Math.max(0, matches.scrollTop + dialog.scrollTop);
    }
    dialog.addEventListener('scroll', rememberScroll, true);
    dialog.addEventListener('beforetoggle', rememberScroll);
    function open(product, id, target) {
      domain = product;
      query.value = id || saved.query;
      for (const field of filters) field.value = id ? '' : saved[field.id];
      if (id) goal.value = rules.get(id).goalID;
      if (!dialog.open) dialog.showModal();
      query.focus();
      query.select();
      showActiveFilters();
      const offset = id ? 0 : saved.scroll;
      filterRules(id, target, offset);
      dialog.scrollTop = offset;
    }

    return { query, matches, saved, cleanState, publicQuery, open, rememberScroll, get exactID() { return exactID; } };
  }

  window.DesignVerifySearch = { indexed, includesAll, ruleFields, caseEntry, searchDialog };
})();
