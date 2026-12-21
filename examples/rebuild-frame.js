window.ReferenceFrame = (() => {
  'use strict';

  // The only navigation is to this constant, empty document. Even the preview
  // of a reconstruction goes through the same non-executable DOM builder.
  const shell = `<!doctype html><html><head>
    <meta http-equiv="Content-Security-Policy" content="default-src 'none'; base-uri 'none'; form-action 'none'; style-src 'unsafe-inline'">
    <meta http-equiv="X-DNS-Prefetch-Control" content="off">
    <meta name="referrer" content="no-referrer">
  </head><body></body></html>`;
  class PreviewError extends Error {}
  const unavailable = 'Could not measure the preview. Keep it visible and use a current browser.';

  function mount(frame) {
    frame.setAttribute('sandbox', 'allow-same-origin');
    frame.setAttribute('aria-hidden', 'true');
    frame.tabIndex = -1;
    Object.assign(frame.style, {width: '1280px', height: '800px', maxWidth: 'none', border: '0', pointerEvents: 'none'});
    return new Promise((resolve, reject) => {
      const timer = setTimeout(() => {
        frame.removeEventListener('load', loaded);
        reject(new PreviewError(unavailable));
      }, 5000);
      function loaded() {
        const doc = frame.contentDocument;
        if (doc?.URL === 'about:blank') return;
        clearTimeout(timer);
        frame.removeEventListener('load', loaded);
        if (doc?.URL !== 'about:srcdoc' || doc.readyState !== 'complete' || !doc.body) {
          reject(new PreviewError(unavailable));
          return;
        }
        // Keep normal hit testing *inside* the document for the sampler, but
        // don't let even a programmatic activation follow a fragment or toggle.
        for (const type of ['click', 'auxclick', 'submit', 'keydown', 'dragstart'])
          doc.addEventListener(type, event => event.preventDefault(), true);
        resolve(doc);
      }
      frame.addEventListener('load', loaded);
      frame.srcdoc = shell;
    });
  }

  const tags = new Set(`a abbr address article aside b bdi bdo blockquote br button caption cite code col colgroup
    dd del details dfn div dl dt em fieldset figcaption figure footer h1 h2 h3 h4 h5 h6 header hgroup hr i ins kbd
    label legend li main mark nav ol p pre q rp rt ruby s samp section small span strong sub summary sup table tbody
    td tfoot th thead time tr u ul var wbr`.split(/\s+/));
  const media = new Set('audio canvas embed frame frameset iframe img math object picture source svg track video'.split(' '));
  const fields = new Set('datalist form input meter option output progress select textarea'.split(' '));
  const attributes = new Set('id class lang dir role aria-level aria-labelledby aria-disabled aria-hidden disabled open'.split(' '));
  const properties = new Set(`appearance aspect-ratio backdrop-filter bottom clear clip clip-path color color-scheme
    contain content content-visibility direction display filter float gap hyphens isolation left letter-spacing
    line-height mix-blend-mode opacity order pointer-events position right rotate row-gap scale tab-size top translate
    vertical-align visibility z-index zoom -webkit-text-fill-color -webkit-text-stroke-color -webkit-text-stroke-width`.split(/\s+/));
  const families = /^(?:align|background|border|box|break|column|container|flex|font|grid|inset|justify|list-style|margin|outline|overflow|padding|place|text|transform|white-space|word|writing)(?:-|$)/;
  const dimensions = /^(?:min-|max-)?(?:width|height|block-size|inline-size)$/;
  const functions = new Set(`calc clamp max min var fit-content minmax repeat rgb rgba hsl hsla hwb lab lch oklab oklch
    color color-mix linear-gradient radial-gradient conic-gradient repeating-linear-gradient repeating-radial-gradient
    translate translatex translatey translate3d scale scalex scaley rotate skew skewx skewy matrix inset rect circle
    ellipse polygon opacity grayscale brightness contrast saturate`.split(/\s+/));

  function safeValue(value) {
    // No escapes, comments, at-rules, URL/image constructors, attr() or worklets,
    // including in custom properties. Only ordinary layout and paint functions.
    if (/[\\@{}<>]|\/\*/.test(value) || /\brepeat\((?!\s*(?:[1-9]\d?|auto-fit|auto-fill)\s*,)/i.test(value)) return false;
    for (const [, name] of value.matchAll(/(?<![\w-])([\w-]+)\(/g))
      if (!functions.has(name.toLowerCase())) return false;
    return true;
  }

  function populate(doc, source, omissions, unknowns) {
    const win = doc.defaultView;
    const template = doc.createElement('template');
    const body = doc.createDocumentFragment(), sheets = [], roots = new Set();
    let nodes = 0, cssSize = 0, rules = 0;
    function limit() {
      throw new PreviewError('This page is too complex to preview. Try a smaller static HTML section.');
    }
    function omit(code, reason) {
      omissions.add(code);
      unknowns.add(reason);
    }
    const paint = () => omit('unsupported paint', 'Some styles or external resources were excluded.');
    const structure = () => omit('unsupported structure', 'Unsupported markup or behavior was excluded.');

    // Parse CSS off the rendering tree. Never attach a source <style> or copy an
    // unchecked style attribute. Keep var()-based shorthands intact: CSSOM can
    // expose empty longhand values for them, so check the serialization too.
    function declarations(style) {
      for (const key of Array.from(style)) {
        const value = style.getPropertyValue(key);
        const allowed = properties.has(key) || families.test(key) || dimensions.test(key) || /^--[\w-]+$/.test(key);
        if (!allowed || value.length > 4096 || !safeValue(value) ||
            (key === 'content' && !/^(?:none|normal|""|'')$/.test(value))) {
          style.removeProperty(key);
          paint();
        }
      }
      if (!safeValue(style.cssText)) {
        for (const key of Array.from(style)) if (!style.getPropertyValue(key)) style.removeProperty(key);
        paint();
        if (!safeValue(style.cssText)) throw new PreviewError('Use simpler inline CSS without external resources.');
      }
    }
    function prune(sheet, depth) {
      if (depth > 8) limit();
      for (let i = sheet.cssRules.length - 1; i >= 0; --i) {
        if (++rules > 1024) limit();
        const rule = sheet.cssRules[i];
        if (rule instanceof win.CSSStyleRule && rule.selectorText.length <= 512 && !/:has\(/i.test(rule.selectorText)) {
          declarations(rule.style);
          if (rule.cssRules?.length) prune(rule, depth + 1);
        } else if (rule instanceof win.CSSMediaRule || (win.CSSContainerRule && rule instanceof win.CSSContainerRule)) {
          prune(rule, depth + 1);
        } else {
          sheet.deleteRule(i);
          paint();
        }
      }
    }
    function stylesheet(node) {
      if (node.type && node.type.toLowerCase() !== 'text/css') return paint();
      const css = node.textContent;
      if ((cssSize += css.length) > 256 * 1024 || sheets.length >= 64) limit();
      // replaceSync on a constructed sheet discards @import without loading it.
      if (/@import|\\/i.test(css)) paint();
      const sheet = new win.CSSStyleSheet({media: node.media});
      sheet.replaceSync(css);
      prune(sheet, 0);
      sheets.push(sheet);
    }
    function copyAttributes(node, output) {
      for (const {name, value} of node.attributes) {
        if (attributes.has(name) || /^data-[\w-]+$/.test(name)) output.setAttribute(name, value);
        else if (name === 'tabindex' && value === '-1') output.tabIndex = -1;
        else if (name === 'style') {
          if ((cssSize += value.length) > 256 * 1024) limit();
          declarations(node.style);
          output.style.cssText = node.style.cssText;
        } else if (name === 'href' && node.localName === 'a') {
          // A bare '#' in srcdoc resolves against the *host* page's URL.
          output.setAttribute('href', 'about:srcdoc#');
        } else if (/^(?:on|src|ping|action|formaction|background|autofocus|popover)/.test(name)) structure();
      }
      if (output.matches('a,button,summary')) output.tabIndex = -1;
      if (output.localName === 'button') output.type = 'button';
    }
    function copy(parent, target, depth) {
      if (depth > 64) limit();
      for (const node of parent.childNodes) {
        if (++nodes > 5000) limit();
        if (node.nodeType === 3) {
          if (node.length > 16384) limit();
          target.appendChild(doc.createTextNode(node.data));
          continue;
        }
        if (node.nodeType !== 1) continue;
        const tag = node.localName;
        if (node.namespaceURI !== 'http://www.w3.org/1999/xhtml' || media.has(tag)) {
          omit('media', 'Media, drawings or embedded documents were excluded.');
        } else if (fields.has(tag)) {
          omit('fields', 'Forms, fields and their values were excluded.');
        } else if (tag === 'script' || tag === 'noscript') {
          omit('unsupported structure', 'Scripts were not run; script-dependent content was not checked.');
        } else if (tag === 'style') stylesheet(node);
        else if (tag === 'link') paint();
        else if (tag === 'title' || (tag === 'meta' && (!node.hasAttribute('http-equiv') ||
          node.matches('[http-equiv=x-dns-prefetch-control i][content=off i]')))) continue;
        else if (!tags.has(tag) && tag !== 'dv-html' && tag !== 'dv-body') structure();
        else if (node.matches('[contenteditable]:not([contenteditable=false i]),[role=textbox i],[role=combobox i],' +
          '[role=checkbox i],[role=switch i],[role=radio i],[role=slider i]')) {
          omit('fields', 'Forms, fields and their values were excluded.');
        } else if (node.matches('[hidden],[inert]') || (node.matches('[aria-hidden=true i]') &&
          (node.hasChildNodes() || node.matches('a,button,summary,[role]')))) {
          omit('unsupported structure', 'Hidden or inactive content was excluded.');
        } else if (tag === 'dv-html' || tag === 'dv-body') {
          if (target !== body || roots.has(tag)) { structure(); continue; }
          roots.add(tag);
          copyAttributes(node, tag === 'dv-html' ? doc.documentElement : doc.body);
          copy(node, target, depth + 1);
        } else {
          const output = doc.createElement(tag);
          copyAttributes(node, output);
          copy(node, output, depth + 1);
          target.appendChild(output);
        }
      }
    }

    // Template fragment parsing normally discards html/body and their styles.
    // Keep those wrappers inert too; no parsed node is ever adopted or cloned.
    let tokens = 0;
    for (let at = source.indexOf('<'); at !== -1; at = source.indexOf('<', at + 1)) if (++tokens > 10000) limit();
    template.innerHTML = source.replace(/<(\/?)(html|body)(?=[\t\n\f\r />])/gi, '<$1dv-$2');
    copy(template.content, body, 0);
    doc.adoptedStyleSheets = sheets;
    doc.body.appendChild(body);
  }

  // A layout read flushes both viewport and container queries. No scripts,
  // downloadable fonts, images, transitions or animations are admitted.
  function viewport(frame, doc, width) {
    frame.style.width = `${width}px`;
    const rect = frame.getBoundingClientRect(), win = doc.defaultView;
    if (!frame.isConnected || frame.contentDocument !== doc || !frame.checkVisibility({checkOpacity: true,
      checkVisibilityCSS: true, contentVisibilityAuto: true}) || !rect.width || !rect.height ||
      win.innerWidth !== width || win.innerHeight !== 800 || !doc.scrollingElement?.clientWidth)
      throw new PreviewError(unavailable);
    return doc.scrollingElement;
  }

  function report(samples, overflow, unknowns) {
    const {targets, missing} = samples, runs = [], reviews = new Set();
    for (const [, reason] of missing) unknowns.add(reason);
    for (const {foreground, background, text_px, weight, review, id} of samples.runs) {
      const ratio = RebuildDesign.contrast(foreground, background);
      if (ratio === null) { unknowns.add('Unresolved text or background color.'); continue; }
      const large = text_px >= 24 || (text_px >= 14 * 4 / 3 && weight >= 700);
      if (review === 'aria-disabled') reviews.add('Check whether ARIA-disabled controls are actually inactive.');
      if (review === 'symbol') reviews.add('Check whether control glyphs are text, symbols or decoration.');
      runs.push({ratio, minimum: review ? null : large ? 3 : 4.5, foreground, background: background.join(' + '), where: id});
    }
    if (!runs.length) unknowns.add('No visible text with a measurable color pair.');
    for (const {w, h, hit, purposeIssue} of targets) {
      if (Math.min(w, h) < 24) reviews.add('Check targets under 24 × 24 CSS px, their spacing and any exceptions.');
      if (!hit) unknowns.add('A target was clipped, covered or split across boxes.');
      if (purposeIssue) reviews.add(purposeIssue);
    }
    if (targets.length) reviews.add('Test keyboard operation and visible focus on the live page.');
    if (overflow) reviews.add(`At 320 CSS px, check ${overflow} px of horizontal overflow for content loss or two-axis scrolling.`);
    return {runs, targets, overflow, unknowns: [...unknowns], reviews: [...reviews]};
  }

  async function inspect(frame, source, {generated = false, narrow = false} = {}) {
    const bytes = (generated ? 4 : 1) * 1024 * 1024;
    if (typeof source !== 'string' || source.length > bytes ||
        (source.length > bytes / 3 && new TextEncoder().encode(source).length > bytes))
      throw new PreviewError(generated ? 'The rebuilt page is too large to preview.' : 'Use UTF-8 HTML up to 1 MiB.');
    try {
      const doc = await mount(frame);
      const omissions = new Set(), unknowns = new Set();
      populate(doc, source, omissions, unknowns);
      viewport(frame, doc, 1280);
      const pattern = generated ? null : extractBlueprint(doc.defaultView);
      if (pattern) {
        if (!pattern.content.items.length) throw new PreviewError('No usable visible text or controls. Try static HTML in the first 1280 × 800 pixels.');
        if (omissions.size) pattern.omissions = [...new Set([...pattern.omissions, ...omissions])];
      }
      const samples = samplePage(doc.defaultView);
      if (generated && !samples.runs.length && !samples.targets.length && !samples.missing.length)
        throw new PreviewError('No visible text or controls could be measured on the rebuilt page.');
      const scroller = viewport(frame, doc, 320);
      const overflow = Math.max(0, scroller.scrollWidth - scroller.clientWidth);
      if (!narrow) viewport(frame, doc, 1280);
      return {pattern, report: report(samples, overflow, unknowns)};
    } catch (error) {
      // DOM exceptions can quote rejected input; never forward it to the UI.
      if (error instanceof PreviewError) throw error;
      throw new PreviewError(unavailable);
    }
  }

  return {inspect};
})();
