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
  const compounds = /^(color|white|pop|drop|tool|check|time|bread|auto|sign|log|short|type|scroll|work) (blind|space|up|downs?|tips?|box|boxes|out|crumbs?|save|in|cuts?|face|bars?|flow)$/;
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
    // A single hyphen is like a space. The ID of a rule stays together.
    const typed = text.trim().split(/\s+/).flatMap(word =>
      /^\p{L}+-\p{L}+$/u.test(word) && !knownIds?.has(word.toLowerCase()) ? word.split('-') : word);
    for (let word of typed.map(word => plain(word).trim())) {
      if (!word) continue;
      for (let at = 3; at < word.length - 1; at++) {
        const parts = `${word.slice(0, at)} ${word.slice(at)}`;
        if (compounds.test(parts)) word = parts;
      }
      const pair = `${all.at(-1)} ${word}`;
      if (compounds.test(pair) || kin.has(closed(pair))) all[all.length - 1] = pair;
      else all.push(word);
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
      for (const pair of [words.slice(i - 1, i + 1), words.slice(i, i + 2)]) {
        if (pair.length === 2 && pair.every(part => /^\p{L}{2,}$/u.test(part))) add(pair.join(''), .9);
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

  window.DesignVerifySearch = { fold, plain, indexed, apart, closed, searchTerms, quality, TIER_ORDER };
})();
