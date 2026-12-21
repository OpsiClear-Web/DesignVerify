(() => {
  // Each option pairs its brief label with changes to the Editorial roles.
  const choices = {
    type: {
      book: ['Serif + sans', {}],
      technical: ['Sans + mono', {
        heading: 'system-ui, sans-serif', text: 'ui-monospace, "Cascadia Mono", monospace',
        weight: 700, tracking: '-.025em', 'title-limit': '3rem'
      }],
      poster: ['Heavy sans', {
        heading: '"Arial Black", system-ui, sans-serif', weight: 900, tracking: '-.045em', case: 'uppercase'
      }]
    },
    palette: {
      paper: ['Cream & red', {}],
      night: ['Navy & ice', { paper: '#102337', ink: '#eef7ff', accent: '#86e8dc', tint: '#27425b' }],
      sun: ['Yellow & violet', { paper: '#fff170', ink: '#1d1335', accent: '#601799', tint: '#ffbdad' }],
      pine: ['Mint & pine', { paper: '#e0f1e9', ink: '#10251a', accent: '#006048', tint: '#aad3be' }],
      mono: ['Monochrome', { paper: '#f4f4f4', ink: '#101010', accent: '#454545', tint: '#d5d5d5' }]
    },
    corners: {
      soft: ['Soft', {}], square: ['Square', { radius: '0' }], round: ['Round', { radius: '1.5rem' }]
    },
    spacing: {
      airy: ['Airy', {}],
      regular: ['Regular', { space: '1.125rem', art: 'clamp(6rem, 27cqi, 10rem)' }],
      compact: ['Compact', { space: '.75rem', art: 'clamp(5rem, 20cqi, 7rem)' }]
    },
    align: {
      center: ['Center', {}], left: ['Left', { align: 'left' }], right: ['Right', { align: 'right' }]
    }
  };
  const fields = Object.keys(choices);

  // The brief consumes the same option IDs as the editor, never URL-supplied labels.
  Workshop.styleDetails = query => {
    const lines = [];
    for (const field of fields) {
      const id = query.get(field);
      if (Object.hasOwn(choices[field], id)) {
        lines.push(`${field[0].toUpperCase()}${field.slice(1)}: ${choices[field][id][0]}`);
      }
    }
    return lines;
  };

  const byId = id => document.getElementById(id);
  const editor = byId('editor');
  if (!editor) return;

  const priorities = { story: 'Editorial', entry: 'Precision', festival: 'Expressive' };
  const presets = {
    Editorial: {
      reason: 'A serif title and generous space set the film apart from the admission details.',
      trade: 'The seat sits farther down on a phone.',
      alternative: 'Try Precision for a queue.',
      settings: { type: 'book', palette: 'paper', corners: 'soft', spacing: 'airy', align: 'center' }
    },
    Precision: {
      reason: 'A shorter picture brings the seat higher. Even-width digits and left edges give you a place to start scanning.',
      trade: 'The film art gets less space.',
      alternative: 'Try Editorial for a programme.',
      settings: { type: 'technical', palette: 'night', corners: 'square', spacing: 'compact', align: 'left' }
    },
    Expressive: {
      reason: 'A heavy title on yellow gives a short film name the emphasis of a festival poster.',
      trade: 'Long titles can wrap awkwardly in capitals.',
      alternative: 'Try Editorial for a longer name.',
      settings: { type: 'poster', palette: 'sun', corners: 'round', spacing: 'regular', align: 'right' }
    }
  };
  const priority = byId('priority');
  const apply = byId('apply-suggestion');
  const direction = editor.elements.direction;
  const ticket = byId('ticket');
  const caption = byId('current').querySelector('figcaption');
  const compare = byId('compare');
  const reference = byId('reference');
  const comparison = byId('comparison');
  const output = byId('tokens');
  const status = byId('copy-status');

  // Read only the authored defaults, not styles inherited from the hosting page.
  const roles = byId('ticket-roles').sheet.cssRules[0].style;
  const base = Object.fromEntries(Array.from(roles, key => [key.slice('--ds-'.length), roles.getPropertyValue(key).trim()]));
  const components = byId('ticket-components').textContent.trim();
  let css;

  function suggest() {
    const name = priorities[priority.value];
    byId('recommendation').hidden = !name;
    if (!name) return;
    const { reason, trade, alternative } = presets[name];
    byId('suggested').textContent = `Try ${name}.`;
    byId('reason').textContent = reason;
    byId('trade-off').textContent = trade;
    byId('alternative').textContent = alternative;
    apply.textContent = `Apply ${name}`;
  }

  function render() {
    const name = direction.value;
    const params = new URLSearchParams({ style: name });
    const values = { ...base };
    let edited = false;
    for (const field of fields) {
      const id = byId(field).value;
      Object.assign(values, choices[field][id][1]);
      params.set(field, id);
      if (id !== presets[name].settings[field]) edited = true;
    }
    const declarations = Object.entries(values).map(([key, value]) => `  --ds-${key}: ${value};`).join('\n');
    ticket.style.cssText = declarations;
    css = `.design-style {\n${declarations}\n}\n\n${components}\n`;
    output.textContent = css;
    caption.textContent = `Current · ${name}${edited ? ' (edited)' : ''}`;
    byId('preferences').href = `preferences.html?${params}`;
    status.textContent = '';
  }

  function chooseDirection() {
    const { settings } = presets[direction.value];
    for (const field of fields) byId(field).value = settings[field];
    render();
  }

  function clearComparison() {
    reference.hidden = true;
    reference.querySelector('.ticket')?.remove();
    compare.textContent = 'Pin a copy';
    compare.setAttribute('aria-expanded', 'false');
    comparison.textContent = 'Keep the cinema artwork and wording the same. Pin one version, then compare how easily you can find the film and seat.';
  }

  compare.addEventListener('click', () => {
    if (!reference.hidden) return clearComparison();
    const pin = ticket.cloneNode(true);
    pin.id = 'pinned-ticket';
    pin.querySelector('.visit').id = 'pinned-visit';
    pin.querySelector('.action').href = '#pinned-visit';
    pin.querySelector('.return').href = '#pinned-ticket';
    reference.querySelector('figcaption').textContent = caption.textContent.replace('Current', 'Pinned');
    reference.append(pin);
    reference.hidden = false;
    compare.textContent = 'Remove copy';
    compare.setAttribute('aria-expanded', 'true');
    const labels = fields.map(field => byId(field).selectedOptions[0].textContent);
    comparison.textContent = `Pinned: ${labels.join(' · ')}.`;
  });

  // Capture the authored specimen before editing. Never serialize the live preview,
  // its transient state, or the surrounding editor into the standalone document.
  const specimen = ticket.cloneNode(true);
  for (const [from, to] of [['h3', 'h1'], ['h4', 'h2']]) {
    const original = specimen.querySelector(from);
    const heading = document.createElement(to);
    heading.className = original.className;
    heading.textContent = original.textContent;
    original.replaceWith(heading);
  }
  const textInputs = byId('edit-copy').querySelectorAll('input, textarea');
  const text = input => input.value.trim() || input.defaultValue;
  for (const input of textInputs) {
    const slot = ticket.querySelector(`.${input.id}`);
    input.defaultValue = slot.textContent;
    input.addEventListener('input', () => { slot.textContent = text(input); });
  }

  function downloadPage() {
    for (const input of textInputs) specimen.querySelector(`.${input.id}`).textContent = text(input);
    const title = document.createElement('title');
    title.textContent = `${text(byId('film'))} · ${text(byId('venue'))}`;
    const html = `<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  ${title.outerHTML}
  <style>
${css}  </style>
</head>
<body style="margin: 0; padding: clamp(1rem, 4vw, 3rem); background: #fff">
  <main>
    ${specimen.outerHTML}
  </main>
</body>
</html>
`;
    Workshop.download(html, 'design-style.html', 'text/html');
  }

  for (const field of fields) {
    const select = byId(field);
    for (const [id, [label]] of Object.entries(choices[field])) select.add(new Option(label, id));
    select.addEventListener('change', render);
  }
  editor.addEventListener('submit', event => event.preventDefault());
  priority.addEventListener('change', suggest);
  apply.addEventListener('click', () => {
    direction.value = priorities[priority.value];
    chooseDirection();
  });
  editor.querySelector('.directions').addEventListener('change', chooseDirection);
  byId('reset-style').addEventListener('click', () => {
    editor.reset();
    byId('edit-copy').open = false;
    for (const input of textInputs) ticket.querySelector(`.${input.id}`).textContent = input.defaultValue;
    suggest();
    clearComparison();
    chooseDirection();
  });
  byId('copy').addEventListener('click', () => Workshop.copy(css, output, status));
  byId('download').addEventListener('click', () => Workshop.download(css, 'design-style.css', 'text/css'));
  byId('download-html').addEventListener('click', downloadPage);

  clearComparison();
  chooseDirection();
  for (const id of ['directions', 'details', 'compare', 'comparison', 'exports']) byId(id).hidden = false;
})();
