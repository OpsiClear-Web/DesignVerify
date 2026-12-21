(() => {
  const byId = id => document.getElementById(id);
  const form = byId('preferences');
  const brief = byId('brief');
  const sync = byId('sync');
  const liveHint = sync.textContent;
  const useAnswers = byId('use-answers');
  const status = byId('status');
  const conflict = byId('conflict');
  const copy = byId('copy');
  const download = byId('download');
  const reset = byId('reset-brief');
  const suggestion = byId('suggestion');
  const prefer = byId('prefer');
  const preferRows = prefer.rows;
  const query = new URLSearchParams(location.search);
  const term = query.get('term') || '';
  const style = query.get('style');
  let generated = '';

  const value = id => byId(id).value.trim();
  const choices = id => value(id).split('\n').map(line => line.trim()).filter(Boolean);
  const key = text => text.toLowerCase().replace(/\s+/g, ' ');
  const lines = parts => parts.filter(Boolean).join('\n');

  function field(label, id) {
    const text = value(id);
    return text ? `${label}: ${text.replace(/\n/g, '\n  ')}` : '';
  }

  function list(label, items, reasonId) {
    const body = lines([...items.map(item => `- ${item}`), field('When and why', reasonId)]);
    return body ? `${label}\n${body}` : '';
  }

  function compose() {
    const prefer = choices('prefer');
    const avoid = choices('avoid');
    const avoided = new Set(avoid.map(key));
    const both = prefer.filter(item => avoided.delete(key(item)));
    const overlap = both.length ? `In both lists: ${both.join('; ')}` : '';
    const warning = overlap ? `${overlap}. Both choices are kept. Explain when each applies.` : '';
    if (conflict.textContent !== warning) {
      conflict.hidden = !warning;
      conflict.textContent = warning;
    }

    const body = [
      lines([field('Task', 'task'), field('People and setting', 'people')]),
      lines([field('Style', 'style'), field('Density', 'density'),
        field('Draw attention to', 'attention'), field('Motion', 'motion')]),
      list('Prefer', prefer, 'prefer-why'),
      list('Avoid', avoid, 'avoid-why'),
      overlap,
      field('Other context', 'notes')
    ].filter(Boolean).join('\n\n');
    return body ? `Design preferences\n\n${body}` : '';
  }

  function updateActions() {
    const live = brief.value === generated;
    if (live !== useAnswers.hidden) {
      useAnswers.hidden = live;
      sync.textContent = live ? liveHint : 'Editing separately. New answers won’t change this text. Copy and download use the text above.';
    }
    copy.disabled = download.disabled = !brief.value.trim();
    reset.disabled = !brief.value && !generated;
    status.textContent = '';
  }

  function updateBrief() {
    // An edit to the final text must survive later changes to the prompts.
    const live = brief.value === generated;
    generated = compose();
    if (live) brief.value = generated;
    updateActions();
  }

  function useTerm(id) {
    const input = byId(id);
    if (!choices(id).some(item => key(item) === key(term))) {
      if (input.value && !input.value.endsWith('\n')) input.value += '\n';
      input.value += term;
    }
    suggestion.hidden = true;
    updateBrief();
    byId(`${id}-why`).focus();
  }

  if (/^[A-Za-z0-9][A-Za-z0-9 &/-]{0,79}$/.test(term)) {
    byId('term').textContent = term;
    suggestion.hidden = false;
    byId('prefer-term').addEventListener('click', () => useTerm('prefer'));
    byId('avoid-term').addEventListener('click', () => useTerm('avoid'));
  }
  if (Array.from(byId('styles').options).some(option => option.value === style)) {
    byId('style').value = style;
    const details = Workshop.styleDetails(query);
    prefer.value = details.join('\n');
    prefer.rows = Math.max(preferRows, details.length);
  }

  form.addEventListener('submit', event => event.preventDefault());
  // Chrome can reveal only the caret when tabbing into a multiline field.
  form.addEventListener('focusin', event => {
    if (event.target instanceof HTMLTextAreaElement) {
      event.target.scrollIntoView({ block: 'nearest' });
    }
  });
  byId('answers').addEventListener('input', updateBrief);
  brief.addEventListener('input', updateActions);
  useAnswers.addEventListener('click', () => {
    if (!confirm('Replace your edited text with the current answers?')) return;
    brief.value = generated;
    updateActions();
    brief.focus();
  });
  copy.addEventListener('click', () => Workshop.copy(brief.value, brief, status));
  download.addEventListener('click', () => Workshop.download(brief.value, 'design-preferences.txt', 'text/plain'));
  reset.addEventListener('click', () => {
    if (!confirm('Clear all answers and the brief?')) return;
    form.reset();
    prefer.rows = preferRows;
    generated = '';
    suggestion.hidden = !byId('term').textContent;
    updateBrief();
    byId('task').focus();
  });

  updateBrief();
  form.hidden = false;
})();
