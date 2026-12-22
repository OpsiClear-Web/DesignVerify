(() => {
  'use strict';

  const SAMPLE = `<!doctype html>
<html>
<head>
<meta charset="utf-8">
<title>Refill desk</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>
body { margin: 0; font: 13px/1.2 system-ui; color: #8b8f94; background: #fff }
header { display: flex; gap: 6px; padding: 8px 12px; border-bottom: 1px solid #eee }
header a { color: #8b8f94; text-decoration: none; font-size: 11px }
.wrap { padding: 12px; min-width: 900px }
.row { display: flex; justify-content: space-between; padding: 6px; border-bottom: 1px solid #f0f0f0 }
.row.sel { background: #e9f3ff }
.bad { color: #d33 }
.ok { color: #3a3 }
button { font-size: 11px; padding: 2px 6px; border: 1px solid #ddd; background: #fff; color: #999 }
.icon { width: 18px; height: 18px; padding: 0 }
input { border: 1px solid #ddd; font-size: 12px; padding: 3px }
</style>
</head>
<body>
<header>
  <b>Refill desk</b>
  <a href="#">Queue</a>
  <a href="#">Patients</a>
  <a href="#">Queue (all)</a>
  <a href="#">Messages</a>
  <a href="#">Inbox</a>
  <a href="#">Reports</a>
  <a href="#">Settings</a>
</header>
<div class="wrap">
  <h3>Requests</h3>
  <div class="row">
    <span>J. Alvarez</span><span class="ok">●</span><span>Lisinopril 10 mg</span>
    <button>Approve</button><button class="icon">✕</button>
  </div>
  <div class="row sel">
    <span>J. Alvarez</span><span class="bad">●</span><span>Lisinopril 20 mg</span>
    <button>Approve</button><button class="icon">✕</button>
  </div>
  <div class="row">
    <span>M. Chen</span><span class="ok">●</span><span>Metformin 500 mg</span>
    <button>Approve</button><button class="icon">✕</button>
  </div>
  <h3>Note</h3>
  <input placeholder="Reason"><button>OK</button>
  <p>Approvals are sent to the pharmacy immediately.</p>
</div>
</body>
</html>
`;

  const $ = id => document.getElementById(id);
  const {titles, group, lighthouse, leftOut, plural} = AuditFindings;
  const kinds = {group: 'Group', h1: 'Heading 1', h2: 'Heading 2', h3: 'Heading 3', p: 'Text', link: 'Link',
                 action: 'Button', field: 'Field label'};
  const pagePreview = AuditPreview($('page-preview'), 'The audited page');
  const copyPreview = AuditPreview($('copy-preview'), 'The corrected copy');
  let source = null;
  let output = '';
  // The audit or check in progress, if any: its kind, and how to abort it. Starting another aborts it.
  let work = null;
  // Counts what the reader has started, so that a slow file can't undo something newer.
  let started = 0;
  const [, total] = /of (\d+)/.exec($('agents-title').textContent);

  function element(tag, text = '', className = '') {
    const node = document.createElement(tag);
    node.textContent = text;
    if (className) node.className = className;
    return node;
  }

  function clearErrors() {
    for (const error of document.querySelectorAll('.error')) error.textContent = '';
    for (const field of document.querySelectorAll('[aria-invalid]')) field.removeAttribute('aria-invalid');
  }

  function showError(id, message, field) {
    $(id).textContent = message;
    if (field) {
      field.setAttribute('aria-invalid', 'true');
      if (id === 'edit-error') field.focus({preventScroll: true});
    }
    $(id).scrollIntoView({block: 'nearest'});
  }

  function select(button, preview, row) {
    for (const other of button.closest('.findings').querySelectorAll('[aria-pressed="true"]'))
      other.setAttribute('aria-pressed', 'false');
    button.setAttribute('aria-pressed', 'true');
    for (const {contentDocument} of preview.figure.querySelectorAll('iframe')) AuditFrame.theme(contentDocument, row.dark);
    preview.show(row.places, row.narrow);
  }

  // The page's own words. Isolate them, so that text in another direction can't reorder the rest.
  function words({shown, more}) {
    const line = document.createDocumentFragment();
    for (const [i, [label, count]] of shown.entries())
      line.append(i ? ', ' : '', element('bdi', label), count > 1 ? `\u00a0×\u00a0${count}` : '');
    if (more) line.append(` and ${more} more`);
    return line;
  }

  function finding(row, preview) {
    const item = element('li');
    const reading = element(row.places.length ? 'button' : 'div', '', 'reading');
    const body = element('div');
    if (row.rule) {
      const need = row.limit ? `limit ${row.limit}` : row.need;
      reading.append(element('strong', row.value));
      if (need) reading.append(element('span', ` ${need}`));
      const where = element('p', row.count ? plural(row.count, 'element') : 'The whole page');
      if (row.labels.shown.length) where.append(': ', words(row.labels));
      body.append(where);
      const detail = element('p', '', 'site-note');
      for (const colour of row.colours || []) {
        const swatch = element('span', '', 'swatch');
        swatch.style.backgroundColor = colour;
        detail.append(swatch);
      }
      detail.append(row.detail);
      if (row.detail) body.append(detail);
    } else {
      reading.append(element('strong', String(row.count)), element('span', ' not measured', 'unseen'));
      body.append(element('p', row.reason));
      if (row.labels.shown.length) {
        const line = element('p', '', 'site-note');
        line.append(words(row.labels));
        body.append(line);
      }
    }
    if (row.places.length) {
      reading.type = 'button';
      reading.setAttribute('aria-pressed', 'false');
      reading.append(element('span', '. Show on the page', 'unseen'));
      reading.addEventListener('click', () => {
        select(reading, preview, row);
        const {top, bottom} = preview.figure.getBoundingClientRect();
        if (top < 0 || bottom > innerHeight + 1) preview.figure.scrollIntoView({block: 'nearest'});
      });
      // The row is a larger target for the same button.
      item.addEventListener('click', event => {
        if (!event.target.closest('a, button') && getSelection().isCollapsed) reading.click();
      });
    }
    item.append(reading, body);
    return item;
  }

  function showFindings(host, result, preview) {
    host.replaceChildren();
    host.className = 'findings';
    const level = host.id === 'findings' ? 3 : 4;
    function section(title, rows, facts = []) {
      if (!rows.length && !facts.length) return;
      host.append(element(`h${level}`, title));
      let list, rule;
      for (const row of rows) {
        if (!list || row.rule !== rule) {
          rule = row.rule;
          list = element('ul');
          if (rule) {
            const heading = element(`h${level + 1}`, '', 'rule'), link = element('a', titles[rule]);
            link.href = `views/examples.html#ehr-${rule}`;
            heading.append(link);
            host.append(heading);
            if (rule === 'state-target-size' && !row.detail) host.append(element('p', 'A small control can pass if nothing else is close by, or if it’s a link in a sentence.', 'site-note'));
          }
          host.append(list);
        }
        list.append(finding(row, preview));
      }
      if (facts.length) {
        if (!list) host.append(list = element('ul'));
        for (const fact of facts) list.append(element('li', fact, 'site-note'));
      }
    }
    section('Failed', result.below);
    section('To review', result.review);
    section('Not measured', result.missed, result.facts);
    const first = host.querySelector('button');
    const row = [...result.below, ...result.review, ...result.missed].find(({places}) => places.length);
    if (first) select(first, preview, row);
    else preview.show([]);
  }

  // The looks this page plainly has, in the engine's own words. Each links to its own audit.
  function looksLike(host, looks) {
    if (looks.length) host.append(element('h3', 'Looks like'));
    for (const {look, says} of looks) {
      const heading = element('h4', '', 'rule'), link = element('a', look[0].toUpperCase() + look.slice(1));
      link.href = `views/rules.html#look-${look}`;
      heading.append(link);
      host.append(heading, element('p', says, 'site-note'));
    }
  }

  // Never a bare "nothing failed": say in the same breath how much wasn't measured.
  function headline({counts: {below, review, missed, text, unstyled}}, tested = Object.keys(AuditFindings.rules).length) {
    return [
      below ? `${below} failed` : text ? 'Nothing failed' : 'No text could be measured',
      review && `${review} to review`,
      missed ? (below || text) && `${missed} not measured` : !unstyled && `${total - tested} rules not tested`,
      unstyled && 'some CSS missing'
    ].filter(Boolean).join(', ');
  }

  const chosen = () => $('source').elements.source.value;

  // Put the form back as it was before the wait.
  function finish() {
    clearTimeout(work?.timer);
    work = null;
    $('progress').textContent = '';
    $('audit').ariaDisabled = null;
    $('sample').hidden = false;
    $('cancel').hidden = true;
  }

  function stop() {
    work?.abort();
    finish();
  }

  function start(kind) {
    stop();
    started++;
    const controller = new AbortController();
    work = {kind, abort: () => controller.abort()};
    return controller.signal;
  }

  // Start an audit. If it takes longer than a blink, say so and offer a way out.
  function startAudit(kind, text) {
    const signal = start(kind), stage = element('span');
    // The stages change too fast to be read out.
    stage.ariaHidden = 'true';
    work.timer = setTimeout(() => {
      $('audit').ariaDisabled = chosen() === kind ? 'true' : null;
      $('sample').hidden = true;
      $('cancel').hidden = false;
      $('progress').replaceChildren(`${text} `, stage);
    }, 100);
    return {signal, progress: doing => { stage.textContent = `Now ${doing}.`; }};
  }

  // Only these errors are written for the reader. Any other can quote the page, so give no more than its kind.
  function explain(error, doing) {
    return error instanceof AuditFrame.PageError || error instanceof AuditAddress.AddressError ? error.message
      : `The audit failed while ${doing} (${error.name}). The fault is ours. Use the command below instead.`;
  }

  // Show what was found, unless the reader has started on something else meanwhile.
  function present() {
    if (document.activeElement !== document.body && !$('source').contains(document.activeElement)) {
      $('progress').textContent = 'The findings are ready.';
      return;
    }
    $('findings-title').focus({preventScroll: true});
    $('results').scrollIntoView({block: 'start'});
  }

  function discardCopy() {
    output = '';
    $('copy-result').hidden = $('changes').hidden = true;
    $('make-copy').hidden = false;
    copyPreview.clear();
  }

  function discardSource() {
    source = null;
    stop();
    history.replaceState(null, '');
    $('detour').textContent = '';
    discardCopy();
    pagePreview.clear();
    $('results').hidden = $('copy').hidden = $('blocks').hidden = $('download-blueprint').hidden = true;
    $('words').open = false;
    $('stale').textContent = '';
  }

  // Has the reader changed the HTML since it was measured?
  function checkStale() {
    $('stale').textContent = !source?.html || source.html === $('source-html').value ? ''
      : 'You changed the HTML. Audit it again to update these findings.';
  }

  async function audit() {
    $('source').elements.source.value = 'html';
    clearErrors();
    const html = $('source-html').value;
    if (!/<[a-z!]/i.test(html)) {
      showError('audit-error', html.trim() ? 'No HTML found. To audit an address, choose Web address above.'
        : 'Paste a page first, or try the one with faults.', $('source-html'));
      return;
    }
    discardSource();
    const options = startAudit('html', 'Auditing your page.');
    $('findings').replaceChildren();
    $('measured').textContent = $('unmeasured').textContent = '';
    $('findings-title').textContent = 'Measuring…';
    // The page can only be measured while it is laid out.
    $('results').hidden = $('page-preview').hidden = false;
    try {
      const measured = await pagePreview.load(html, options);
      if (options.signal.aborted) return;
      finish();
      showPage(html, measured);
    } catch (error) {
      if (options.signal.aborted) return;
      discardSource();
      showError('audit-error', explain(error, 'listing the findings'), error.ours === false ? $('source-html') : null);
    }
  }

  function showPage(html, measured) {
    const result = group(measured.report);
    source = {...measured, result, html};
    $('findings-title').textContent = headline(result);
    $('measured').textContent = result.measured;
    $('unmeasured').textContent = result.unmeasured;
    checkStale();
    showFindings($('findings'), result, pagePreview);
    looksLike($('findings'), measured.report.looks);
    if (source.pattern) offerCopy(source.own.content);
    present();
  }

  // Show the address exactly as it would be sent, before anyone sends it.
  function showAddress() {
    let address = '';
    try {
      address = AuditAddress.parse($('source-address').value);
    } catch {}
    $('address-sent').textContent = address || 'The address';
    $('address-query').hidden = !address.includes('?');
  }

  async function auditAddress() {
    clearErrors();
    let address;
    try {
      address = AuditAddress.parse($('source-address').value);
    } catch (error) {
      showError('audit-error', error.message, $('source-address'));
      return;
    }
    discardSource();
    const {signal} = startAudit('address', `Microlink is opening ${new URL(address).host}. This can take half a minute.`);
    let report;
    try {
      report = AuditAddress.read(await AuditAddress.ask(address, signal), address);
    } catch (error) {
      if (signal.aborted) return;
      finish();
      showError('audit-error', explain(error, 'reading the report'));
      return;
    }
    if (signal.aborted) return;
    // Coming back from a rule must not cost another audit either.
    try {
      history.replaceState({report, address}, '');
    } catch {}
    openReport(report, address, signal);
  }

  async function openReport(report, address, signal) {
    try {
      const shown = await pagePreview.paste(report.picture);
      if (signal.aborted) return;
      finish();
      showReport(report, address, shown);
    } catch (error) {
      if (signal.aborted) return;
      discardSource();
      showError('audit-error', explain(error, 'showing the report'));
    }
  }

  function showReport(report, address, shown) {
    const {final, made, tool, browser, screen, tested} = report, result = lighthouse(report);
    // Without a picture there is nowhere to show an element.
    for (const row of [...result.below, ...result.review]) row.places = shown ? row.places.filter(({box}) => box) : [];
    $('findings-title').textContent = headline(result, tested);
    $('detour').textContent = AuditAddress.detour(address, final);
    $('measured').replaceChildren(`Microlink’s ${tool} report on `, element('strong', final), `, made in ${browser}${screen ? ` at ${screen} px wide` : ''} on ${
      made.toLocaleString('en-GB', {day: 'numeric', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit', timeZoneName: 'short'})}.`);
    $('unmeasured').textContent = 'Not a pass. Not tested: keyboard use, other widths, a dark theme and anything that opens on a tap or click.';
    pagePreview.figure.hidden = !shown;
    $('results').hidden = false;
    showFindings($('findings'), result, pagePreview);
    present();
  }

  // The file chosen last counts. A wrong one changes nothing.
  async function readFile(input, error, limit, use) {
    const file = input.files[0];
    if (!file) return;
    clearErrors();
    const suffixes = input.accept.split(',');
    if (!suffixes.some(suffix => file.name.toLowerCase().endsWith(suffix)) || file.size > limit) {
      showError(error, `Choose a ${suffixes.join(' or ')} file up to ${limit / 1024 / 1024} MiB.`, input);
    } else {
      const mine = ++started;
      let text;
      try {
        text = new TextDecoder('utf-8', {fatal: true}).decode(await file.arrayBuffer());
      } catch {
        if (mine === started) showError(error, 'This file isn’t UTF-8 text. Save it as UTF-8 and try again.', input);
      }
      if (mine === started && text !== undefined) use(text);
    }
    // Let the same file be chosen again after an edit.
    input.value = '';
  }

  function offerCopy(content) {
    const {pattern, own} = source;
    $('copy').hidden = $('blocks').hidden = false;
    $('download-blueprint').hidden = !source.blueprint;
    $('copy-intro').textContent = own
      ? 'Optional. Keeps your words and the layout of the first 1280 × 800 px, then fixes colour, type and control sizes. Leaves out images and scripts.'
      : 'This blueprint has a layout but no words, and nothing has been measured. Fill in each block, then check the copy.';
    $('make-copy').hidden = !own;
    $('words').open = !own;
    $('page-title').value = content.title;
    $('page-lang').value = content.lang;
    const fields = document.createDocumentFragment();
    for (const {node, text, href, field: control} of content.items) {
      const {kind} = pattern.nodes[node];
      // Another block already holds this field's label.
      if (control && control.label !== null) continue;
      const field = element('div', '', 'field');
      for (const [name, value] of kind === 'link' ? [['text', text], ['href', href]] : [['text', text]]) {
        const label = element('label', `${name === 'href' ? 'Link goes to' : kinds[kind]} · block ${node}`);
        const input = element(name === 'href' ? 'input' : 'textarea');
        input.id = label.htmlFor = `${name}-${node}`;
        input.value = value;
        // A spell checker may send words away.
        input.spellcheck = false;
        if (name === 'href') {
          input.inputMode = 'url';
          input.setAttribute('aria-describedby', 'link-hint');
        } else {
          input.rows = 1;
          input.dir = 'auto';
        }
        field.append(label, input);
      }
      fields.append(field);
    }
    $('copy-fields').replaceChildren(fields);
    const named = new Map(content.items.map(({node, text}) => [node, text]));
    $('block-select').replaceChildren(...pattern.nodes.map(({kind}, i) =>
      new Option(`${i} · ${kinds[kind]}${named.get(i) ? ` · ${named.get(i).slice(0, 40)}` : ''}`, i)));
    showBlock();
  }

  function draft() {
    const {pattern, own} = source;
    const items = (own?.content ?? pattern.content).items.map(item => {
      const draft = {...item, text: $(`text-${item.node}`)?.value ?? item.text};
      if ('href' in item) draft.href = $(`href-${item.node}`)?.value ?? item.href;
      return draft;
    });
    return {...pattern, content: {title: $('page-title').value, lang: $('page-lang').value, items}};
  }

  async function makeCopy(from) {
    clearErrors();
    let proposal;
    try {
      proposal = AuditCopy.compose(draft());
    } catch ({message}) {
      const block = /block (\d+)/.exec(message);
      const field = block ? $(`${/link/.test(message) ? 'href' : 'text'}-${block[1]}`)
        : $(/language/.test(message) ? 'page-lang' : 'page-title');
      $('words').open = true;
      showError('edit-error', message, field);
      return;
    }
    const signal = start('copy');
    output = '';
    $('download-html').disabled = true;
    $('copy-verdict').textContent = 'Checking the copy…';
    $('copy-result').hidden = false;
    try {
      const measured = await copyPreview.load(proposal.html, {generated: true, signal});
      if (signal.aborted) return;
      finish();
      showCopy(proposal, measured);
    } catch (error) {
      if (signal.aborted) return;
      finish();
      discardCopy();
      showError(from, explain(error, 'comparing the copy'));
    }
  }

  function showCopy(proposal, measured) {
    output = proposal.html;
    $('make-copy').hidden = true;
    const after = group(measured.report), before = source.result;
    $('copy-verdict').textContent = headline(after);
    const lost = source.report && leftOut(source.report);
    const count = key => [before?.counts[key], after.counts[key] + (lost?.counts[key] ? ` + ${lost.counts[key]} left out` : '')];
    const has = kind => source.pattern.nodes.some(node => node.kind === kind);
    const loose = [has('action') && 'buttons', has('field') && 'form fields'].filter(Boolean).join(' and ');
    $('compare').tBodies[0].replaceChildren(...[
      ['Failed', ...count('below')], ['To review', ...count('review')], ['Not measured', ...count('missed')],
      ['Lowest text contrast', before?.lowest, after.lowest], ['Smallest control', before?.smallest, after.smallest],
      ['Overflow at 320 px', before?.overflow, after.overflow]
    ].map(([label, was, now]) => {
      const row = element('tr'), head = element('th', label);
      head.scope = 'row';
      row.append(head, element('td', String(was ?? '–')), element('td', String(now)));
      return row;
    }));
    const {unlinked = 0, unnamed = 0, language = true} = source.own || {};
    $('caveats').replaceChildren(...[
      lost?.words && `Left out of the copy: ${lost.words}.`,
      unlinked && `${plural(unlinked, 'link')} had no public address and go${unlinked === 1 ? 'es' : ''} to the top of the copy.`,
      unnamed && `${plural(unnamed, 'control')} had no words. Name ${unnamed === 1 ? 'it' : 'them'} under “Edit the words”.`,
      !language && 'Your page sets no language, so the copy says English.',
      source.pattern.omissions.includes('offscreen') && 'Your page goes further than the copy, which covers only the first 1280 × 800 px.',
      loose && `The copy’s ${loose} do nothing until you connect them.`
    ].filter(Boolean).map(text => element('li', text)));
    $('changes').querySelector('ul').replaceChildren(...proposal.notes.map(note => element('li', note)));
    $('changes').hidden = false;
    $('download-html').disabled = false;
    showFindings($('copy-findings'), after, copyPreview);
    $('copy-verdict').focus({preventScroll: true});
    $('copy-result').scrollIntoView({block: 'start'});
  }

  function showBlock() {
    const {nodes, styles} = source.pattern;
    const {kind, layout, style, box: [x, y, w, h]} = nodes[$('block-select').value];
    const {font, size, weight, leading, ink, paper, padding, gap} = styles[style];
    const number = n => Number(n.toFixed(2));
    const rows = {
      Box: `${number(w)} × ${number(h)} px at ${number(x)}, ${number(y)}`,
      Type: `${font}, ${number(size)} px, weight ${number(weight)}, line ${leading === null ? 'normal' : number(leading)}`,
      Colours: `${ink || 'unknown'} on ${paper || 'no solid background'}`,
      Padding: `${padding.map(number).join(' ')} px`
    };
    if (kind === 'group') rows.Layout = `${layout}, ${number(gap)} px gap`;
    $('block-metrics').replaceChildren(...Object.entries(rows).flatMap(([label, text]) =>
      [element('dt', label), element('dd', text)]));
  }

  function download(text, filename, type) {
    const url = URL.createObjectURL(new Blob([text], {type: `${type};charset=utf-8`}));
    const link = element('a');
    link.href = url;
    link.download = filename;
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  async function copyText({currentTarget: button}) {
    const block = $(button.dataset.copy), status = button.nextElementSibling;
    status.textContent = '';
    try {
      await navigator.clipboard.writeText(block.textContent);
      status.textContent = 'Copied';
    } catch {
      // The page may not have permission to use the clipboard.
      block.focus();
      getSelection().selectAllChildren(block);
      status.textContent = 'Selected. Use your browser’s Copy command.';
    }
  }

  $('source').addEventListener('submit', event => {
    event.preventDefault();
    // Pressing again must not start over, or use up another of the day's audits.
    if (work?.kind === chosen()) return;
    if (chosen() === 'address') auditAddress();
    else audit();
  });
  for (const choice of $('source').elements.source) choice.addEventListener('change', () => {
    clearErrors();
    // Waiting for one kind of audit doesn't stop anyone starting the other.
    $('audit').ariaDisabled = !$('cancel').hidden && work?.kind === choice.value ? 'true' : null;
  });
  $('source-address').addEventListener('input', () => {
    clearErrors();
    showAddress();
  });
  $('cancel').addEventListener('click', () => {
    const {kind} = work;
    discardSource();
    $('progress').textContent = kind === 'address' ? 'Cancelled. It may still count as one of today’s 5.' : 'Cancelled.';
    $('audit').focus();
  });
  $('source-html').addEventListener('input', () => {
    clearErrors();
    checkStale();
  });
  $('sample').addEventListener('click', () => {
    $('source-html').value = SAMPLE;
    audit();
  });
  $('source-file').addEventListener('change', event => readFile(event.target, 'audit-error', AuditFrame.largest, text => {
    $('source-html').value = text;
    audit();
  }));
  $('make-copy').addEventListener('click', () => makeCopy('copy-error'));
  $('edit').addEventListener('submit', event => {
    event.preventDefault();
    makeCopy('edit-error');
  });
  $('edit').addEventListener('input', () => {
    clearErrors();
    if ($('copy-result').hidden) return;
    // A check in progress is of the words as they were.
    stop();
    output = '';
    $('download-html').disabled = true;
    $('copy-verdict').textContent = 'Edited. Check the copy again.';
  });
  $('download-html').addEventListener('click', () => download(output, 'corrected.html', 'text/html'));
  $('download-blueprint').addEventListener('click', () => {
    download(JSON.stringify(source.blueprint, null, 2), 'blueprint.json', 'application/json');
  });
  $('blueprint-file').addEventListener('change', event => readFile(event.target, 'blueprint-error', 1024 * 1024, text => {
    let pattern;
    try {
      pattern = AuditCopy.parse(text);
    } catch (error) {
      showError('blueprint-error', error.message, $('blueprint-file'));
      return;
    }
    discardSource();
    source = {pattern};
    offerCopy(pattern.content);
    $('words').querySelector('summary').focus({preventScroll: true});
    $('copy').scrollIntoView({block: 'start'});
  }));
  $('block-select').addEventListener('change', showBlock);
  for (const button of document.querySelectorAll('[data-copy]')) {
    button.hidden = false;
    button.addEventListener('click', copyText);
  }
  $('source').hidden = $('details').hidden = false;
  // A link can fill in the address. Only the button sends it.
  $('source-address').defaultValue = new URLSearchParams(location.search).get('address') || '';
  // Going back can restore the form, but not its findings.
  addEventListener('pageshow', ({persisted}) => {
    showAddress();
    if (persisted) return;
    if (history.state?.report) openReport(history.state.report, history.state.address, start('report'));
    else if ($('source-html').value) audit();
  });
})();
