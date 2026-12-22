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
  const {titles, group, lighthouse, plural} = AuditFindings;
  const preview = AuditPreview($('page-preview'), 'The audited page');
  const [, total] = /of (\d+) rules/.exec($('full-audit').textContent);
  // The audit in progress, if any: its kind, and how to abort it. Starting another aborts it.
  let work = null;
  // Counts what the reader has started, so that a slow file can't undo something newer.
  let started = 0;
  // What the findings are about: the HTML that was measured, or a report and its address.
  let measured = null, saved = null;

  function element(tag, text = '', className = '') {
    const node = document.createElement(tag);
    node.textContent = text;
    if (className) node.className = className;
    return node;
  }

  function clearError() {
    $('audit-error').textContent = '';
    for (const field of $('source').querySelectorAll('[aria-invalid]')) field.removeAttribute('aria-invalid');
  }

  function showError(message, field) {
    $('audit-error').textContent = message;
    field?.setAttribute('aria-invalid', 'true');
    $('audit-error').scrollIntoView({block: 'nearest'});
  }

  // Only these errors are written for the reader. Any other can quote the page, so give no more than its kind.
  function explain(error, doing) {
    return error instanceof AuditFrame.PageError || error instanceof AuditAddress.AddressError ? error.message
      : `The audit failed while ${doing} (${error.name}). The fault is ours. Run the full audit below instead.`;
  }

  function select(button, row) {
    $('findings').querySelector('[aria-pressed="true"]')?.setAttribute('aria-pressed', 'false');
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

  function finding(row) {
    const item = element('li'), body = element('div'), note = element('p', '', 'site-note');
    const reading = element(row.places.length ? 'button' : 'div', '', 'reading');
    if (row.rule) {
      reading.append(element('strong', row.value));
      if (row.limit) reading.append(element('span', ` limit ${row.limit}`));
      const where = element('p', row.count ? plural(row.count, 'element') : 'The whole page');
      if (row.labels.shown.length) where.append(': ', words(row.labels));
      body.append(where);
      for (const colour of row.colours || []) {
        const swatch = element('span', '', 'swatch');
        swatch.style.backgroundColor = colour;
        note.append(swatch);
      }
      note.append(row.detail);
    } else {
      reading.append(element('strong', String(row.count)), element('span', ' not measured', 'unseen'));
      body.append(element('p', row.reason));
      note.append(words(row.labels));
    }
    if (note.textContent) body.append(note);
    if (row.places.length) {
      reading.type = 'button';
      reading.setAttribute('aria-pressed', 'false');
      reading.append(element('span', '. Show on the page', 'unseen'));
      reading.addEventListener('click', () => {
        select(reading, row);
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

  function heading(text, href) {
    const title = element('h4'), link = element('a', text);
    link.href = href;
    title.append(link);
    return title;
  }

  function showFindings({below, review, missed, facts, looks = []}) {
    const host = $('findings');
    host.replaceChildren();
    function section(title, rows, facts = []) {
      if (!rows.length && !facts.length) return;
      host.append(element('h3', title));
      let list, rule;
      for (const row of rows) {
        if (!list || row.rule !== rule) {
          rule = row.rule;
          list = element('ul');
          if (rule) host.append(heading(titles[rule], `views/examples.html#ehr-${rule}`));
          if (rule === 'state-target-size') host.append(element('p', 'On touch screens the limit is 44 px. A small control can pass if nothing else is close by.', 'site-note'));
          host.append(list);
        }
        list.append(finding(row));
      }
      if (!list) host.append(list = element('ul'));
      for (const fact of facts) list.append(element('li', fact, 'site-note'));
    }
    section('Failed', below);
    section('To review', review);
    section('Not measured', missed, facts);
    const row = [...below, ...review, ...missed].find(({places}) => places.length);
    if (row) select(host.querySelector('button'), row);
    else preview.show([]);
    // The looks that the page plainly has, in the engine's own words. Each links to its own audit.
    if (looks.length) host.append(element('h3', 'Looks like'));
    for (const {look, says} of looks)
      host.append(heading(look[0].toUpperCase() + look.slice(1), `views/rules.html#look-${look}`), element('p', says, 'site-note'));
  }

  // Never a bare "nothing failed": say in the same breath how much wasn't measured.
  function headline({below, review, missed, text, unstyled, tested}) {
    return [
      below ? `${below} failed` : text ? 'Nothing failed' : 'No text could be measured',
      review && `${review} to review`,
      missed ? (below || text) && `${missed} not measured` : !unstyled && `${total - tested} rules not tested`,
      unstyled && 'some CSS missing'
    ].filter(Boolean).join(', ');
  }

  // Show what was found. Don't pull away a reader who has started on something else meanwhile.
  function present(result) {
    $('findings-title').textContent = headline(result.counts);
    $('unmeasured').textContent = result.unmeasured;
    showFindings(result);
    if (document.activeElement !== document.body && !$('source').contains(document.activeElement)) {
      $('progress').textContent = 'The findings are ready.';
      return;
    }
    $('findings-title').focus({preventScroll: true});
    $('results').scrollIntoView({block: 'start'});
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

  // Stop any audit and forget the last one.
  function discard() {
    work?.abort();
    finish();
    measured = null;
    keep(null);
    preview.clear();
    $('results').hidden = true;
    $('detour').textContent = $('stale').textContent = '';
  }

  // Start an audit. If it takes longer than a blink, say so and offer a way out.
  function start(kind, text) {
    discard();
    started++;
    const controller = new AbortController(), stage = element('span');
    // The stages change too fast to be read out.
    stage.ariaHidden = 'true';
    const timer = setTimeout(() => {
      $('audit').ariaDisabled = chosen() === kind ? 'true' : null;
      $('sample').hidden = true;
      $('cancel').hidden = false;
      $('progress').replaceChildren(`${text} `, stage);
    }, 100);
    work = {kind, timer, abort: () => controller.abort()};
    return {signal: controller.signal, progress: doing => { stage.textContent = `Now ${doing}.`; }};
  }

  // Has the reader changed the HTML since it was measured?
  function checkStale() {
    $('stale').textContent = measured === null || measured === $('source-html').value ? ''
      : 'You changed the HTML. Audit it again to update these findings.';
  }

  // Do the rest of an audit. If it fails, say so. If it was cancelled or replaced, say nothing.
  async function attempt(signal, doing, run) {
    try {
      await run();
    } catch (error) {
      if (signal.aborted) return;
      discard();
      showError(explain(error, doing), error.ours === false ? $('source-html') : null);
    }
  }

  function auditHTML() {
    $('source').elements.source.value = 'html';
    clearError();
    const html = $('source-html').value;
    if (!/<[a-z!]/i.test(html)) {
      showError(html.trim() ? 'No HTML found. To audit an address, choose Web address above.'
        : 'Paste a page first, or try the one with faults.', $('source-html'));
      return;
    }
    const options = start('html', 'Auditing your page.');
    $('findings').replaceChildren();
    $('measured').textContent = $('unmeasured').textContent = '';
    $('findings-title').textContent = 'Measuring…';
    // The page can only be measured while it is laid out.
    $('results').hidden = $('page-preview').hidden = false;
    attempt(options.signal, 'listing the findings', async () => {
      const result = group(await preview.load(html, options));
      options.signal.throwIfAborted();
      finish();
      measured = html;
      checkStale();
      $('measured').textContent = result.measured;
      present(result);
    });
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

  function auditAddress() {
    clearError();
    let address;
    try {
      address = AuditAddress.parse($('source-address').value);
    } catch (error) {
      showError(error.message, $('source-address'));
      return;
    }
    const {signal} = start('address', `Microlink is opening ${new URL(address).host}. This can take half a minute.`);
    attempt(signal, 'reading the report', async () => {
      const report = AuditAddress.read(await AuditAddress.ask(address, signal), address);
      signal.throwIfAborted();
      // Coming back from a rule must not cost another audit either.
      keep({report, address});
      await showReport(signal);
    });
  }

  // The report stays in the browser's history, so that Back shows it again.
  function keep(state) {
    saved = state;
    try {
      history.replaceState(saved, '');
    } catch {}
  }

  async function showReport(signal) {
    const {report, address} = saved, {final, made, tool, browser, screen, picture} = report;
    const pictured = await preview.paste(picture);
    signal.throwIfAborted();
    finish();
    $('detour').textContent = AuditAddress.detour(address, final);
    $('measured').replaceChildren(`Microlink’s ${tool} report on `, element('strong', final), `, made in ${browser}${screen ? ` at ${screen} px wide` : ''} on ${
      made.toLocaleString('en-GB', {day: 'numeric', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit', timeZoneName: 'short'})}.`);
    $('page-preview').hidden = !pictured;
    $('results').hidden = false;
    present(lighthouse(report, pictured));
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
    else auditHTML();
  });
  for (const choice of $('source').elements.source) choice.addEventListener('change', () => {
    clearError();
    // Waiting for one kind of audit doesn't stop anyone starting the other.
    $('audit').ariaDisabled = !$('cancel').hidden && work?.kind === choice.value ? 'true' : null;
  });
  $('source-address').addEventListener('input', () => {
    clearError();
    showAddress();
  });
  $('source-html').addEventListener('input', () => {
    clearError();
    checkStale();
  });
  $('sample').addEventListener('click', () => {
    $('source-html').value = SAMPLE;
    auditHTML();
  });
  $('cancel').addEventListener('click', () => {
    const {kind} = work;
    discard();
    $('progress').textContent = kind === 'address' ? 'Cancelled. It may still count as one of today’s 5.' : 'Cancelled.';
    $('audit').focus();
  });
  // The file chosen last counts. A wrong one changes nothing.
  $('source-file').addEventListener('change', async ({target: input}) => {
    const [file] = input.files, limit = AuditFrame.largest;
    if (!file) return;
    // Let the same file be chosen again after an edit.
    input.value = '';
    clearError();
    if (!/\.html?$/i.test(file.name) || file.size > limit) {
      showError(`Choose a .html or .htm file up to ${limit / 1024 / 1024} MiB.`, input);
      return;
    }
    const mine = ++started;
    let text;
    try {
      text = new TextDecoder('utf-8', {fatal: true}).decode(await file.arrayBuffer());
    } catch {
      if (mine === started) showError('This file isn’t UTF-8 text. Save it as UTF-8 and try again.', input);
      return;
    }
    if (mine !== started) return;
    $('source-html').value = text;
    auditHTML();
  });
  for (const button of document.querySelectorAll('[data-copy]')) {
    button.hidden = false;
    button.addEventListener('click', copyText);
  }
  $('source').hidden = false;
  // A link can fill in the address. Only the button sends it.
  $('source-address').defaultValue = new URLSearchParams(location.search).get('address') || '';
  // A link within the page starts a new entry in the history. It needs the report too.
  addEventListener('hashchange', () => keep(saved));
  // Going back can restore the form, but not its findings.
  addEventListener('pageshow', ({persisted}) => {
    showAddress();
    if (persisted) return;
    const {state} = history;
    if (!state?.report) {
      if ($('source-html').value) auditHTML();
      return;
    }
    const {signal} = start('report', 'Opening the last report.');
    keep(state);
    attempt(signal, 'showing the report', () => showReport(signal));
  });
})();
