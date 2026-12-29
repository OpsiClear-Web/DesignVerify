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
  // If a script is missing, this stops here, and the note in place of the form stays.
  const {titles, group, lighthouse, plural, shorten} = AuditFindings;
  const {PageError, largest} = AuditFrame, {AddressError, bare} = AuditAddress;
  void [colourReader, samplePage, judgePage];
  const preview = AuditPreview($('page-preview'), 'The checked page');
  const total = Number(window.AuditMeta?.total || /of (\d+) rules/.exec($('full-audit').textContent)?.[1] || 0);
  // The check in progress, if any: its kind, its timers and how to abort it. Starting another aborts it.
  let work = null;
  // Counts what the reader has started, so that a slow file can't undo something newer.
  let started = 0;
  // What the findings on show are about: its name, with its HTML or its report. It stays until another check succeeds.
  // They are `old` once anything newer was tried.
  let shown = null, old = false, lastResult = null;
  // What the last visit left unfinished or couldn't keep. It stays beside the buttons until the next check.
  let notice = '';

  function element(tag, text = '', className = '') {
    const node = document.createElement(tag);
    node.textContent = text;
    if (className) node.className = className;
    return node;
  }

  function clearErrors() {
    $('audit-error').textContent = $('file-error').textContent = '';
    for (const field of $('source').querySelectorAll('[aria-invalid]')) field.removeAttribute('aria-invalid');
  }

  // Beside the field it is about, if that can be seen.
  function showError(message, field) {
    const place = $(field === $('source-file') && chosen() === 'html' ? 'file-error' : 'audit-error');
    place.textContent = message;
    field?.setAttribute('aria-invalid', 'true');
    old = true;
    note();
    // On a small screen, keep the pressed button and the field in view too, as far as they fit.
    // Safari doesn't focus a button that is pressed.
    const pressed = $('source').contains(document.activeElement) ? document.activeElement : $('audit');
    for (const node of [pressed, field, place]) if (node) node.scrollIntoView({block: 'nearest'});
  }

  // Only these errors are written for the reader. Any other can quote the page, so give no more than its kind.
  function explain(error, doing) {
    return error instanceof PageError || error instanceof AddressError ? error.message
      : `The check failed while ${doing} (${error.name}). The fault is ours. Try again, or run the full audit below.`;
  }

  function select(button, row, moved) {
    $('findings').querySelector('[aria-pressed="true"]')?.setAttribute('aria-pressed', 'false');
    button.setAttribute('aria-pressed', 'true');
    for (const spellOut of row.cut) spellOut();
    for (const {contentDocument} of preview.figure.querySelectorAll('iframe:not(.pending)')) AuditFrame.theme(contentDocument, row.dark);
    preview.show(row.places, row.narrow, moved);
  }

  // The page's own words, in their own language. Isolate them, so that text in another direction can't reorder the rest.
  // `cut` collects what spells out each shortened name. Without it, no name is shortened.
  function words({shown, more}, cut) {
    const line = document.createDocumentFragment();
    for (const [i, {label, lang, count}] of shown.entries()) {
      const name = element('bdi', cut ? shorten(label) : label), [, own, place] = /^([^“ ]+)( in .+)$/s.exec(label) || [];
      if (own) name.replaceChildren(element('span', own, 'own'), element('span', place, 'site-note'));
      else {
        // Empty means unknown, so that it isn't read as English.
        name.lang = lang || '';
        if (name.textContent !== label) {
          name.title = label;
          cut.push(() => {
            name.textContent = label;
            name.removeAttribute('title');
          });
        }
      }
      line.append(i ? ', ' : '', name, count > 1 ? `\u00a0×\u00a0${count}` : '');
    }
    if (more) line.append(` and ${more} more`);
    return line;
  }

  const preserve = row => row.disposition === 'exempt' || row.disposition === 'intentional';
  function dispositionText(row) {
    const {status, disposition, disposition_reason, translated, next} = row;
    const label = disposition[0].toUpperCase() + disposition.slice(1);
    return `${label} (${status})${translated ? '' : `: ${disposition_reason}`}${preserve(row) && next ? ` ${next}` : ''}`;
  }

  function finding(row, index) {
    const item = element('li'), body = element('div'), note = element('p', '', 'site-note');
    const reading = element(row.places.length ? 'button' : 'div', '', 'reading');
    // Names are spelled out on hover, on focus and when chosen. A row that can't be chosen shows them whole.
    row.cut = [];
    const cut = row.places.length ? row.cut : null;
    if (!row.reason) {
      reading.append(element('strong', row.value));
      if (row.limit) reading.append(element('span', ` limit ${row.limit}`));
      const where = element('p', row.count ? plural(row.count, 'element') : 'The whole page');
      if (row.labels.shown.length) where.append(': ', words(row.labels, cut));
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
      note.append(words(row.labels, cut));
    }
    if (note.textContent) body.append(note);
    body.append(element('p', dispositionText(row), 'disposition'));
    if (row.places.length) {
      reading.type = 'button';
      body.id = `finding-${index}`;
      reading.setAttribute('aria-describedby', body.id);
      reading.setAttribute('aria-pressed', 'false');
      reading.append(element('span', '. Show on the page', 'unseen'));
      reading.addEventListener('focus', () => { for (const spellOut of row.cut) spellOut(); });
      reading.addEventListener('click', () => {
        select(reading, row);
        // Bring all of the picture into view, but never at the cost of the finding.
        const room = Math.min(preview.figure.getBoundingClientRect().bottom - innerHeight, reading.getBoundingClientRect().top - 8);
        if (room > 1) scrollBy({top: room, behavior: 'instant'});
      });
      // The row is a larger target for the same button.
      item.addEventListener('click', event => {
        // The rest of a double press on the button that brought the findings isn't for a row.
        if (!event.target.closest('a, button') && getSelection().isCollapsed && !window.pressGuard?.stray) reading.click();
      });
    }
    item.append(reading, body);
    return item;
  }

  function heading(text, href, meta = '') {
    const title = element('h4'), link = element('a', text);
    link.href = href;
    title.append(link);
    if (meta) {
      const badge = element('span', meta.split(' · ', 2).join(' · '), 'site-note rule-meta');
      badge.title = meta;
      badge.setAttribute('role', 'term');
      badge.setAttribute('aria-label', meta);
      title.append(' ', badge);
    }
    return title;
  }

  function showFindings({below, review, missed, facts}, view) {
    const host = $('findings');
    host.replaceChildren();
    let index = 0;
    function section(title, rows, facts = []) {
      if (!rows.length && !facts.length) return;
      host.append(element('h3', title));
      let list, rule;
      for (const row of rows) {
        const headingRule = row.reason ? null : row.rule;
        if (!list || headingRule !== rule) {
          rule = headingRule;
          list = element('ul');
          if (rule) host.append(heading(titles[rule], AuditFindings.anchor(rule), AuditFindings.ruleMeta(rule)));
          if (rule === 'state-target-size')
            host.append(element('p', 'On touch screens the limit is 44 px. Include a label in the hit area only if it also takes clicks.', 'site-note'));
          host.append(list);
        }
        list.append(finding(row, index++));
      }
      if (!list) host.append(list = element('ul'));
      for (const fact of facts) {
        const item = element('li', fact.detail, 'site-note');
        if (fact.disposition) item.append(` ${dispositionText(fact)}`);
        list.append(item);
      }
    }
    section('Failed', below);
    section('To review', review);
    section('Not measured', missed, facts);
    const rows = [...below, ...review, ...missed].filter(({places}) => places.length);
    const at = rows[view?.row] ? view.row : 0;
    if (rows.length) select(host.querySelectorAll('button')[at], rows[at], view?.moved);
    else preview.show([]);
  }

  // Never a bare "nothing failed": say in the same breath how much wasn't measured or tested.
  function headline({below, review, missed, text, unstyled, unscripted, tested, partial}, changed) {
    const nothing = !below && text;
    return [
      below ? `${below} failed` : !text ? 'No text could be measured' : partial ? 'Incomplete report'
        : changed ? 'No failures reported on the page shown' : unscripted ? 'Nothing failed without the page’s scripts' : 'Nothing failed',
      review && `${review} to review`,
      partial && !nothing && 'incomplete report',
      missed && (below || text) && `${missed} not measured`,
      unstyled && 'some CSS missing',
      unscripted && !nothing && 'scripts not run',
      `${total - tested} rules not tested`
    ].filter(Boolean).join(', ');
  }

  // Whose findings are these, if the reader has moved on?
  function note() {
    $('stale').textContent = !shown ? '' : old ? `These findings are still about ${shown.name}.`
      : shown.typed && shown.html !== $('source-html').value ? 'You changed the HTML. Check it again to update these findings.' : '';
  }

  // Keep a report in this tab's history, so that Back and a reload don't cost another check. Browsers write the history
  // to disk, so keep nothing of a page that was pasted or opened. It may be private. The sample is ours.
  function keep() {
    try {
      history.replaceState(shown?.report ? shown : shown?.sample ? {id: shown.id, sample: true} : null, '');
    } catch {
      history.replaceState(null, '');
    }
  }

  // Put new findings in place of the old ones. `view` is how the reader left these same findings.
  function present(source, result, view) {
    // Nobody is anywhere in particular if the focus is on the page itself, or on `main`. That is where a click on plain
    // text puts it, and in Safari a press on a button too.
    const focused = document.activeElement, form = $('source').getBoundingClientRect(), idle = focused.contains($('source'));
    const next = $('full-audit'), {top} = next.getBoundingClientRect(), {report} = source;
    // Whoever is at the form, or in the old findings that are about to go, wants the new ones.
    const waiting = $('results').contains(focused) ||
      (idle || $('source').contains(focused)) && (form.bottom > 0 && form.top < innerHeight || top >= innerHeight);
    // Put the reader back where they were, unless they have moved on meanwhile.
    const still = view && idle && Math.abs(scrollY - view.from) < 2;
    shown = null;
    finish();
    $('findings-title').textContent = headline(result.counts, report?.changed);
    $('detour').textContent = report ? AuditAddress.detour(source.address, report.final, report.changed) : '';
    if (report) {
      const {final, made, tool, browser, screen} = report;
      $('measured').replaceChildren(`${tool} report on `, element('strong', final), `, made in ${browser}${screen ? ` at ${screen} px wide` : ''} on ${
        made.toLocaleString('en-GB', {day: 'numeric', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit', timeZoneName: 'short'})}.`);
    } else {
      const name = element('strong', source.name);
      if (source.typed && source.title) name.append(', ', element('bdi', `“${AuditFindings.cut(source.title, 300)}”`));
      $('measured').replaceChildren('From ', name, `. ${result.measured}`);
    }
    $('unmeasured').textContent = result.unmeasured || '';
    if (result.review.some(preserve) || result.missed.some(preserve))
      $('unmeasured').append(' Check unresolved cases. Exempt and intentional findings aren’t repair requests.');
    $('copy-summary-status').textContent = '';
    setAgentCommand(source);
    $('page-preview').hidden = result.pictured === false;
    $('results').hidden = false;
    showFindings(result, view);
    shown = source;
    lastResult = {source, result};
    old = false;
    renderAbductive(result);
    note();
    keep();
    if (still) {
      if (arrival === 'back_forward') $('results').querySelectorAll('a, button')[view.focus]?.focus({preventScroll: true});
      scrollTo({top: view.y, behavior: 'instant'});
    } else if (waiting && !view) {
      $('findings-title').focus({preventScroll: true});
      $('results').scrollIntoView({block: 'start'});
    } else {
      // Don't pull away a reader who has started on something else, and keep what they are reading where it is.
      $('progress').textContent = 'The findings are ready.';
      if (top < innerHeight) scrollBy({top: next.getBoundingClientRect().top - top, behavior: 'instant'});
    }
    history.scrollRestoration = 'auto';
  }

  const chosen = () => $('source').elements.source.value;

  // A page can only be measured while it is laid out, so lay out what is hidden, but out of sight.
  function layOut() {
    for (const node of [$('results'), $('page-preview')]) if (node.hidden) {
      node.hidden = false;
      node.classList.add('measuring');
    }
  }

  // Put the form back as it was before the wait.
  function finish() {
    for (const timer of work?.timers || []) clearTimeout(timer);
    for (const node of [$('results'), $('page-preview')]) if (node.classList.contains('measuring')) {
      node.classList.remove('measuring');
      node.hidden = true;
    }
    $('progress').textContent = notice;
    $('audit').ariaDisabled = null;
    $('sample').hidden = false;
    // A hidden button would drop its focus.
    if (document.activeElement === $('cancel')) $(work?.kind === 'sample' ? 'sample' : 'audit').focus({preventScroll: true});
    $('cancel').hidden = true;
    work = null;
  }

  // Start a check. If it takes longer than a blink, say so and offer a way out. After half a minute, say `later`.
  function start(kind, text, later) {
    work?.abort();
    if (kind !== 'last') notice = '';
    finish();
    started++;
    const controller = new AbortController(), stage = element('span');
    // The stages change too fast to be read out.
    stage.ariaHidden = 'true';
    const timers = [setTimeout(() => {
      $('audit').ariaDisabled = chosen() === kind ? 'true' : null;
      $('cancel').hidden = false;
      if (document.activeElement === $('sample')) $('cancel').focus({preventScroll: true});
      $('sample').hidden = true;
      $('progress').replaceChildren(`${text} `, stage);
      old = true;
      note();
    }, 100)];
    if (later) timers.push(setTimeout(() => { $('progress').textContent = later; }, 30000));
    work = {kind, timers, abort: () => controller.abort()};
    return {signal: controller.signal, progress: doing => { stage.textContent = `Now ${doing}.`; }};
  }

  // Do the rest of a check. If it fails, say so beside the field. If it was cancelled or replaced, say nothing.
  async function attempt(signal, doing, run, field) {
    try {
      await run();
    } catch (error) {
      if (signal.aborted) return;
      history.scrollRestoration = 'auto';
      finish();
      if (!shown) $('results').hidden = true;
      showError(explain(error, doing), error.ours === false ? field : null);
    }
  }

  // Check a page here. `source` has its HTML and its name.
  function check(kind, source, field, view) {
    const options = start(kind, `Checking ${source.name}.`);
    layOut();
    attempt(options.signal, 'listing the findings', async () => {
      const {title, ...result} = await preview.load(source.html, options, report => ({...group(report), title: report.title}));
      present({id: Date.now(), ...source, title}, result, view);
    }, field);
  }

  const isHTML = text => /<[a-z!]/i.test(text);

  function checkHTML() {
    clearErrors();
    const field = $('source-html'), html = field.value;
    if (isHTML(html)) check('html', {html, name: 'the page you pasted', typed: true}, field);
    else showError(html.trim() ? 'No HTML found. To check an address, choose Web address above.'
      : 'Paste a page first, or try the one with faults.', field);
  }

  // Show the address exactly as it would be sent, before anyone sends it. A very long one would push the button off a
  // phone's screen, so say how long it is and offer the rest.
  function showAddress() {
    let address = '';
    try {
      address = AuditAddress.parse($('source-address').value);
    } catch {}
    const all = $('address-all'), {length} = address, open = all.ariaExpanded === 'true';
    all.hidden = length <= 300;
    all.textContent = open ? 'Show less' : `Show all ${length} letters`;
    $('address-sent').textContent = length > 300 && !open ? `${address.slice(0, 200)}…` : address || 'The address';
    $('address-query').hidden = !address.includes('?');
    $('address-part').hidden = !address || !/#./.test($('source-address').value);
  }

  function checkAddress() {
    clearErrors();
    let address;
    try {
      address = AuditAddress.parse($('source-address').value);
    } catch (error) {
      showError(error.message, $('source-address'));
      return;
    }
    const {host} = new URL(address);
    const {signal} = start('address', `Opening ${host} in Chrome. This can take half a minute.`,
      `Still opening ${host}, slower than usual. The wait ends after 70 seconds.`);
    work.address = bare(address);
    attempt(signal, 'reading the report', async () => {
      const report = AuditAddress.read(await AuditAddress.ask(address, signal), address);
      signal.throwIfAborted();
      await showReport({id: Date.now(), name: report.final, report, address: bare(address)}, signal);
    });
  }

  async function showReport(source, signal, view) {
    const pictured = await preview.paste(source.report.picture, signal);
    // The picture has changed, so the old findings can't stay.
    shown = null;
    present(source, {...lighthouse(source.report, pictured), pictured}, view);
  }

  const fileCommand = $('agent-command').textContent;
  function setAgentCommand({address}) {
    // Use only the address the reader submitted, never a redirect supplied by the service.
    // Omit queries and anything a shell could interpret rather than copying a different or unsafe command.
    const useAddress = address && /^https:\/\/[a-zA-Z0-9.:/_-]+$/.test(address);
    $('agent-command').textContent = useAddress ? `uv run designverify check ${address}` : fileCommand;
    $('command-status').textContent = '';
    $('command-note').textContent = useAddress
      ? `This checks the address without running page scripts. To start the full audit, run ${fileCommand}. `
      : address ? 'This address contains a query or special characters, so the command uses a file instead. ' : '';
  }

  function buildSummary() {
    const lines = [`# ${$('findings-title').textContent}`];
    if ($('detour').textContent) lines.push('', $('detour').textContent);
    if ($('measured').textContent) lines.push('', $('measured').textContent);
    if ($('unmeasured').textContent) lines.push('', $('unmeasured').textContent);
    for (const node of $('findings').querySelectorAll('h3, h4, li')) {
      if (node.tagName === 'H3') lines.push('', `## ${node.textContent}`);
      else if (node.tagName === 'H4') {
        const link = node.querySelector('a'), meta = node.querySelector('.rule-meta')?.textContent;
        lines.push(`- **${link ? link.textContent : node.textContent}**${meta ? ` (${meta})` : ''}`);
      } else {
        const text = node.innerText.replace('. Show on the page', '').replace(/\s+/g, ' ').trim();
        if (text) lines.push(`  - ${text}`);
      }
    }
    return lines.join('\n');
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
    // Pressing again must not start over, or use up another of the day's checks.
    if (work?.kind === chosen()) return;
    if (chosen() === 'address') checkAddress();
    else checkHTML();
  });
  for (const choice of $('source').elements.source) choice.addEventListener('change', () => {
    clearErrors();
    // Waiting for one kind of check doesn't stop anyone starting the other.
    $('audit').ariaDisabled = !$('cancel').hidden && work?.kind === choice.value ? 'true' : null;
  });
  $('source-address').addEventListener('input', () => {
    clearErrors();
    $('address-all').ariaExpanded = 'false';
    showAddress();
  });
  $('address-all').addEventListener('click', ({currentTarget: all}) => {
    all.ariaExpanded = all.ariaExpanded === 'true' ? 'false' : 'true';
    showAddress();
  });

  // The code in the box is kept nowhere else, so let the browser ask before it goes. The findings lead to rules and
  // back, and the browser usually holds this page in memory meanwhile, but not for long. So ask there only about code
  // that was typed or changed here, which nobody could paste again. Some browsers hold a page only if it doesn't listen
  // for this event, so otherwise stop listening until the visitor has left.
  const ask = event => event.preventDefault();
  let filled = false, edited = false;
  function guard() {
    if ($('source-html').value) addEventListener('beforeunload', ask);
    else removeEventListener('beforeunload', ask);
  }
  $('source-html').addEventListener('input', ({target: box, inputType}) => {
    const whole = !filled && /^insertFrom(?:Paste|Drop)$/.test(inputType);
    filled = box.value !== '';
    edited = filled && !whole;
    clearErrors();
    note();
    guard();
  });
  $('findings').addEventListener('click', event => {
    if (edited || !event.target.closest('a') || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
    removeEventListener('beforeunload', ask);
    setTimeout(guard, 1000);
  });
  // Neither the sample nor a file touches what is in the box.
  const checkSample = (kind, view) => check(kind, {html: SAMPLE, name: 'the page with faults', sample: true}, null, view);
  $('sample').addEventListener('click', () => {
    clearErrors();
    checkSample('sample');
  });
  $('cancel').addEventListener('click', () => {
    const {abort} = work;
    abort();
    $('cancel').focus({preventScroll: true});
    finish();
    old = false;
    note();
    $('progress').textContent = 'Cancelled.';
  });
  // Let the same file be chosen again after an edit. Until then, its name stays beside the button.
  $('source-file').addEventListener('click', ({target: input}) => { input.value = ''; });
  // The file chosen last counts. A wrong one changes nothing.
  $('source-file').addEventListener('change', async ({target: input}) => {
    const [file] = input.files, MiB = 1024 * 1024;
    if (!file) return;
    clearErrors();
    if (!/\.html?$/i.test(file.name)) {
      showError(`${file.name} isn’t a web page. Choose a file that ends in .html or .htm.`, input);
      return;
    }
    if (file.size > largest) {
      showError(`${file.name} is too large: ${(file.size / MiB).toFixed(1)} MiB. The limit is ${largest / MiB} MiB. Run the full audit below instead.`, input);
      return;
    }
    const mine = ++started;
    let html, problem;
    try {
      html = new TextDecoder('utf-8', {fatal: true}).decode(await file.arrayBuffer());
      if (!isHTML(html)) problem = html.trim() ? 'has no HTML in it. Choose another file.' : 'is empty. Choose another file.';
    } catch {
      problem = 'isn’t UTF-8 text. Save it as UTF-8 and try again.';
    }
    if (mine !== started) return;
    if (problem) showError(`${file.name} ${problem}`, input);
    else check('file', {html, name: file.name}, input);
  });
  for (const button of document.querySelectorAll('[data-copy]')) {
    button.hidden = false;
    button.addEventListener('click', copyText);
  }
  function abductiveHypotheses(result) {
    const active = new Set(result.below.map(row => row.rule));
    const mechs = window.AuditMeta?.mechanisms || [];
    const hits = [];
    for (const m of mechs) {
      const primaryHits = m.primary.filter(r => active.has(r));
      const secondaryHits = m.secondary.filter(r => active.has(r));
      const score = 2 * primaryHits.length + secondaryHits.length;
      if (score > 0) hits.push({id: m.id, name: m.name, summary: m.summary, remedy: m.remedy, covered: [...primaryHits, ...secondaryHits], primaryCount: primaryHits.length, score});
    }
    hits.sort((a, b) => (b.score - a.score) || (b.primaryCount - a.primaryCount) || a.id.localeCompare(b.id));
    return hits.slice(0, 4);
  }

  function renderAbductive(result) {
    const box = $('abductive-summary'), list = $('abductive-list');
    if (!box || !list) return;
    box.open = false;
    const hyps = abductiveHypotheses(result);
    if (!hyps.length) {
      box.hidden = true;
      list.replaceChildren();
      return;
    }
    const ul = element('ul');
    for (const h of hyps) {
      const li = element('li');
      li.append(element('strong', h.name), ` (${h.covered.join(', ')})`);
      if (h.remedy) li.append(': ', h.remedy);
      ul.append(li);
    }
    list.replaceChildren(ul, element('p', 'Advisory hypotheses only — not proved causes or verdicts.', 'site-note'));
    box.hidden = false;
  }

  // Not measured includes both UNKNOWNs and REVIEW notices, such as an
  // inactive control. Never infer the original status from the section.
  function* reportRows({below, review, missed, facts}) {
    yield* below;
    yield* review;
    yield* missed;
    for (const fact of facts) if (fact.status) yield fact;
  }

  function evidence({status, disposition, disposition_reason, code}) {
    return {status, disposition, disposition_reason, reason: code};
  }

  function _rowToFinding(row) {
    return {
      ...evidence(row),
      rule: row.rule,
      title: titles[row.rule] || row.rule,
      value: row.value || null,
      limit: row.limit || null,
      count: row.count || 0,
      detail: row.detail || row.reason,
      next: row.next,
      places: (row.places || []).map(p => p.where || p)
    };
  }

  // The report's scope travels with its findings, never the service response or its opaque messages.
  function lighthouseScope({address, report}, {counts, unmeasured}) {
    if (!report) return;
    const {final, changed, otherRequest, tool, made, browser, screen, warning, httpUnknown, cut, untested, notApplicable} = report;
    return {requested: address, final, changed, otherRequest, tool, made, browser, screen, partial: counts.partial,
            warning, httpUnknown, cut, untested, notApplicable, limits: unmeasured};
  }

  function buildJsonReport() {
    if (!lastResult) return {};
    const {source, result} = lastResult;
    return {
      tool: 'DesignVerify',
      version: '0.1.0',
      schema_version: 'audit-page/1',
      target: source.name,
      lighthouse: lighthouseScope(source, result),
      headline: $('findings-title').textContent,
      counts: result.counts,
      findings: Array.from(reportRows(result), _rowToFinding),
      unmeasured: result.missed || [],
      hypotheses: abductiveHypotheses(result)
    };
  }

  function buildSarifReport() {
    if (!lastResult) return {};
    const {source, result} = lastResult;
    const ruleMap = new Map();
    const results = Array.from(reportRows(result), row => {
      const rid = row.rule;
      if (!ruleMap.has(rid)) {
        ruleMap.set(rid, {id: rid, shortDescription: {text: titles[rid] || rid}});
      }
      const where = row.places?.[0]?.where || 'document';
      const reading = row.limit ? `${row.value} (limit ${row.limit})` : row.value;
      const msg = [reading, row.detail || row.reason, dispositionText(row)].filter(Boolean).join(' · ');
      return {
        ruleId: rid,
        level: row.status === 'FAIL' ? 'error' : row.disposition === 'unresolved' && row.value ? 'warning' : 'note',
        properties: evidence(row),
        message: {text: msg},
        locations: [{physicalLocation: {artifactLocation: {uri: source.name || 'page.html'}, region: {snippet: {text: String(where)}}}}]
      };
    });
    return {
      $schema: 'https://json.schemastore.org/sarif-2.1.0.json',
      version: '2.1.0',
      runs: [{
        tool: {driver: {name: 'DesignVerify', version: '0.1.0', rules: [...ruleMap.values()]}},
        properties: source.report ? {lighthouse: lighthouseScope(source, result)} : undefined,
        results
      }]
    };
  }

  function downloadBlob(filename, mime, text) {
    const blob = new Blob([text], {type: mime});
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = filename;
    document.body.append(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  $('copy-summary').hidden = false;
  $('download-json').hidden = false;
  $('download-sarif').hidden = false;
  $('copy-summary').addEventListener('click', async () => {
    const status = $('copy-summary-status');
    status.textContent = '';
    try {
      await navigator.clipboard.writeText(buildSummary());
      status.textContent = 'Copied';
    } catch {
      status.textContent = 'Could not copy. Select the findings and copy manually.';
    }
  });
  $('download-json').addEventListener('click', () => {
    if (!lastResult) return;
    downloadBlob('designverify-audit.json', 'application/json', JSON.stringify(buildJsonReport(), null, 2));
    $('copy-summary-status').textContent = 'Downloaded JSON';
  });
  $('download-sarif').addEventListener('click', () => {
    if (!lastResult) return;
    downloadBlob('designverify-audit.sarif', 'application/sarif+json', JSON.stringify(buildSarifReport(), null, 2));
    $('copy-summary-status').textContent = 'Downloaded SARIF';
  });

  // Without its layout, this page can neither show a page nor measure it.
  if (getComputedStyle($('source').parentElement).display !== 'grid') {
    $('source').hidden = true;
    $('unready').textContent = 'Part of this page didn’t load. Reload it, or run the full audit below.';
    return;
  }

  // What may be kept of an address: nothing private, and nothing that wouldn't be sent.
  function keepable(text) {
    try {
      return bare(AuditAddress.parse(text));
    } catch {
      return '';
    }
  }
  // What the last visit to this page in this tab left: the address without its private part, and how the findings were
  // left. Never a page that was pasted or opened, nor anything from it, because browsers write this to disk.
  const arrival = performance.getEntriesByType('navigation')[0]?.type, again = arrival === 'reload' || arrival === 'back_forward';
  const left = window.practiceState?.load() || {}, linked = new URLSearchParams(location.search).get('address') || '';
  // A link can fill in the address, but only the button sends it. None of this changes what was typed as the page loaded.
  const follow = linked && (!again || !left.address || left.address === keepable(linked));
  $('source-address').defaultValue = follow ? linked : (left.address || '').replace('?…', '');
  if (again && left.source) $('source').elements.source.value = left.source;
  notice = [
    left.pending && `Your check of ${left.pending} was interrupted.`,
    left.lost && 'The page you checked or typed wasn’t saved. Paste it or choose it again.',
    !follow && left.address?.endsWith('?…') && 'The part after the ? wasn’t saved. Add it again if the page needs it.'
  ].filter(Boolean).join(' ');
  $('progress').textContent = notice;
  // The browser can't scroll to findings that aren't back yet, so `present` does it this once. If they won't come back,
  // the notice says why, so show that instead.
  if (history.state || notice) history.scrollRestoration = 'manual';
  addEventListener('pagehide', ({persisted}) => {
    const within = selector => Array.from($('results').querySelectorAll(selector));
    window.practiceState?.save({
      address: keepable($('source-address').value), source: chosen(), pending: work?.address || '',
      lost: Boolean($('source-html').value || shown?.html && !shown.sample),
      view: shown && {id: shown.id, y: scrollY, moved: preview.moved, focus: within('a, button').indexOf(document.activeElement),
                      row: within('#findings button').findIndex(button => button.ariaPressed === 'true')}
    });
    if (!persisted) work?.abort();
  });
  // A link within the page starts a new entry in the history. It needs the findings too.
  addEventListener('hashchange', keep);
  addEventListener('pageshow', ({persisted}) => {
    showAddress();
    guard();
    const {state} = history;
    if (persisted) return;
    if (!state) {
      if (notice) requestAnimationFrame(() => {
        $('progress').scrollIntoView({block: 'nearest'});
        history.scrollRestoration = 'auto';
      });
      return;
    }
    const view = left.view?.id === state.id ? {...left.view, from: scrollY} : null;
    if (state.sample) checkSample('last', view);
    if (!state.report) return;
    const {signal} = start('last', 'Opening the last report.');
    attempt(signal, 'showing the report', () => showReport(state, signal, view));
  });

  $('unready').remove();
  $('source').inert = false;
})();
