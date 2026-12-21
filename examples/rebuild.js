(() => {
  'use strict';

  // The illustrations are part of the references, not the extracted patterns.
  const samples = {
    program: {
      hint: 'Look at the pale line under the date. How much contrast does it have?',
      title: 'Open Rooms · North Gallery',
      lines: ['North Gallery', 'Visitor details', 'A weekend of installations', 'Open Rooms',
              '16 May · 11:00', 'Free entry via the garden', 'Gallery 04'],
      destination: 4,
      html: `<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Signal Field</title>
        <style>
          * { box-sizing: border-box }
          body { margin: 0; padding: 40px 56px; min-height: 800px; display: flex; flex-direction: column;
                 justify-content: space-between; gap: 24px; background: #ffffff; color: #0b201e;
                 font: 26px/1.25 Arial, sans-serif }
          h1, p { margin: 0 }
          header, main, footer { display: flex; justify-content: space-between; align-items: center; gap: 28px }
          header { padding-bottom: 20px; border-bottom: 3px solid; font-weight: 700 }
          a { display: block; padding: 15px 30px; background: #0b201e; color: #ffffff; font-size: 23px; text-decoration: none }
          section, footer div { display: flex; flex-direction: column }
          section { gap: 48px }
          section p { color: #00685f; font-weight: 700; font-size: 29px }
          h1 { font: 900 170px/1 Arial, sans-serif; letter-spacing: -10px }
          .print { width: 442px; height: 442px; position: relative }
          .print span { position: absolute; width: 62%; height: 62%; border: 3px solid #0b201e; border-radius: 50% }
          .print .disc { right: 0; top: 0; border: 0; background: #26d7bf }
          .print .sun { left: 0; bottom: 0; border: 0; background: #c9fa5f }
          footer { padding-top: 24px; border-top: 3px solid; font-size: 32px; font-weight: 700 }
          footer div { gap: 6px }
          .doors { font-weight: 400; font-size: 22px; color: #999999 }
          @media (max-width: 850px) {
            body { padding: 24px; gap: 28px; min-height: 0; font-size: 18px }
            header { gap: 12px }
            a { padding: 12px; font-size: 16px }
            main, footer { flex-direction: column; align-items: start; gap: 16px }
            section { gap: 12px }
            section p, .doors { font-size: 17px }
            h1 { font-size: 24vw; letter-spacing: -4px }
            .print { width: 72vw; height: 72vw; align-self: center }
            .print span { border-width: 1px }
            footer { font-size: 22px }
          }
        </style></head><body>
        <header><p>Common Stage</p><a href="#visit">Plan a visit</a></header>
        <main><section><p>Sound &amp; light festival</p><h1>Signal<br>Field</h1></section>
          <div class="print"><span class="disc"></span><span class="sun"></span>
            ${Array.from({length: 20}, (_, i) => `<span style="left:${2 * i}%;bottom:${2 * i}%"></span>`).join('')}
          </div>
        </main>
        <footer id="visit"><div><p>24 May · 19:00</p><p class="doors">Doors open at 18:30</p></div><p>Hall 02</p></footer>
      </body></html>`
    },
    calendar: {
      hint: 'The heading spans two columns. Inspect the groups to see how the calendar fits together.',
      title: 'Sunday at the museum',
      lines: ['Sunday at the museum', '10:30 · Level 2', 'The print room', 'Explore the woodcut collection with a curator.',
              '14:00 · Atrium', 'Clay in motion', 'Watch artists shape a piece from start to finish.'],
      html: `<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Studio workshops</title>
        <style>
          * { box-sizing: border-box }
          body { margin: 0; padding: 64px; display: grid; grid-template-columns: 1fr 1fr; gap: 32px;
                 min-height: 800px; align-content: center; background: #eef2ec; color: #182d29;
                 font: 32px/1.4 Arial, sans-serif }
          h1, h2, p { margin: 0 }
          h1 { grid-column: 1 / -1; font: 400 110px/1.1 Georgia, serif; letter-spacing: -5px }
          section { display: flex; flex-direction: column; gap: 36px; padding: 44px; background: #163c39; color: white }
          .afternoon { background: #b8efe1; color: #102d28 }
          h2 { font: 400 64px/1.1 Georgia, serif }
          .time { font: 700 26px/1.3 monospace; border-bottom: 2px solid; padding-bottom: 28px }
          @media (max-width: 850px) {
            body { grid-template-columns: 1fr; gap: 16px; padding: 20px; font-size: 19px; min-height: 0 }
            h1 { font-size: 44px; letter-spacing: -1px }
            section { gap: 16px; padding: 20px }
            .time { font-size: 18px; padding-bottom: 16px }
            h2 { font-size: 34px }
          }
        </style></head><body>
        <h1>Studio workshops</h1>
        <section><p class="time">09:00 · Studio A</p><h2>Quiet colour</h2><p>Mix natural pigments and build a palette from the garden.</p></section>
        <section class="afternoon"><p class="time">13:30 · Studio B</p><h2>Paper forms</h2><p>Fold, cut and assemble a small sculpture from a single sheet.</p></section>
      </body></html>`
    }
  };

  const $ = id => document.getElementById(id);
  const steps = ['source', 'inspect', 'edit', 'result'];
  const kinds = {group: 'Group', h1: 'Heading 1', h2: 'Heading 2', h3: 'Heading 3', p: 'Paragraph', link: 'Link', action: 'Action'};
  const families = {serif: 'Serif', sans: 'Sans serif', mono: 'Monospace'};
  const sheet = $('preview-sheet');
  const map = $('block-map');
  const example = () => samples[$('source-choice').value];
  const number = n => Number(n.toFixed(2));
  const px = n => `${number(n)} px`;
  let step = 'source';
  let source = null;
  let output = '';
  let building = false;
  let selected = 0;
  let wire = false;
  let narrow = false;
  // Changing a source or draft retires any in-flight file read or frame inspection.
  let revision = 0;

  function element(tag, text, className) {
    const node = document.createElement(tag);
    if (text !== undefined) node.textContent = text;
    if (className) node.className = className;
    return node;
  }

  function clearError() {
    $('rebuild-error').textContent = '';
    document.querySelector('[aria-invalid="true"]')?.removeAttribute('aria-invalid');
  }

  function showError(message, field) {
    $('rebuild-error').textContent = message;
    if (field) {
      field.setAttribute('aria-invalid', 'true');
      field.setCustomValidity(message);
      field.reportValidity();
      field.setCustomValidity('');
    } else {
      $('rebuild-error').focus();
    }
  }

  function scaleSheet() {
    sheet.style.setProperty('--scale', sheet.getBoundingClientRect().width / (narrow ? 320 : 1280));
  }
  new ResizeObserver(scaleSheet).observe(sheet);

  function pageBy(direction) {
    const frame = $(`${step}-preview`).firstElementChild;
    const page = frame.contentDocument.scrollingElement;
    const height = page.scrollHeight;
    page.scrollTo({top: direction ? page.scrollTop + direction * 740 : 0, behavior: 'instant'});
    const y = Math.round(page.scrollTop);
    $('page-tools').hidden = height <= 800;
    $('page-up').disabled = y <= 0;
    $('page-down').disabled = y + 800 >= height;
    $('page-range').textContent = `${y + 1}–${y + 800} of ${height} px`;
  }

  function showPreview() {
    const result = building || step === 'result';
    const mapping = !building && (step === 'inspect' || step === 'edit');
    const host = result ? $('result-preview') : $('source-preview');
    const frame = host.firstElementChild;
    const measured = result ? Boolean(output) : Boolean(source);
    $('source-preview').hidden = result;
    $('result-preview').hidden = !result;
    $('preview-title').textContent = result ? 'Rebuilt page' : mapping ? 'Block map' : 'Reference';
    $('preview-size').textContent = narrow ? '320 × 800' : '1280 × 800';
    $('preview-narrow').hidden = mapping || !measured || !frame;
    $('preview-narrow').textContent = narrow ? 'View 1280 px' : 'View 320 px';
    $('preview-wire').hidden = !mapping || !frame;
    $('preview-wire').textContent = wire ? 'Show page' : 'Wireframe';
    map.hidden = !mapping;
    map.classList.toggle('wire', wire || !frame);
    $('map-tools').hidden = !mapping;
    $('new-line').hidden = step !== 'edit';
    $('page-tools').hidden = true;
    sheet.classList.toggle('narrow', narrow);
    sheet.hidden = !mapping && !frame;
    $('preview-note').textContent = '';
    if (sheet.hidden) {
      $('preview-status').textContent = $('source-choice').value === 'blueprint'
        ? 'Open a blueprint to explore its block map.'
        : 'Decompose static HTML to see its layout here.';
      return;
    }
    $('preview-status').textContent = '';
    if (!measured) {
      $('preview-note').textContent = 'Rendering and measuring…';
    } else if (mapping) {
      $('map-help').textContent = step === 'edit'
        ? 'Select a block to edit its new text. The map shows the original layout.'
        : 'Select a box or choose a block from the list. Press Enter on the map to cycle through blocks.';
      if (frame) {
        frame.style.width = '1280px';
        frame.contentWindow.scrollTo({top: 0, behavior: 'instant'});
      }
    } else {
      frame.style.width = narrow ? '320px' : '1280px';
      pageBy(0);
      $('preview-note').textContent = result ? 'Rendered from the new HTML. Switch widths to inspect reflow.'
        : example()?.hint || 'Only the first wide screen is used for the blueprint.';
    }
    scaleSheet();
  }

  function mountFrame(generated) {
    const frame = document.createElement('iframe');
    frame.title = generated ? 'Rebuilt page preview' : 'Reference preview';
    frame.tabIndex = -1;
    frame.setAttribute('aria-hidden', 'true');
    $(generated ? 'result-preview' : 'source-preview').replaceChildren(frame);
    showPreview();
    return frame;
  }

  function enter(next) {
    if (building) discardResult();
    clearError();
    step = next;
    narrow = false;
    for (const name of steps) {
      $(name).hidden = name !== step;
      const button = $(`step-${name}`);
      if (name === step) button.setAttribute('aria-current', 'step');
      else button.removeAttribute('aria-current');
    }
    $('checks').hidden = step !== 'inspect' && step !== 'result';
    $('jump-checks').hidden = $('checks').hidden;
    $('jump-checks').textContent = step === 'result' ? 'Compare measured checks' : 'See reference checks';
    $('checks-title').textContent = step === 'result' ? 'Compare measurements' : 'Reference measurements';
    $('result-report').hidden = step !== 'result';
    if (step === 'edit') selectBlock(selected);
    showPreview();
    $(`${step}-heading`).focus({preventScroll: true});
    $('workbench').scrollIntoView({block: 'start'});
  }

  function discardResult() {
    revision++;
    building = false;
    output = '';
    $('compose').disabled = false;
    $('compose').textContent = 'Rebuild and check';
    $('step-result').disabled = $('download-html').disabled = true;
    $('result-preview').replaceChildren();
    $('result-report').replaceChildren();
    $('changes').replaceChildren();
  }

  function changeSource() {
    clearError();
    discardResult();
    source = null;
    narrow = wire = false;
    $('source-preview').replaceChildren();
    $('source-report').replaceChildren();
    $('copy-fields').replaceChildren();
    $('page-title').value = $('page-lang').value = '';
    $('block-select').replaceChildren();
    $('block-metrics').replaceChildren();
    map.replaceChildren();
    $('new-line').textContent = '';
    $('source-warning').hidden = true;
    $('step-inspect').disabled = $('step-edit').disabled = $('download-blueprint').disabled = true;
    $('decompose').disabled = false;
    const blueprint = $('source-choice').value === 'blueprint';
    $('decompose').textContent = blueprint ? 'Open blueprint' : 'Decompose design';
    $('paste').hidden = Boolean(example());
    $('source-label').textContent = blueprint ? 'Blueprint JSON' : 'Static HTML';
    if (example()) loadSource(false);
    else showPreview();
  }

  async function readFile() {
    const file = $('source-file').files[0];
    if (!file) return;
    $('source-html').value = '';
    $('source-choice').value = /\.json$/i.test(file.name) ? 'blueprint' : 'custom';
    changeSource();
    if (!/\.(html?|json)$/i.test(file.name) || file.size > 1048576) {
      $('source-file').value = '';
      showError('Choose an .html, .htm or .json file no larger than 1 MiB.', $('source-file'));
      return;
    }
    const request = revision;
    $('decompose').disabled = true;
    $('preview-status').textContent = 'Reading the file…';
    try {
      const bytes = await file.arrayBuffer();
      if (request !== revision) return;
      $('source-html').value = new TextDecoder('utf-8', {fatal: true}).decode(bytes);
    } catch {
      if (request === revision) {
        $('source-file').value = '';
        showError('This file could not be read as UTF-8. Save it as UTF-8 and try again.', $('source-file'));
      }
    } finally {
      if (request === revision) {
        $('decompose').disabled = false;
        showPreview();
      }
    }
  }

  async function loadSource(open) {
    clearError();
    if (!source) {
      const text = example()?.html ?? $('source-html').value;
      if (!text.trim()) {
        showError('Paste a source or open a local file first.', $('source-html'));
        return;
      }
      const request = ++revision;
      $('decompose').disabled = true;
      try {
        const measured = $('source-choice').value === 'blueprint'
          ? {pattern: RebuildDesign.parse(text), report: null}
          : await ReferenceFrame.inspect(mountFrame(false), text);
        if (request !== revision) return;
        source = measured;
      } catch (error) {
        if (request !== revision) return;
        $('source-preview').replaceChildren();
        showPreview();
        showError(error.message, example() ? null : $('source-html'));
        return;
      } finally {
        if (request === revision) $('decompose').disabled = false;
      }
    }
    if (!open) {
      showPreview();
      return;
    }
    if ($('step-inspect').disabled) {
      buildInspector();
      buildEditor();
      showReport('source-report', 'Reference', source.report);
      $('source-warning').hidden = false;
      $('decompose').textContent = 'Return to blueprint';
      $('step-inspect').disabled = $('step-edit').disabled = $('download-blueprint').disabled = false;
    }
    enter('inspect');
  }

  function buildInspector() {
    const {nodes, styles, omissions} = source.pattern;
    $('block-count').textContent = `${nodes.length} blocks · ${styles.length} styles`;
    $('omissions').textContent = omissions.length ? `Also omitted: ${omissions.join(', ')}.` : 'No other omissions reported.';
    const boxes = document.createDocumentFragment();
    const options = document.createDocumentFragment();
    nodes.forEach(({kind, layout, box}, i) => {
      const label = kind === 'group' ? `Group · ${layout}` : kinds[kind];
      options.append(new Option(`Block ${i} · ${label}`, String(i)));
      const rect = element('span');
      rect.dataset.block = i;
      rect.setAttribute('aria-hidden', 'true');
      if (kind !== 'group') rect.className = 'leaf';
      const [x, y, w, h] = box;
      const left = Math.max(0, x), top = Math.max(0, y);
      const right = Math.min(1280, x + w), bottom = Math.min(800, y + h);
      rect.hidden = right <= left || bottom <= top;
      rect.style.left = `${left / 12.8}%`;
      rect.style.top = `${top / 8}%`;
      rect.style.width = `${(right - left) / 12.8}%`;
      rect.style.height = `${(bottom - top) / 8}%`;
      boxes.append(rect);
    });
    map.replaceChildren(boxes);
    $('block-select').replaceChildren(options);
    const heading = nodes.findIndex(node => node.kind === 'h1');
    selectBlock(heading >= 0 ? heading : source.pattern.content.items[0].node);
  }

  function showLine() {
    const {styles, nodes} = source.pattern;
    const type = $('design-type').value;
    $('new-line').dataset.type = type === 'inherit' ? styles[nodes[selected].style].font : type;
    $('new-line').textContent = $(`text-${selected}`).value || 'Enter new text for this block.';
  }

  function selectBlock(index) {
    const {nodes, styles, content} = source.pattern;
    if (step === 'edit' && nodes[index].kind === 'group') {
      index = content.items.find(item => item.node > index).node;
    }
    map.children[selected]?.classList.remove('selected');
    selected = index;
    const rect = map.children[index];
    rect.classList.add('selected');
    $('block-select').value = index;
    const {kind, parent, layout, style, box} = nodes[index];
    $('block-caption').textContent = `Block ${index} · ${kinds[kind]}${rect.hidden ? ' · Outside viewport' : ''}`;
    if (step === 'edit') showLine();

    const metrics = $('block-metrics');
    metrics.replaceChildren();
    function row(label, text, colour) {
      const value = element('dd', text);
      if (colour) {
        const swatch = element('span', '', 'swatch');
        swatch.style.backgroundColor = colour;
        value.prepend(swatch);
      }
      metrics.append(element('dt', label), value);
    }
    const token = styles[style];
    const [x, y, w, h] = box;
    const leading = token.leading === null ? 'normal' : number(token.leading);
    row('Group', parent === null ? 'Page root' : `Inside block ${parent} · ${nodes[parent].layout}`);
    if (kind === 'group') row('Layout', `${layout} · ${px(token.gap)} gap`);
    row('Box', `${number(w)} × ${px(h)} · x ${number(x)}, y ${number(y)}`);
    row('Type', `${families[token.font]} · ${px(token.size)} / ${leading}`);
    row('Weight', `${number(token.weight)} · ${token.align} aligned`);
    row('Ink', token.ink || 'Not resolved', token.ink);
    row('Paper', token.paper || 'No solid layer recorded', token.paper);
    row('Padding', `${token.padding.map(number).join(' ')} px`);
    row('Radius', px(token.radius));
  }

  function mapClick(event) {
    const hit = event.target.dataset.block;
    const next = hit === undefined ? (selected + 1) % map.children.length : Number(hit);
    selectBlock(next);
    if (step === 'edit') $(`text-${selected}`).focus();
  }

  function buildEditor() {
    const {content, nodes} = source.pattern;
    const sample = example();
    const preset = sample && sample.lines.length === content.items.length;
    $('copy-intro').textContent = preset ? 'New example copy is ready. Edit any line or rebuild it as it is.'
      : 'Fill the page title and every block. The original measurements stay unchanged.';
    $('page-title').value = preset ? sample.title : content.title;
    $('page-lang').value = content.lang;
    $('design-type').value = 'inherit';
    $('link-hint').hidden = !content.items.some(item => 'href' in item);
    $('skip-fields').hidden = !preset && content.items.length < 10;
    const fragment = document.createDocumentFragment();
    function addInput(node, field, title, value) {
      const group = element('div', undefined, 'field');
      const label = element('label', `${title} `);
      label.append(element('span', `· Block ${node}`));
      const link = field === 'href';
      const input = element(link ? 'input' : 'textarea');
      input.id = label.htmlFor = `${field}-${node}`;
      input.dataset.node = node;
      input.dataset.field = field;
      input.required = true;
      input.value = value;
      if (link) {
        input.inputMode = 'url';
        input.spellcheck = false;
        input.autocapitalize = 'off';
        input.setAttribute('aria-describedby', 'link-hint');
      } else {
        input.rows = 2;
        input.dir = 'auto';
      }
      group.append(label, input);
      fragment.append(group);
    }
    content.items.forEach(({node, text, href}, i) => {
      const label = href === undefined ? kinds[nodes[node].kind] : 'Link text';
      addInput(node, 'text', label, preset ? sample.lines[i] : text);
      if (href !== undefined) {
        const destination = preset ? `#block-${content.items[sample.destination].node}` : href;
        addInput(node, 'href', 'Destination', destination);
      }
    });
    $('copy-fields').replaceChildren(fragment);
    $('copy-progress').textContent = 'The new page will be rendered and measured separately.';
  }

  // A font override can merge otherwise distinct styles. Remap only the proposal.
  function withTypeface(pattern, font) {
    if (font === 'inherit') return pattern;
    const styles = [];
    const ids = new Map();
    const indices = pattern.styles.map(style => {
      const key = JSON.stringify([style.paper?.toLowerCase(), style.ink?.toLowerCase(), style.size, style.weight,
                                  style.leading, style.align, style.padding, style.gap, style.radius]);
      if (!ids.has(key)) {
        ids.set(key, styles.length);
        styles.push({...style, font});
      }
      return ids.get(key);
    });
    return {...pattern, styles, nodes: pattern.nodes.map(node => ({...node, style: indices[node.style]}))};
  }

  function draft(blank) {
    const {pattern} = source;
    const items = pattern.content.items.map(({node, href}) => {
      const item = {node, text: blank ? '' : $(`text-${node}`).value};
      if (href !== undefined) item.href = blank ? '' : $(`href-${node}`).value;
      return item;
    });
    const title = blank ? '' : $('page-title').value;
    const lang = blank ? 'en' : $('page-lang').value;
    return {...pattern, content: {title, lang, items}};
  }

  async function compose(event) {
    event.preventDefault();
    clearError();
    if (output) {
      enter('result');
      return;
    }
    const font = $('design-type').value;
    let proposal;
    try {
      proposal = RebuildDesign.compose(withTypeface(draft(false), font));
    } catch (error) {
      showError(error.message, $('edit').querySelector(':invalid'));
      return;
    }
    const request = ++revision;
    building = true;
    $('compose').disabled = true;
    $('compose').textContent = 'Checking the new page…';
    let observation;
    try {
      observation = await ReferenceFrame.inspect(mountFrame(true), proposal.html, {generated: true});
    } catch (error) {
      if (request !== revision) return;
      discardResult();
      showPreview();
      showError(error.message);
      return;
    }
    if (request !== revision) return;
    building = false;
    output = proposal.html;
    showReport('result-report', 'Rebuilt page', observation.report);
    if (font !== 'inherit') $('changes').append(element('li', `Your choice: ${families[font]} throughout.`));
    for (const note of proposal.notes) $('changes').append(element('li', note));
    $('compose').disabled = $('step-result').disabled = $('download-html').disabled = false;
    $('compose').textContent = 'Return to result';
    $('copy-progress').textContent = 'Up to date. Changing any field clears the previous result.';
    enter('result');
  }

  function ratioText({ratio, minimum}) {
    const rounded = ratio.toFixed(2);
    return minimum !== null && ratio < minimum && Number(rounded) === minimum
      ? `<${minimum}:1` : `${rounded}:1`;
  }
  const floorText = run => run.minimum === null ? 'floor needs review' : `floor ${run.minimum}:1`;

  function showReport(id, title, report) {
    const section = $(id);
    section.replaceChildren(element('h3', title));
    if (!report) {
      section.append(element('p', 'UNKNOWN · The blueprint has no rendered reference. Its original contrast, targets and reflow cannot be checked.'));
      return;
    }
    const {runs, targets, overflow, reviews, unknowns} = report;
    let below = 0, meets = 0;
    let lowest;
    for (const run of runs) {
      if (!lowest || run.ratio < lowest.ratio) lowest = run;
      if (run.minimum === null) continue;
      if (run.ratio < run.minimum) below++;
      else meets++;
    }
    if (lowest) {
      const count = element('p', `${below} below floor · ${meets} meet floor`, 'contrast-count');
      const undecided = runs.length - below - meets;
      if (undecided) count.append(` · ${undecided} to review`);
      if (below) count.classList.add('miss');
      const line = element('p', 'Lowest contrast: ');
      line.append(element('strong', ratioText(lowest), 'ratio'), ` · ${floorText(lowest)}`);
      section.append(count, line);
    } else {
      section.append(element('p', 'UNKNOWN · No contrast samples could be measured.'));
    }
    const narrowLine = element('p', 'Overflow at 320 px: ');
    narrowLine.append(element('strong', px(overflow), 'overflow'));
    section.append(narrowLine);

    function details(label, entries, describe, open = false) {
      if (!entries.length) return;
      const group = element('details');
      group.open = open;
      const list = element('ol');
      for (const entry of entries) {
        const li = element('li', describe(entry));
        if (entry.where) li.append(element('code', entry.where));
        list.append(li);
      }
      group.append(element('summary', `${label} · ${entries.length}`), list);
      section.append(group);
    }
    details('Contrast samples', runs, run => {
      const verdict = run.minimum === null ? 'REVIEW' : run.ratio < run.minimum ? 'Below floor' : 'Meets floor';
      return `${verdict}: ${ratioText(run)} · ${floorText(run)} · ${run.foreground} on ${run.background}`;
    });
    details('Targets', targets, target => `${number(target.w)} × ${px(target.h)} · ${target.hit ? 'Centre hit' : 'Hit needs review'}`);
    details('REVIEW', reviews, text => text, true);
    details('UNKNOWN', unknowns, text => text, true);
  }

  for (const name of steps) $(`step-${name}`).addEventListener('click', () => enter(name));
  $('source-choice').addEventListener('change', () => {
    $('source-file').value = '';
    changeSource();
  });
  $('source-html').addEventListener('input', () => {
    $('source-file').value = '';
    if (source || $('decompose').disabled) changeSource();
    else clearError();
  });
  $('source-file').addEventListener('change', readFile);
  $('decompose').addEventListener('click', () => loadSource(true));
  $('preview-narrow').addEventListener('click', () => {
    narrow = !narrow;
    showPreview();
  });
  $('page-up').addEventListener('click', () => pageBy(-1));
  $('page-down').addEventListener('click', () => pageBy(1));
  $('preview-wire').addEventListener('click', () => {
    wire = !wire;
    map.classList.toggle('wire', wire);
    $('preview-wire').textContent = wire ? 'Show page' : 'Wireframe';
  });
  $('block-select').addEventListener('change', event => selectBlock(Number(event.target.value)));
  map.addEventListener('click', mapClick);
  $('edit-copy').addEventListener('click', () => enter('edit'));
  $('revise').addEventListener('click', () => enter('edit'));
  $('edit').addEventListener('focusin', event => {
    if (event.target.dataset.node) selectBlock(Number(event.target.dataset.node));
  });
  $('edit').addEventListener('input', () => {
    clearError();
    if (output || building) {
      discardResult();
      showPreview();
    }
    $('copy-progress').textContent = 'Edited. Rebuild to check this version.';
    showLine();
  });
  $('edit').addEventListener('submit', compose);
  $('download-blueprint').addEventListener('click', () => {
    Workshop.download(JSON.stringify(draft(true), null, 2), 'blueprint.json', 'application/json');
  });
  $('download-html').addEventListener('click', () => {
    Workshop.download(output, 'rebuilt.html', 'text/html');
  });
  $('workbench').hidden = false;
  changeSource();
})();
