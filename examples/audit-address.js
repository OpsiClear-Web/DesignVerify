// Check a public page by its address. A static page can't open other sites, so an outside
// service opens the address in Chrome and returns a Lighthouse report. On failure, `ask`
// tries a second service automatically. `read` takes any Lighthouse result.
window.AuditAddress = (() => {
  'use strict';

  const MICROLINK = 'https://api.microlink.io/';
  const PAGESPEED = 'https://pagespeedonline.googleapis.com/pagespeedonline/v5/runPagespeed';
  // Give each service up to 35 seconds, capped at 70 seconds across both attempts. Real reports are well under 10 MB.
  const SERVICE_WAIT = 35000, WAIT = 70000, LARGEST = 16 * 1024 * 1024;
  class AddressError extends Error {}
  const record = value => value !== null && typeof value === 'object' && !Array.isArray(value);
  // A failed navigation is an answer about the site, even if Lighthouse never reached its audits.
  const hasResult = report => record(report) && (record(report.runtimeError) && report.runtimeError.code !== 'NO_ERROR' ||
    record(report.audits) && Object.keys(report.audits).length > 0);

  const paste = 'Open the page yourself and paste its HTML.';
  const slow = host => `${host} didn’t finish loading in time. Try again, or paste the page’s HTML.`;
  const late = 'The checking service didn’t answer in time. Try again later, or paste the page’s HTML.';
  const silent = host => `${host} didn’t answer. Check the address. If it opens for you, paste the page’s HTML.`;
  const outside = host => `The checking service can only open public sites, so not ${host}. Paste the page’s HTML, or save the page and run the full audit below.`;
  const invalid = 'This isn’t a web address. Use one like https://example.com/page.';
  const blocked = host => `${host} turns automated visits away. ${paste}`;
  const unusable = 'The answer wasn’t a usable report, so nothing was checked. Try again, or paste the page’s HTML.';
  const unreachable = () => navigator.onLine
    ? 'Couldn’t reach the checking service. It may be down, or blocked on your network. Paste the page’s HTML instead.'
    : 'You’re offline. Connect and try again, or paste the page’s HTML, which works offline.';

  // Syntax only: no DNS lookup. Reject credentials, IP literals (including alternate
  // numeric spellings), private suffixes and addresses the browser would reinterpret.
  function publicHTTPS(value) {
    const url = /^https:\/\/([a-z0-9._-]+)(?::([1-9]\d{0,4}))?(?:[/?#][a-z0-9._~:/?#\[\]@!$&'()*+,;=%-]*)?$/i.exec(value);
    if (!url || url[1].length > 253 || Number(url[2]) > 65535) return false;
    const host = url[1].toLowerCase(), labels = host.split('.');
    if (labels.length < 2 || !/^(?:[a-z]{2,}|xn--[a-z0-9-]+)$/.test(labels.at(-1)) ||
        /\.(?:localhost|local|localdomain|internal|lan|home|corp|intranet|arpa|onion|invalid|test|example)$/.test(host) ||
        !labels.every(label => /^[a-z0-9_](?:[a-z0-9_-]{0,61}[a-z0-9_])?$/.test(label))) return false;
    try {
      return new URL(value).hostname === host && !/[\x00-\x1f\x7f-\x9f\\]/.test(decodeURIComponent(value));
    } catch {
      return false;
    }
  }

  // The address exactly as it would be sent, or the reason it stays here.
  function parse(text) {
    text = text.trim();
    if (!text) throw new AddressError('Enter a web address first, or try the page with faults.');
    if (text.startsWith('<')) throw new AddressError('This is HTML, not an address. Choose Page HTML to check it.');
    if (/^[^\s/:@]+@[^\s/:@]+$/.test(text)) throw new AddressError('This looks like an email address. Use the address of a page, like https://example.com/page.');
    if (/^http:\/\/(?:localhost|127\.0\.0\.1)(?:[:/?#]|$)/i.test(text))
      throw new AddressError('This is a local address, which an outside service can’t open. Run designverify check --live on your computer, or paste the page’s HTML.');
    if (/^http:/i.test(text))
      throw new AddressError('This address starts with http, which anyone on the way can read or change. Use its https address, or paste the page’s HTML.');
    let url;
    try {
      // The colon in example.com:8443 starts a port, not a scheme.
      url = new URL(/^[a-z][a-z\d+.-]*:(?!\d)/i.test(text) ? text : `https://${text}`);
    } catch {}
    if (url?.protocol !== 'https:' || /[%\s]/.test(url.host)) throw new AddressError(invalid);
    if (url.username || url.password)
      throw new AddressError('This address contains a user name or password. Take it out so it isn’t sent.');
    // A site never sees what follows the #, so neither does the checking service. A closing dot changes nothing.
    url.hash = '';
    url.hostname = url.hostname.replace(/\.$/, '');
    if (!publicHTTPS(`https://${url.host}/`)) throw new AddressError(outside(url.host));
    const address = url.href.replace(/[{}|^`]/g, encodeURIComponent);
    if (address.length > 2048) throw new AddressError(`This address is too long to send. ${paste}`);
    if (!publicHTTPS(address)) throw new AddressError(`This address contains characters that can’t be sent. ${paste}`);
    return address;
  }

  // An address without the part after its ?, which may be private. This is all that is shown or kept after a check.
  function bare(address) {
    const {origin, pathname, search} = new URL(address);
    return origin + pathname + (search && '?…');
  }

  // When the limit resets, if the service says so: today or tomorrow, in the visitor's own time.
  function reset(seconds) {
    const at = new Date(seconds * 1000), now = new Date();
    if (!(at > now) || at - now > 864e5) return 'within a day';
    const time = at.toLocaleTimeString('en-GB', {hour: '2-digit', minute: '2-digit'});
    return `at ${time}${at.getDate() === now.getDate() ? '' : ' tomorrow'}`;
  }

  function refusal(response, code, host) {
    if (code === 'ECONCURRENCY')
      return {error: 'The checking service is busy with another check from your network. Wait a few seconds, then try again.', fallback: true, kind: 'rate'};
    if (response.status === 429)
      return {error: `The checking service has reached its limit for now. The limit resets ${reset(response.headers.get('x-rate-limit-reset'))}. ` +
        'Until then, paste the page’s HTML or run the full audit below.', fallback: true, kind: 'rate'};
    if (code === 'EBRWSRTIMEOUT' || code === 'ETIMEOUT') return {error: slow(host), fallback: true};
    if (code === 'EUNREACHABLE') return {error: silent(host), fallback: false};
    if (code === 'EPROXYNEEDED') return {error: blocked(host), fallback: true};
    if (code === 'EMAXREDIRECTS') return {error: `${host} kept sending Chrome to another address. ${paste}`, fallback: false};
    if (code === 'EFORBIDDENURL') return {error: outside(host), fallback: false};
    if (code === 'EINVALURL') return {error: 'The checking service doesn’t accept this address. Check it, or paste the page’s HTML.', fallback: false};
    if (response.ok) return {error: unusable, fallback: true};
    return {
      error: code ? `The checking service couldn’t check ${host}. Check the address, then try again or paste the page’s HTML.`
        : 'The checking service isn’t working at the moment. Try again later, or paste the page’s HTML.',
      fallback: true
    };
  }

  function pagespeedRefusal(response, answer, host) {
    const message = string(answer?.error?.message);
    if (/FAILED_DOCUMENT_REQUEST|DNS_FAILURE|ERR_NAME_NOT_RESOLVED/i.test(message)) return {error: silent(host), site: true};
    if (/PROTOCOL_TIMEOUT|PAGE_HUNG|timed out/i.test(message)) return {error: slow(host), site: true};
    if (/Status code: 40[13]/.test(message)) return {error: `${host} wants a sign-in, or turns automated visits away. ${paste}`, site: true};
    if (response.status === 429)
      return {error: 'The checking service has reached its limit for now. Try again later, paste the page’s HTML, or run the full audit below.', site: false};
    if (response.ok) return {error: unusable, site: false};
    if (response.status >= 500)
      return {error: 'The checking service isn’t working at the moment. Try again later, or paste the page’s HTML.', site: false};
    return {error: `The checking service couldn’t check ${host}. Check the address, then try again or paste the page’s HTML.`, site: false};
  }

  async function body(response) {
    const reader = response.body.getReader(), decoder = new TextDecoder();
    let text = '', size = 0;
    for (let part; !(part = await reader.read()).done;) {
      if ((size += part.value.length) > LARGEST) {
        reader.cancel();
        throw new AddressError('The report on this page is too large to read here. Paste one section of its HTML, or run the full audit below.');
      }
      text += decoder.decode(part.value, {stream: true});
    }
    return text;
  }

  async function fetchMicrolink(address, either, host) {
    try {
      const query = new URLSearchParams({url: address, meta: false, force: true,
                                         'insights.lighthouse': true, 'insights.technologies': false});
      const response = await fetch(`${MICROLINK}?${query}`, {
        signal: either, cache: 'no-store', credentials: 'omit', redirect: 'error', referrerPolicy: 'no-referrer'
      });
      const text = await body(response);
      let answer;
      try {
        answer = JSON.parse(text);
      } catch {}
      const report = answer?.data?.insights?.lighthouse;
      if (response.ok && hasResult(report)) return {report};
      return refusal(response, answer?.code, host);
    } catch (error) {
      if (either.aborted) throw either.reason;
      if (error instanceof AddressError) throw error;
      return {error: unreachable(), fallback: navigator.onLine};
    }
  }

  async function fetchPageSpeed(address, either, host) {
    try {
      const query = new URLSearchParams([['url', address], ['strategy', 'mobile'], ['category', 'accessibility'], ['category', 'best-practices'],
                                         ['category', 'seo'], ['category', 'performance']]);
      const response = await fetch(`${PAGESPEED}?${query}`, {
        signal: either, cache: 'no-store', credentials: 'omit', redirect: 'error', referrerPolicy: 'no-referrer'
      });
      const text = await body(response);
      let answer;
      try {
        answer = JSON.parse(text);
      } catch {}
      const report = answer?.lighthouseResult;
      if (response.ok && hasResult(report)) return {report};
      return pagespeedRefusal(response, answer, host);
    } catch (error) {
      if (either.aborted) throw either.reason;
      if (error instanceof AddressError) throw error;
      return {error: unreachable(), site: false};
    }
  }

  // Send one address, and nothing else. Try the second service automatically if the first fails.
  async function ask(address, signal) {
    const {host} = new URL(address), total = new AbortController();
    const totalTimer = setTimeout(() => total.abort(new AddressError(late)), WAIT);
    async function attempt(run, fallbackOnTimeout) {
      const budget = new AbortController();
      const timer = setTimeout(() => budget.abort(new AddressError(late)), SERVICE_WAIT);
      const either = AbortSignal.any([signal, total.signal, budget.signal]);
      try {
        return await run(either);
      } catch (error) {
        if (signal.aborted) throw signal.reason;
        if (total.signal.aborted) throw total.signal.reason;
        if (budget.signal.aborted) {
          if (fallbackOnTimeout) return {error: late, fallback: true, site: false};
          throw budget.signal.reason;
        }
        throw error;
      } finally {
        clearTimeout(timer);
      }
    }
    try {
      const first = await attempt(either => fetchMicrolink(address, either, host), true);
      if (first.report) return first.report;
      if (signal.aborted) throw signal.reason;
      if (total.signal.aborted) throw total.signal.reason;
      if (!first.fallback || !navigator.onLine) throw new AddressError(first.error);
      const second = await attempt(either => fetchPageSpeed(address, either, host), false);
      if (second.report) return second.report;
      if (signal.aborted) throw signal.reason;
      if (total.signal.aborted) throw total.signal.reason;
      if (!navigator.onLine) throw new AddressError(unreachable());
      throw new AddressError(second.site ? second.error : first.error);
    } finally {
      clearTimeout(totalTimer);
    }
  }

  // Everything below treats the report as written by the page it describes, or by whoever sent it:
  // known fields only, each with its type checked, and text without control or direction characters.
  const MOST = 1000, PICTURE = 12e6;
  const string = value => typeof value === 'string' ? value : '';
  const list = value => Array.isArray(value) ? value.filter(record) : [];
  const between = (n, least, most) => typeof n === 'number' && n >= least && n <= most;
  const clean = value => string(value).slice(0, 1000).replace(/[\s\p{Cc}\u061c\u200e\u200f\u202a-\u202e\u2066-\u2069]+/gu, ' ').trim();
  const warned = values => Array.isArray(values) && values.some(value => clean(value) || clean(value?.id) || clean(value?.message));
  const validAudit = (audit, id) => record(audit) && (audit.id === undefined || audit.id === id) &&
    (audit.errorMessage == null || audit.errorMessage === '');

  // Compare before redacting. Two different queries can both appear as "?…" in a saved report.
  function detour(asked, final, changed = asked !== final) {
    if (!changed) return '';
    const from = new URL(asked), to = new URL(final), request = `You asked for ${bare(asked)}. `;
    // A whole part of the address, as in /login.php. An article can be called how-to-log-in.
    const door = ({host, pathname}) => [...host.split('.'), ...pathname.split('/')].some(part =>
      /^(?:wp-)?(?:(?:log|sign)[-_]?[io]n|sso|o?auth2?|authorize|saml2?)(?:\.\w+)?$/i.test(part));
    if (door(to) && !door(from)) return request + `This looks like the sign-in page at ${to.host}, not the page you asked for. ${paste}`;
    const change = from.host !== to.host ? `${from.host} sent Chrome to ${to.host}.`
      : from.pathname !== to.pathname ? `Chrome opened a different path on ${to.host}.` : 'The query or fragment changed.';
    return request + `${change} These findings are about the page Chrome showed.`;
  }

  // Why Lighthouse has no result for the page that was asked for.
  function failure({code, message}, status, host) {
    status ??= /Status code: ([45]\d\d)\b/i.exec(string(message))?.[1];
    if (status === '401' || status === '403') return `${host} wants a sign-in, or turns automated visits away. ${paste}`;
    if (status === '429') return blocked(host);
    if (status >= 500) return `${host} answered with an error of its own (${status}). Try again later, or paste the page’s HTML.`;
    if (status) return `${host} answered with an error (${status}). Check the address.`;
    if (code === 'PAGE_HUNG' || code === 'PROTOCOL_TIMEOUT') return slow(host);
    // Chrome gives up on a page when it turns out to be a download.
    if (code === 'NOT_HTML' || string(message).includes('net::ERR_ABORTED'))
      return 'This address leads to a file, not a web page. Use the address of a page.';
    if (code === 'DNS_FAILURE' || code === 'FAILED_DOCUMENT_REQUEST' || code === 'NO_DOCUMENT_REQUEST') return silent(host);
    if (code === 'INSECURE_DOCUMENT_REQUEST') return `Chrome doesn’t accept the security certificate of ${host}. ${paste}`;
    return `Lighthouse couldn’t check ${host}. Try again, or paste the page’s HTML.`;
  }

  // A form field's "label" can be its value. Never keep that, a URL query or an attribute selector.
  function label(node) {
    const words = clean(node.nodeLabel), selector = clean(node.selector), snippet = clean(node.snippet);
    const own = selector.split(' > ').at(-1);
    if (/^<(?:input|select|textarea|option)\b/i.test(snippet) || /^(?:input|select|textarea|option)\b/i.test(own) ||
        /\bvalue\s*=/i.test(snippet)) return '';
    if (words && words !== selector && !/\?\S|https?:\/\/\S*[@#]|\bvalue\s*=/i.test(words))
      return `“${AuditFindings.cut(words, 300)}”`;
    const [, file] = /\ssrc="(?!data:)(?:[^"?#]*\/)?([^"/?#@=]+)/.exec(snippet) || [];
    const name = file || (/^[\w-]*[.#][\w.#-]+$/.test(own) ? own : '');
    return name ? `“${AuditFindings.cut(name, 300)}”` : '';
  }

  // Lighthouse gives colours and sizes only in a sentence. Use them if the page's own engine agrees.
  function figures(id, sentence) {
    const {limits} = AuditFrame;
    if (id === 'target-size') {
      const [w, h] = (/(?:^|[\s(])(\d+(?:\.\d+)?)px by (\d+(?:\.\d+)?)px, should/.exec(sentence) || []).slice(1).map(Number), limit = limits.target_px;
      return Number.isFinite(w) && Number.isFinite(h) && Math.min(w, h) < limit ? {w, h, limit} : null;
    }
    const text = id === 'color-contrast' && /contrast of ([\d.]+) \(foreground color: (#[\da-f]{6}), background color: (#[\da-f]{6}), font size: [\d.]+pt \(([\d.]+)px\), font weight: (normal|bold|\d+)\)/i.exec(sentence);
    if (!text) return null;
    const [, given, foreground, background, px, weight] = text;
    if (!Number.isFinite(Number(px)) || Number(px) <= 0) return null;
    const limit = contrastFloor({text_px: Number(px), weight: /^bold$/i.test(weight) ? limits.bold_weight : Number(weight) || 400}, limits);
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
    // A failed status check is decisive even when the service omits the human-readable code.
    const error = lhr?.runtimeError, http = lhr?.audits?.['http-status-code'];
    const code = value => /^([45]\d\d)$/.exec(Number.isInteger(value) ? String(value) : string(value).trim())?.[1];
    const status = code(http?.displayValue) || code(http?.numericValue);
    if (status || error != null && error.code !== 'NO_ERROR')
      throw new AddressError(failure(record(error) ? error : {}, status, new URL(asked).host));
    if (http?.score === 0) throw new AddressError(`The page returned an unsuccessful HTTP status. Check the address. ${paste}`);
    const httpUnknown = !validAudit(http, 'http-status-code') || http.scoreDisplayMode !== 'binary' || http.score !== 1;
    const final = string(lhr?.finalDisplayedUrl ?? lhr?.finalUrl), made = new Date(string(lhr?.fetchTime));
    const version = /^\d{1,3}(?:\.\d{1,3}){1,2}(?!\d)/.exec(string(lhr?.lighthouseVersion))?.[0];
    if (!record(lhr?.audits) || !version || !final || isNaN(made)) throw new AddressError(unusable);
    if (/^http:/i.test(final)) throw new AddressError(`Chrome ended up at an insecure http address instead of the https page. ${paste}`);
    if (!publicHTTPS(final)) throw new AddressError(`The report doesn’t end at a public https address. ${paste}`);

    const captured = record(lhr.fullPageScreenshot) ? lhr.fullPageScreenshot : lhr.audits['full-page-screenshot']?.details;
    const {screenshot, nodes} = record(captured) ? captured : {};
    const data = string(screenshot?.data);
    const picture = data.length <= PICTURE && /^data:image\/(?:jpeg|png|webp);base64,[A-Za-z0-9+/]+=*$/.test(data) &&
      between(screenshot.width, 1, 20000) && between(screenshot.height, 1, 20000)
      ? {data, width: screenshot.width, height: screenshot.height} : null;

    const findings = [], tested = new Set(), untested = new Set(), skipped = new Set();
    let cut = false, loose = 0, text = false, warning = warned(lhr.runWarnings) || warned(http?.warnings);
    // Where an item is, unless it stands for the whole page.
    function place({node, text}) {
      if (!record(node)) return text === undefined ? [] : [{where: `item ${loose++}`, label: label({nodeLabel: text}), box: null}];
      if (/^<(?:html|head|title|meta|body)\b/i.test(string(node.snippet))) return [];
      const id = string(node.lhId);
      return [{where: /^\d+-\d+-[\w-]+$/.test(id) ? id : `item ${loose++}`, label: label(node),
               box: box(record(nodes) && Object.hasOwn(nodes, id) ? nodes[id] : null, picture)}];
    }
    function inspect(status, id, rule) {
      const audit = lhr.audits[id];
      if (!validAudit(audit, id)) return untested.add(rule);
      const {score, scoreDisplayMode: mode} = audit;
      warning ||= warned(audit.warnings);
      if (mode === 'notApplicable' && score == null) return skipped.add(rule);
      const binary = mode === 'binary' && (score === 0 || score === 1);
      const listed = mode === 'informative' && (score == null || between(score, 0, 1));
      const metric = mode === 'metricSavings' && between(score, 0, 1);
      if (!binary && !listed && !metric) return untested.add(rule);
      if (binary && score === 1) {
        if (id === 'color-contrast') text = true;
        return tested.add(rule);
      }
      // A binary failure stands even without locations. An advisory list needs actual observations.
      let items = list(audit.details?.items).filter(({node, text}) => clean(text) || record(node) &&
        (clean(node.lhId) || clean(node.selector) || clean(node.snippet) || clean(node.nodeLabel) || clean(node.explanation)));
      if (!binary && !items.length && !(metric && id === 'layout-shifts' && Number.isFinite(audit.metricSavings?.CLS)))
        return untested.add(rule);
      tested.add(rule);
      if (listed && id === 'layout-shifts' && score !== 0 || metric && score === 1) return;
      if (!binary) status = 'REVIEW';
      // Links that share their words are listed under the first of them.
      if (id === 'identical-links-same-purpose')
        items = items.flatMap(item => [item, ...list(item.subItems?.items).map(({relatedNode}) => ({node: relatedNode}))]);
      cut ||= items.length > MOST;
      items = items.slice(0, MOST).map(item => ({at: place(item), measured: figures(id, clean(item.node?.explanation))}));
      const rest = items.filter(({measured}) => !measured);
      for (const {at, measured} of items) if (measured) {
        if (id === 'color-contrast') text = true;
        findings.push({status, rule, at, ...measured});
      }
      if (rest.length || !items.length)
        findings.push({status: /^(?:color-contrast|target-size)$/.test(id) ? 'REVIEW' : status, rule, audit: id, at: rest.flatMap(({at}) => at)});
    }
    for (const [id, [rule]] of Object.entries(AuditFindings.failures)) inspect('FAIL', id, rule);
    for (const [id, [rule]] of Object.entries(AuditFindings.reviews)) inspect('REVIEW', id, rule);
    if (!tested.size) throw new AddressError(unusable);

    const width = lhr.configSettings?.screenEmulation?.width, screen = between(width, 200, 5000) ? Math.round(width) : null;
    if (picture && screen && picture.width > screen + 1)
      findings.push({status: 'REVIEW', rule: 'type-user-scaling', wide_px: Math.round(picture.width), screen_px: screen, at: []});
    // A Lighthouse report has no direct evidence of an intentional design or exception.
    for (const finding of findings) {
      const failed = finding.status === 'FAIL';
      finding.disposition = failed ? 'violation' : 'unresolved';
      finding.disposition_reason = failed ? 'Lighthouse reported a failure for this check.'
        : 'The Lighthouse report does not establish a violation. Check the live page.';
    }
    const chrome = /Chrome\/(\d{1,4})/.exec(string(lhr.userAgent))?.[1];
    // Several Lighthouse checks can contribute to one rule. Count it once if any supplied evidence;
    // a missing sibling is still a gap, unlike one that legitimately didn't apply.
    const notApplicable = [...skipped].filter(rule => !tested.has(rule) && !untested.has(rule));
    return {findings, text, tested: tested.size, untested: [...untested], notApplicable, cut, warning, httpUnknown,
            picture, screen, tool: `Lighthouse ${version}`, browser: chrome ? `Chrome ${chrome}` : 'Chrome', made,
            final: bare(final), changed: final !== asked, otherRequest: !!lhr.requestedUrl && lhr.requestedUrl !== asked};
  }

  return {AddressError, parse, bare, ask, read, detour};
})();
