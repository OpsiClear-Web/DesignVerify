// Audit a public page by its address. A static page can't open other sites, so Microlink
// opens the address in Chrome and returns a Lighthouse report. Only `ask` contacts it.
// `read` takes any Lighthouse result, such as one from Google's PageSpeed service.
window.AuditAddress = (() => {
  'use strict';

  const SERVICE = 'https://api.microlink.io/';
  // Microlink gives up after 30 s. Real reports are well under 10 MB.
  const WAIT = 60000, LARGEST = 16 * 1024 * 1024;
  class AddressError extends Error {}

  const paste = 'Open the page yourself and paste its HTML.';
  const slow = host => `${host} didn’t finish loading in time. Try again, or paste the page’s HTML.`;
  const silent = host => `${host} didn’t answer. Check the address. If it opens for you, paste the page’s HTML.`;
  const outside = host => `Microlink can only open public sites, so not ${host}. Paste the page’s HTML, or save the page and use the command below.`;
  const invalid = 'This isn’t a web address. Use one like https://example.com/page.';
  const blocked = host => `${host} turns automated visits away. ${paste}`;
  const unusable = 'The answer wasn’t a usable report, so nothing was audited. Try again, or paste the page’s HTML.';

  // The address exactly as it would be sent, or the reason it stays here.
  function parse(text) {
    text = text.trim();
    if (!text) throw new AddressError('Enter a web address first, or try the page with faults.');
    if (text.startsWith('<')) throw new AddressError('This is HTML, not an address. Choose Page HTML to audit it.');
    if (/^http:/i.test(text))
      throw new AddressError('This address starts with http, which anyone on the way can read or change. Use its https address, or paste the page’s HTML.');
    let url;
    try {
      // The colon in example.com:8443 starts a port, not a scheme.
      url = new URL(/^[a-z][a-z\d+.-]*:(?!\d)/i.test(text) ? text : `https://${text}`);
    } catch {}
    if (url?.protocol !== 'https:' || /[%\s]/.test(url.host)) throw new AddressError(invalid);
    if (url.username || url.password)
      throw new AddressError('This address contains a user name or password. Take it out, so that Microlink doesn’t get it.');
    if (!AuditCopy.publicHTTPS(`https://${url.host}/`)) throw new AddressError(outside(url.host));
    // A site never sees what follows the #, so Microlink needn't either.
    url.hash = '';
    const address = url.href.replace(/[{}|^`]/g, encodeURIComponent);
    if (address.length > 2048) throw new AddressError(`This address is too long to send. ${paste}`);
    if (!AuditCopy.publicHTTPS(address)) throw new AddressError(`This address contains characters that can’t be sent. ${paste}`);
    return address;
  }

  // When the limit resets, if the service says so: today or tomorrow, in the visitor's own time.
  function reset(seconds) {
    const at = new Date(seconds * 1000), now = new Date();
    if (!(at > now) || at - now > 864e5) return 'within a day';
    const time = at.toLocaleTimeString('en-GB', {hour: '2-digit', minute: '2-digit'});
    return `at ${time}${at.getDate() === now.getDate() ? '' : ' tomorrow'}`;
  }

  function refusal(response, code, host) {
    if (code === 'ECONCURRENCY') return 'Microlink is still busy with another audit from your network. Wait a few seconds, then try again.';
    if (response.status === 429)
      return `Your network has used its 5 audits for today. The limit resets ${reset(response.headers.get('x-rate-limit-reset'))}. ` +
        'Until then, paste the page’s HTML or use the command below.';
    if (code === 'EBRWSRTIMEOUT' || code === 'ETIMEOUT') return slow(host);
    if (code === 'EUNREACHABLE') return silent(host);
    if (code === 'EPROXYNEEDED') return blocked(host);
    if (code === 'EMAXREDIRECTS') return `${host} kept sending Chrome to another address. ${paste}`;
    if (code === 'EFORBIDDENURL' || code === 'EINVALURL') return outside(host);
    if (response.ok) return unusable;
    return code ? `Microlink couldn’t audit ${host}. Check the address, then try again or paste the page’s HTML.`
      : 'Microlink isn’t working at the moment. Try again later, or paste the page’s HTML.';
  }

  async function body(response) {
    const reader = response.body.getReader(), decoder = new TextDecoder();
    let text = '', size = 0;
    for (let part; !(part = await reader.read()).done;) {
      if ((size += part.value.length) > LARGEST) {
        reader.cancel();
        throw new AddressError('The report on this page is too large to read here. Paste one section of its HTML, or use the command below.');
      }
      text += decoder.decode(part.value, {stream: true});
    }
    return text;
  }

  // Send one address, and nothing else. The signal cancels the wait.
  async function ask(address, signal) {
    const {host} = new URL(address), limit = new AbortController(), either = AbortSignal.any([signal, limit.signal]);
    const late = setTimeout(() => limit.abort(new AddressError(slow(host))), WAIT);
    try {
      const query = new URLSearchParams({url: address, meta: false, force: true,
                                         'insights.lighthouse': true, 'insights.technologies': false});
      const response = await fetch(`${SERVICE}?${query}`, {
        signal: either, cache: 'no-store', credentials: 'omit', redirect: 'error', referrerPolicy: 'no-referrer'
      });
      const text = await body(response);
      let answer;
      try {
        answer = JSON.parse(text);
      } catch {}
      const report = answer?.data?.insights?.lighthouse;
      if (response.ok && report) return report;
      throw new AddressError(refusal(response, answer?.code, host));
    } catch (error) {
      if (either.aborted) throw either.reason;
      if (error instanceof AddressError) throw error;
      throw new AddressError(navigator.onLine
        ? 'Couldn’t reach Microlink. It may be down, or blocked on your network. Paste the page’s HTML instead.'
        : 'You’re offline. Connect and try again, or paste the page’s HTML, which works offline.');
    } finally {
      clearTimeout(late);
    }
  }

  // The rule a failed Lighthouse audit bears on, then what to say about it in a word and a sentence.
  // An entry with a rule alone is worded as this page words its own finding. Audits that match no rule aren't here.
  const names = 'state-accessible-names', forms = 'state-forms', alternatives = 'shape-text-alternatives',
        structure = 'state-semantic-structure', links = 'state-link-purpose', conventions = 'state-platform-conventions';
  const unnamed = [names, 'No name', 'Screen readers can’t say what it’s for'];
  const unlabelled = [forms, 'No label', 'Screen readers can’t say what it asks for'];
  const undescribed = [alternatives, 'No text', 'No text alternative. Decoration needs an empty one.'];
  const unread = [alternatives, 'No name', 'Screen readers can’t say what it measures'];
  const misused = [names, 'Misused', 'One of its ARIA attributes doesn’t apply to this kind of element'];
  const unbound = [structure, 'Loose', 'The list item isn’t in a list'];
  const failures = {
    'color-contrast': ['color-contrast', 'Too faint', 'Lighthouse gave no figures that add up'],
    'target-size': ['state-target-size', 'Too small', 'Lighthouse gave no figures that add up'],
    'meta-viewport': ['type-user-scaling', 'Blocked', 'Zooming is switched off or limited'],
    'link-in-text-block': ['color-not-alone', 'Colour only', 'Nothing else tells the link from the text around it'],
    'html-has-lang': ['type-language'],
    'html-lang-valid': ['type-language', 'Invalid', 'The page’s language code isn’t a real one'],
    'valid-lang': ['type-language', 'Invalid', 'Its language code isn’t a real one'],
    'document-title': ['state-orientation'],
    'button-name': unnamed,
    'input-button-name': unnamed,
    'input-image-alt': unnamed,
    'link-name': unnamed,
    'aria-command-name': unnamed,
    'aria-treeitem-name': unnamed,
    'aria-tooltip-name': unnamed,
    'aria-required-attr': [names, 'No state', 'Its role needs a state or value that isn’t set'],
    'aria-roles': [names, 'Unknown', 'Its role doesn’t exist'],
    'aria-valid-attr': [names, 'Unknown', 'One of its ARIA attributes is misspelt or doesn’t exist'],
    'aria-valid-attr-value': [names, 'Invalid', 'One of its ARIA attributes has a value that screen readers can’t use'],
    'aria-allowed-attr': misused,
    'aria-conditional-attr': misused,
    'aria-prohibited-attr': misused,
    'aria-hidden-focus': [names, 'Hidden', 'Something in it takes keyboard focus, but screen readers can’t name it'],
    'aria-text': [names, 'Hidden', 'It contains a control that screen readers skip'],
    'label': unlabelled,
    'select-name': unlabelled,
    'aria-input-field-name': unlabelled,
    'aria-toggle-field-name': unlabelled,
    'image-alt': undescribed,
    'svg-img-alt': undescribed,
    'object-alt': undescribed,
    'aria-meter-name': unread,
    'aria-progressbar-name': unread,
    'aria-hidden-body': [structure, 'Hidden', 'The page tells screen readers to ignore all of it'],
    'list': [structure, 'Mixed', 'The list contains more than list items'],
    'definition-list': [structure, 'Mixed', 'Its terms and definitions are out of order, or mixed with something else'],
    'listitem': unbound,
    'dlitem': unbound,
    'aria-required-children': [structure, 'Incomplete', 'Its role needs items that aren’t there'],
    'aria-required-parent': [structure, 'Loose', 'Its role needs a group around it'],
    'td-headers-attr': [structure, 'Broken', 'A cell names a header that isn’t in the table'],
    'frame-title': [structure, 'No title', 'Screen readers can’t say what the embedded page is'],
    'skip-link': ['state-bypass-blocks', 'Broken', 'The skip link leads nowhere'],
    'accesskeys': [conventions, 'Shared', 'Another control has the same access key'],
    'meta-refresh': ['time-limits', 'Timed', 'The page reloads or moves on by itself']
  };
  // The same, where a person has to say whether it is a fault.
  const reviews = {
    'html-xml-lang-mismatch': ['type-language', 'Differs', 'The page names two languages, in lang and xml:lang'],
    'aria-allowed-role': [names, 'Unusual', 'Its role isn’t meant for this kind of element'],
    'aria-deprecated-role': [names, 'Outdated', 'Its role has been withdrawn'],
    'duplicate-id-aria': [names, 'Shared ID', 'Its label or description may belong to another element'],
    'form-field-multiple-labels': [forms, 'Two labels', 'Screen readers may read only one of them'],
    'autocomplete-valid': [forms, 'Invalid', 'The autofill hint isn’t a real one, or doesn’t suit the field'],
    'image-redundant-alt': [alternatives, 'Repeated', 'The text alternative repeats the words beside it'],
    'video-caption': [alternatives, 'No captions', 'The video has no captions track'],
    'presentation-role-conflict': [alternatives, 'Exposed', 'It’s marked as decoration, but screen readers still find it'],
    'landmark-one-main': [structure, 'Not marked', 'Nothing marks the main content'],
    'heading-order': [structure, 'Skipped', 'The heading skips a level'],
    'empty-heading': [structure, 'Empty', 'The heading has no words'],
    'aria-dialog-name': [structure, 'No name', 'Screen readers can’t say what the dialog is for'],
    'td-has-header': [structure, 'No header', 'Cells in a large table have no header'],
    'th-has-data-cells': [structure, 'No cells', 'A header in the table describes no cells'],
    'table-fake-caption': [structure, 'Not marked', 'The table uses a cell as its caption'],
    'bypass': ['state-bypass-blocks', 'Not found', 'No heading, skip link or landmark to jump to'],
    'tabindex': ['state-focus-order', 'Moved up', 'It takes keyboard focus before the rest of the page'],
    'label-content-name-mismatch': ['state-label-in-name'],
    'identical-links-same-purpose': [links, 'Same words', 'Links with the same words go to different places'],
    'link-text': [links, 'Vague', 'The words don’t say where the link goes'],
    'crawlable-anchors': [conventions, 'No address', 'The link can’t be copied or opened in a new tab'],
    'paste-preventing-inputs': [conventions, 'No paste', 'The field may refuse pasted text'],
    'geolocation-on-start': ['state-permissions', 'On opening', 'The page asks for a location as soon as it opens'],
    'notification-on-start': ['state-permissions', 'On opening', 'The page asks to send notifications as soon as it opens'],
    'layout-shifts': ['state-no-focus-stealing', 'Moved', 'It moved while the page loaded']
  };

  // Everything below treats the report as written by the page it describes, or by whoever sent it:
  // known fields only, each with its type checked, and text without control or direction characters.
  const MOST = 1000, PICTURE = 12e6;
  const record = value => value !== null && typeof value === 'object' && !Array.isArray(value);
  const string = value => typeof value === 'string' ? value : '';
  const list = value => Array.isArray(value) ? value.filter(record) : [];
  const between = (n, least, most) => typeof n === 'number' && n >= least && n <= most;
  const clean = value => string(value).slice(0, 1000).replace(/[\s\p{Cc}\u061c\u200e\u200f\u202a-\u202e\u2066-\u2069]+/gu, ' ').trim();
  function short(words) {
    const letters = Array.from(words);
    return letters.length > 40 ? `${letters.slice(0, 39).join('').trimEnd()}…` : words;
  }
  function web(address) {
    try {
      const url = new URL(string(address));
      return /^https?:$/.test(url.protocol) ? url : null;
    } catch {
      return null;
    }
  }

  // What to say if Chrome ended up somewhere other than the page that was asked for.
  function detour(asked, final) {
    const from = new URL(asked), to = new URL(final), site = ({host}) => host.replace(/^www\./, '');
    const door = ({host, pathname}) =>
      /(?:^|[./_-])(?:(?:log|sign)[-_]?[io]n|sso|o?auth2?|authorize|saml2?)(?=$|[./_-])/i.test(host + pathname);
    if (door(to) && !door(from)) return `This looks like the sign-in page at ${to.host}, not the page you asked for. ${paste}`;
    return site(from) === site(to) ? '' : `${from.host} sent Chrome to ${to.host}. These findings are about that page.`;
  }

  // Why Lighthouse has no result for the page that was asked for.
  function failure({code, message}, status, host) {
    status ??= /Status code: (\d{3})/.exec(string(message))?.[1];
    if (status === '401' || status === '403') return `${host} wants a sign-in, or turns automated visits away. ${paste}`;
    if (status === '429') return blocked(host);
    if (status) return `${host} answered with an error (${status}). Check the address.`;
    if (code === 'PAGE_HUNG' || code === 'PROTOCOL_TIMEOUT') return slow(host);
    // Chrome gives up on a page when it turns out to be a download.
    if (code === 'NOT_HTML' || string(message).includes('net::ERR_ABORTED'))
      return 'This address leads to a file, not a web page. Use the address of a page.';
    if (code === 'DNS_FAILURE' || code === 'FAILED_DOCUMENT_REQUEST' || code === 'NO_DOCUMENT_REQUEST') return silent(host);
    if (code === 'INSECURE_DOCUMENT_REQUEST') return `Chrome doesn’t accept the security certificate of ${host}. ${paste}`;
    return `Lighthouse couldn’t audit ${host}. Try again, or paste the page’s HTML.`;
  }

  // The element's own words, or else its file, ID or class. Lighthouse repeats the selector if it has no words.
  function label(node) {
    const words = clean(node.nodeLabel), selector = clean(node.selector);
    if (words && words !== selector) return `“${short(words)}”`;
    const [, file] = /\ssrc="(?!data:)(?:[^"?#]*\/)?([^"/?#]+)/.exec(clean(node.snippet)) || [];
    const own = file || selector.split(' > ').at(-1);
    return file || /[.#]/.test(own) ? `“${short(own)}”` : '';
  }

  // Lighthouse gives colours and sizes only in a sentence. Use them if the page's own engine agrees.
  function figures(id, sentence) {
    const {limits} = AuditFrame;
    if (id === 'target-size') {
      const [w, h] = (/([\d.]+)px by ([\d.]+)px, should/.exec(sentence) || []).slice(1).map(Number), limit = limits.target_px;
      return Math.min(w, h) < limit ? {w, h, limit, detail: 'Too close to another control to make up for it'} : null;
    }
    const text = id === 'color-contrast' && /contrast of ([\d.]+) \(foreground color: (#[\da-f]{6}), background color: (#[\da-f]{6}), font size: [\d.]+pt \(([\d.]+)px\), font weight: (\w+)\)/i.exec(sentence);
    if (!text) return null;
    const [, given, foreground, background, px, weight] = text;
    const limit = contrastFloor({text_px: Number(px), weight: weight === 'bold' ? limits.bold_weight : 400}, limits);
    const ratio = contrastOf(foreground, [background]);
    // Lighthouse cuts its ratio to two decimals. A bigger difference means that we misread the sentence.
    return ratio < limit && Math.abs(ratio - given) < .02 ? {ratio, limit, foreground, background: [background]} : null;
  }

  // The part of an element that is on the picture.
  function box(at, picture) {
    if (!picture || !record(at) || ![at.left, at.top, at.width, at.height].every(n => between(n, -1e6, 1e6))) return null;
    const x = Math.max(0, at.left), y = Math.max(0, at.top);
    const width = Math.min(picture.width, at.left + at.width) - x, height = Math.min(picture.height, at.top + at.height) - y;
    return width > 0 && height > 0 ? {x, y, width, height} : null;
  }

  // The report as findings about rules. A passed audit is left out: it doesn't verify the rule.
  function read(lhr, asked) {
    const error = record(lhr?.runtimeError) && lhr.runtimeError.code !== 'NO_ERROR' ? lhr.runtimeError : null;
    // Findings about an error page would say nothing about the page itself.
    const status = /^[45]\d\d$/.exec(string(lhr?.audits?.['http-status-code']?.displayValue))?.[0];
    if (error || status) throw new AddressError(failure(error || {}, status, new URL(asked).host));
    const final = web(lhr?.finalDisplayedUrl ?? lhr?.finalUrl), made = new Date(string(lhr?.fetchTime));
    const version = /^\d{1,3}(?:\.\d{1,3}){1,2}(?!\d)/.exec(string(lhr?.lighthouseVersion))?.[0];
    if (!record(lhr?.audits) || !version || !final || isNaN(made)) throw new AddressError(unusable);

    const {screenshot, nodes} = record(lhr.fullPageScreenshot) ? lhr.fullPageScreenshot : {};
    const data = string(screenshot?.data);
    const picture = data.length <= PICTURE && /^data:image\/(?:jpeg|png|webp);base64,[A-Za-z0-9+/]+=*$/.test(data) &&
      between(screenshot.width, 1, 20000) && between(screenshot.height, 1, 20000)
      ? {data, width: screenshot.width, height: screenshot.height} : null;

    const findings = [], tested = new Set(), untested = new Set();
    let cut = false, loose = 0;
    // Where an item is, unless it stands for the whole page.
    function place({node, text}) {
      if (!record(node)) return text === undefined ? [] : [{where: `item ${loose++}`, label: label({nodeLabel: text}), box: null}];
      if (/^<(?:html|head|title|meta|body)\b/i.test(string(node.snippet))) return [];
      const id = string(node.lhId);
      return [{where: id || `item ${loose++}`, label: label(node),
               box: box(record(nodes) && Object.hasOwn(nodes, id) ? nodes[id] : null, picture)}];
    }
    function inspect(status, id, [rule, value, detail]) {
      const audit = lhr.audits[id], mode = audit?.scoreDisplayMode;
      if (!record(audit) || !['binary', 'informative', 'metricSavings', 'notApplicable'].includes(mode)) {
        untested.add(rule);
        return;
      }
      tested.add(rule);
      let items = list(audit.details?.items);
      // Where a person has to look, Lighthouse lists the elements without failing them.
      const listed = mode === 'informative' && items.length > 0 && id !== 'layout-shifts';
      if (mode === 'notApplicable' || !(audit.score === 0 || listed)) return;
      if (listed) status = 'REVIEW';
      // Links that share their words are listed under the first of them.
      if (id === 'identical-links-same-purpose')
        items = items.flatMap(item => [item, ...list(item.subItems?.items).map(({relatedNode}) => ({node: relatedNode}))]);
      cut ||= items.length > MOST;
      items = items.slice(0, MOST).map(item => ({at: place(item), measured: figures(id, clean(item.node?.explanation))}));
      const rest = items.filter(({measured}) => !measured);
      for (const {at, measured} of items) if (measured) findings.push({status, rule, at, ...measured});
      if (rest.length || !items.length)
        findings.push({status: /^(?:color-contrast|target-size)$/.test(id) ? 'REVIEW' : status, rule, value, detail, at: rest.flatMap(({at}) => at)});
    }
    for (const [id, entry] of Object.entries(failures)) inspect('FAIL', id, entry);
    for (const [id, entry] of Object.entries(reviews)) inspect('REVIEW', id, entry);
    if (!tested.size) throw new AddressError(unusable);

    const width = lhr.configSettings?.screenEmulation?.width, screen = between(width, 200, 5000) ? Math.round(width) : null;
    if (picture && screen && picture.width > screen + 1)
      findings.push({status: 'REVIEW', rule: 'type-user-scaling', value: `${Math.round(picture.width)} px`, limit: `${screen} px`,
                     detail: 'Wider than the screen, so people have to zoom or scroll sideways', at: []});
    const chrome = /Chrome\/(\d{1,4})/.exec(string(lhr.userAgent))?.[1];
    // Lighthouse says so if it found no text to judge.
    const text = lhr.audits['color-contrast']?.scoreDisplayMode === 'binary';
    return {findings, text, tested: tested.size, untested: [...untested], cut, picture, screen, tool: `Lighthouse ${version}`,
            browser: chrome ? `Chrome ${chrome}` : 'Chrome', made, final: final.href};
  }

  return {AddressError, parse, ask, read, detour, failures, reviews};
})();
