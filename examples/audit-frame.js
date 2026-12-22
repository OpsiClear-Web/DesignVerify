window.AuditFrame = (() => {
  'use strict';

  // The only navigation is to this constant, empty document. The corrected copy
  // goes through the same non-executable DOM builder as the pasted page.
  const shell = `<!doctype html><html><head>
    <meta http-equiv="Content-Security-Policy" content="default-src 'none'; base-uri 'none'; form-action 'none'; style-src 'unsafe-inline'">
    <meta http-equiv="X-DNS-Prefetch-Control" content="off">
    <meta name="referrer" content="no-referrer">
  </head><body></body></html>`;
  const HEIGHT = 800;
  // The command line takes these from policy.py and pagecheck.py. test_pagecheck.py compares the two.
  const limits = {text_ratio: 4.5, ui_ratio: 3, large_pt: 18, bold_pt: 14, bold_weight: 700, target_px: 24, screens: 40};
  // The largest page, in bytes, as on the command line. The limits in `populate` are more than twice what the
  // largest of 14 real sites needed, and low enough that no step freezes the browser for long.
  const largest = 4 * 1024 * 1024;
  // Something to tell the reader. `ours` if their page has nothing to do with it.
  class PageError extends Error {
    constructor(message, ours = false) {
      super(message);
      this.ours = ours;
    }
  }

  // Give the browser a turn. Unlike a timer, this isn't slowed down in a background tab.
  const turn = () => new Promise(resolve => {
    const {port1, port2} = new MessageChannel();
    port1.onmessage = resolve;
    port2.postMessage(null);
  });
  // Do one job in small steps, so that this page still scrolls, shows how far it is and can be cancelled.
  async function inSteps({signal, progress}, run) {
    let doing = '', until = 0;
    async function rest() {
      await turn();
      signal?.throwIfAborted();
      until = performance.now() + 40;
    }
    function start(what) {
      doing = what;
      progress?.(what);
      return rest();
    }
    try {
      return await run({start, rest, due: () => performance.now() > until});
    } catch (error) {
      if (error instanceof PageError || signal?.aborted) throw error;
      // The browser's own message can quote the page, so give only its kind.
      throw new PageError(`The audit failed while ${doing} (${error.name}). The fault is ours. Use the command below instead.`, true);
    }
  }

  function mount(frame) {
    frame.setAttribute('sandbox', 'allow-same-origin');
    frame.setAttribute('aria-hidden', 'true');
    frame.tabIndex = -1;
    return new Promise((resolve, reject) => {
      const timer = setTimeout(() => {
        frame.removeEventListener('load', loaded);
        reject(new PageError('The preview took longer than 5 seconds to open. Your browser may be busy, so try again.', true));
      }, 5000);
      function loaded() {
        const doc = frame.contentDocument;
        if (doc?.URL === 'about:blank') return;
        clearTimeout(timer);
        frame.removeEventListener('load', loaded);
        if (doc?.URL !== 'about:srcdoc' || doc.readyState !== 'complete' || !doc.body) {
          reject(new PageError('Your browser didn’t open the preview. An extension may be blocking it. Use the command below instead.', true));
          return;
        }
        // Keep normal hit testing *inside* the document for the sampler, but
        // don't let even a programmatic activation follow a link or toggle.
        for (const type of ['click', 'auxclick', 'submit', 'keydown', 'dragstart'])
          doc.addEventListener(type, event => event.preventDefault(), true);
        resolve(doc);
      }
      frame.addEventListener('load', loaded);
      frame.srcdoc = shell;
    });
  }

  const words = text => new Set(text.trim().split(/\s+/));
  const tags = words(`a abbr address article aside b bdi bdo big blockquote br button caption center cite code col colgroup
    datalist dd del details dfn dialog div dl dt em fieldset figcaption figure font footer form h1 h2 h3 h4 h5 h6 header
    hgroup hr i input ins kbd label legend li main mark menu meter nav noscript ol optgroup option output p picture pre
    progress q rp rt ruby s samp search section select small span strike strong sub summary sup table tbody td textarea
    tfoot th thead time tr tt u ul var wbr`);
  // Empty stand-ins keep the measured layout. They have no source to load.
  const pictures = words('canvas img svg video');
  const embeds = words('audio embed frame frameset iframe math object');
  const silent = words('base link meta param source template title track');
  const attributes = words(`align bgcolor border cellpadding cellspacing checked class color cols colspan contenteditable dir
    disabled face for height hidden id inert lang link multiple nowrap open placeholder popover readonly required role
    rows rowspan selected size span start tabindex text title type valign viewBox width`);
  const buttons = 'input:is([type=button i],[type=submit i],[type=reset i])';
  const properties = words(`all anchor-name anchor-scope animation-name appearance aspect-ratio backdrop-filter bottom
    caption-side clear clip clip-path color color-scheme contain content content-visibility counter-increment counter-reset
    counter-set direction display field-sizing filter float gap hyphens isolation left letter-spacing line-break
    line-height mask-image mix-blend-mode opacity order perspective perspective-origin pointer-events position
    position-anchor position-area right rotate row-gap scale tab-size table-layout top translate unicode-bidi
    vertical-align visibility z-index zoom -webkit-border-horizontal-spacing -webkit-border-vertical-spacing
    -webkit-line-clamp -webkit-text-fill-color -webkit-text-stroke-color -webkit-text-stroke-width -webkit-writing-mode`);
  const families = /^(?:(?:-webkit-)?box|align|background|border|break|column|container|flex|font|grid|inset|justify|list-style|margin|offset|outline|overflow|padding|place|text|transform|white-space|word|writing)(?:-|$)/;
  const dimensions = /^(?:min-|max-)?(?:width|height|block-size|inline-size)$/;
  // Left out without a note: these can't change what is measured in a still page. Text under an
  // animation stays unmeasured because its name is kept.
  const irrelevant = /^(?:-webkit-(?:app-region|font-smoothing|highlight|locale|mask|overflow-scrolling|tap-highlight-color|touch-callout|user-)|accent-color|animation|app-region|backface-visibility|baseline-|caret|clip-rule|color-(?:interpolation|rendering)|contain-intrinsic|cursor|dominant-baseline|fill|flood|forced-color-adjust|image-rendering|interpolate-size|lighting|marker|mask|math-|object-|orphans|overscroll|page|paint-order|position-(?:try|visibility)|print-color-adjust|quotes|resize|scroll|shape-rendering|speak|stop-|stroke|timeline|touch-action|transition|user-|vector-effect|view-|widows|will-change)/;
  const functions = words(`abs acos anchor anchor-size asin atan atan2 attr calc character-variant clamp cos counter counters
    cubic-bezier env exp fit-content hypot linear log max min minmax mod pow rem repeat round sign sin sqrt steps styleset
    stylistic tan var
    color color-mix contrast-color hsl hsla hwb lab lch light-dark oklab oklch rgb rgba
    conic-gradient linear-gradient radial-gradient repeating-conic-gradient repeating-linear-gradient repeating-radial-gradient
    matrix matrix3d perspective rotate rotate3d rotatex rotatey rotatez scale scale3d scalex scaley scalez skew skewx skewy
    translate translate3d translatex translatey translatez
    circle ellipse inset path polygon ray rect shape xywh
    blur brightness contrast drop-shadow grayscale hue-rotate invert opacity saturate sepia`);
  // What takes the place of a value that isn't copied. Each one keeps the text it touches unmeasured, as the
  // original would, instead of letting it pass for plain text.
  const blank = 'linear-gradient(transparent, transparent)';
  const standIns = {
    'background-image': blank, 'border-image-source': blank, 'list-style-image': blank, 'mask-image': 'linear-gradient(#000, #000)',
    'clip-path': 'inset(0)', content: '"·"', filter: 'opacity(1)', 'backdrop-filter': 'opacity(1)', transform: 'translate(0)'
  };
  // How the command line's Chrome answers questions about the visitor's settings and devices.
  const answers = {
    'forced-colors': 'none', 'prefers-contrast': 'no-preference', 'prefers-reduced-motion': 'no-preference',
    'color-gamut': 'srgb', hover: 'hover', 'any-hover': 'hover', pointer: 'fine', 'any-pointer': 'fine'
  };
  // Something that would have been fetched.
  const remote = /\burl\((?!\s*["']?(?:data:|#))/i;
  const address = /\burl\(\s*(?:"(?:[^"\\]|\\[^])*"|'(?:[^'\\]|\\[^])*'|[^)]*)\s*\)/gi;
  // Strings and comments can't load or run anything, whatever is in them.
  const inert = /"(?:[^"\\]|\\[^])*"|'(?:[^'\\]|\\[^])*'|\/\*[^]*?\*\//g;
  // What an unread declaration or rule would leave uncertain: the look of the text.
  const telling = /^(?:--|@|an? |background|color$|display$|font-(?:size|weight)$|opacity$|visibility$|-webkit-text-fill-color$)/;
  // Scroll bars and text sizing differ between devices, so leave both out.
  const steady = `*, ::before, ::after { scrollbar-width: none !important; }
    :root { forced-color-adjust: none !important; text-size-adjust: none !important; }`;
  // Switches one filled document between its light and dark schemes.
  const themes = new WeakMap();

  function safeValue(value) {
    // No escapes, at-rules, URL or image constructors or worklets, including in custom properties.
    // Only ordinary layout and paint functions.
    value = value.replace(inert, ' ');
    if (/[\\@{}<>]|\/\*/.test(value) || /\brepeat\((?!\s*(?:(?:[1-9]\d{0,2}|auto-fit|auto-fill)\s*,|var\())/i.test(value)) return false;
    for (const [, name] of value.matchAll(/(?<![\w-])([\w-]+)\(/g))
      if (!functions.has(name.toLowerCase())) return false;
    return true;
  }

  async function populate(doc, source, work) {
    const win = doc.defaultView;
    const template = doc.createElement('template');
    const body = doc.createDocumentFragment(), sheets = [new win.CSSStyleSheet()], roots = new Set(), switches = [];
    const left = {stylesheets: 0, scripts: 0, embeds: 0, markup: 0, linked: false, shadow: false, fonts: false,
                  css: new Set(), unsure: false};
    // Real destinations stay outside the preview's DOM.
    const links = new WeakMap();
    let nodes = 0, rules = 0, inBody = false;
    function limit() {
      throw new PageError('This page is too large to measure here. Paste one section, or use the command below.');
    }

    // Name what isn't copied. If it can change how text looks, nothing about the text is certain. A variable that no
    // property would take, such as a leftover from Sass, has no effect in the original either.
    const useful = value => /\bvar\(/.test(value) ||
      ['color', 'background', 'content', 'font-size', 'width', 'filter', 'transform'].some(key => win.CSS.supports(key, value));
    function leave(name, value) {
      if (name.startsWith('--') && !useful(value)) return;
      left.css.add(name);
      left.unsure ||= telling.test(name);
    }

    // Parse CSS off the rendering tree. Never attach a source <style> or copy an
    // unchecked style attribute. Keep var()-based shorthands intact: CSSOM can
    // expose empty longhand values for them, so check the serialization too.
    function declarations(style) {
      for (const key of Array.from(style)) {
        let value = style.getPropertyValue(key);
        const allowed = properties.has(key) || families.test(key) || dimensions.test(key) || /^--[\w-]+$/.test(key);
        const priority = style.getPropertyPriority(key);
        if (remote.test(value)) left.linked = true;
        if (key.startsWith('--') && /\burl\(/i.test(value)) {
          value = value.replace(address, blank);
          style.setProperty(key, value, priority);
        }
        if (allowed && value.length <= 16384 && safeValue(value)) {
          // A page that offers both schemes gets the one being measured, not the visitor's.
          if (key === 'color-scheme' && /\blight\b.*\bdark\b|\bdark\b.*\blight\b/.test(value))
            style.setProperty(key, 'var(--dv-scheme)', priority);
          // Off-screen parts are laid out only in a later frame. Lay them out now.
          if (key === 'content-visibility' && value === 'auto') style.setProperty(key, 'visible', priority);
          continue;
        }
        style.removeProperty(key);
        if (key in standIns) style.setProperty(key, standIns[key], priority);
        // Resetting something that was never copied changes nothing.
        else if (!irrelevant.test(key) && !/^(?:initial|inherit|unset|revert|revert-layer)$/.test(value)) leave(key, value);
      }
      // An address in a shorthand that also has a variable shows only here.
      if (!safeValue(style.cssText)) style.cssText = style.cssText.replace(address, blank);
      if (!safeValue(style.cssText)) {
        for (const key of Array.from(style)) if (!style.getPropertyValue(key)) {
          style.removeProperty(key);
          leave(key, '');
        }
        if (!safeValue(style.cssText)) {
          style.cssText = '';
          leave('a rule that can’t be read');
        }
      }
    }
    // Settle every question about the visitor now, so that a page gets the same answer on any machine.
    function settle(list) {
      const original = list.mediaText;
      const settled = scheme => original.replace(/\(\s*([a-z-]+)\s*(?::\s*([a-z-]+)\s*)?\)/gi, (question, name, value) => {
        const answer = {...answers, 'prefers-color-scheme': scheme}[name.toLowerCase()];
        if (!answer) return question;
        const holds = value ? value.toLowerCase() === answer : !/^no(?:ne|-preference)$/.test(answer);
        return holds ? '(width >= 0px)' : '(width < 0px)';
      });
      const light = settled('light'), dark = settled('dark');
      if (light !== original) list.mediaText = light;
      if (light !== dark) switches.push(night => { list.mediaText = night ? dark : light; });
    }
    const groups = ['CSSMediaRule', 'CSSContainerRule', 'CSSSupportsRule', 'CSSLayerBlockRule', 'CSSScopeRule'];
    const kept = ['CSSLayerStatementRule', 'CSSNamespaceRule'];
    // These don't change what is measured in a still page either.
    const idle = ['CSSCounterStyleRule', 'CSSFontFeatureValuesRule', 'CSSFontPaletteValuesRule', 'CSSKeyframesRule', 'CSSPageRule',
                  'CSSPositionTryRule', 'CSSStartingStyleRule', 'CSSViewTransitionRule'];
    async function prune(sheet, depth) {
      if (depth > 64) limit();
      for (let i = sheet.cssRules.length - 1; i >= 0; --i) {
        if (++rules > 100000) limit();
        if (work.due()) await work.rest();
        const rule = sheet.cssRules[i], type = rule.constructor.name;
        if (type === 'CSSStyleRule') {
          declarations(rule.style);
          if (rule.cssRules?.length) await prune(rule, depth + 1);
        } else if (type === 'CSSNestedDeclarations') declarations(rule.style);
        else if (groups.includes(type)) {
          if (type === 'CSSMediaRule') settle(rule.media);
          await prune(rule, depth + 1);
        } else if (!kept.includes(type) && !(type === 'CSSPropertyRule' && safeValue(rule.initialValue || ''))) {
          sheet.deleteRule(i);
          if (remote.test(rule.cssText)) left.linked = true;
          if (type === 'CSSFontFaceRule') left.fonts = true;
          else if (!idle.includes(type)) leave(/^@[\w-]+/.exec(rule.cssText)?.[0] || 'an unknown rule');
        }
      }
    }
    async function stylesheet(node) {
      if (node.type && node.type.toLowerCase() !== 'text/css') return;
      const css = node.textContent;
      if (sheets.length >= 512) limit();
      // replaceSync on a constructed sheet discards @import without loading it.
      left.stylesheets += (css.match(/@import\b/gi) || []).length;
      const sheet = new win.CSSStyleSheet({media: node.media});
      settle(sheet.media);
      sheet.replaceSync(css);
      await prune(sheet, 0);
      sheets.push(sheet);
    }
    function copyAttributes(node, output) {
      for (const {name, value} of node.attributes) {
        if (attributes.has(name) || /^(?:aria|data)-[\w-]+$/.test(name)) output.setAttribute(name, value);
        else if (name === 'value' && node.matches(`${buttons},li,meter,progress`)) output.setAttribute(name, value);
        else if (name === 'name' && node.matches('input[type=radio i]')) output.setAttribute(name, value);
        else if (name === 'style') {
          declarations(node.style);
          output.style.cssText = node.style.cssText;
        } else if (name === 'href' && node.localName === 'a') {
          // A bare '#' in srcdoc resolves against the *host* page's URL.
          output.setAttribute('href', 'about:srcdoc#');
          links.set(output, value.trim());
        }
      }
      if (output.localName === 'button') output.type = 'button';
    }
    // Positions count, both in a page's own selectors and in a finding's address. So something empty takes the
    // place of whatever is left out, except in the head.
    const place = target => { if (inBody || target !== body) target.appendChild(doc.createElement('template')); };
    async function copy(parent, target, depth) {
      if (depth > 100) limit();
      for (const node of parent.childNodes) {
        if (++nodes > 20000) limit();
        if (work.due()) await work.rest();
        if (node.nodeType !== 1) {
          if (node.length > 262144) limit();
          if (node.nodeType === 3 && /\S/.test(node.data)) inBody = true;
          if (inBody || target !== body) target.appendChild(node.nodeType === 3 ? doc.createTextNode(node.data) : doc.createComment(''));
          continue;
        }
        const tag = node.localName;
        if (tag !== 'script' && ['src', 'srcset', 'poster', 'data'].some(name => node.hasAttribute(name))) left.linked = true;
        if (tag === 'noscript' && !inBody && Array.from(node.children).every(child => child.matches('link,meta,style'))) {
          await copy(node, target, depth + 1);
        } else if (tag === 'script') {
          if (/^(?:|module|.*script)$/i.test(node.type)) left.scripts++;
          place(target);
        } else if (tag === 'style') {
          await stylesheet(node);
          place(target);
        } else if (silent.has(tag)) {
          if (node.matches('link[rel~=stylesheet i]:not([disabled])')) left.stylesheets++;
          if (node.matches('meta[name=color-scheme i]')) scheme(node.content);
          // It does nothing inside a frame, but says how a phone would show the page.
          if (node.matches('meta[name=viewport i]')) {
            const output = doc.head.appendChild(doc.createElement('meta'));
            output.name = 'viewport';
            output.content = node.content;
          }
          if (node.matches('template[shadowrootmode]')) left.shadow = true;
          place(target);
        } else if (tag === 'dv-html' || tag === 'dv-body') {
          if (target !== body || roots.has(tag)) { await copy(node, target, depth + 1); continue; }
          roots.add(tag);
          inBody ||= tag === 'dv-body';
          copyAttributes(node, tag === 'dv-html' ? doc.documentElement : doc.body);
          await copy(node, target, depth + 1);
        } else {
          inBody = true;
          if (pictures.has(tag)) {
            const output = doc.createElementNS(node.namespaceURI, tag);
            copyAttributes(node, output);
            target.appendChild(output);
          } else if (embeds.has(tag)) {
            left.embeds++;
            place(target);
          } else if (node.namespaceURI === 'http://www.w3.org/1999/xhtml' &&
                     (tags.has(tag) || /^[a-z][a-z0-9]*-[a-z0-9-]*$/.test(tag))) {
            const output = doc.createElement(tag);
            copyAttributes(node, output);
            await copy(node, output, depth + 1);
            target.appendChild(output);
          } else {
            left.markup++;
            place(target);
          }
        }
      }
    }
    // A page without styles of its own can still offer a dark scheme.
    function scheme(content) {
      const value = /\blight\b.*\bdark\b|\bdark\b.*\blight\b/i.test(content) ? 'var(--dv-scheme)' : /\bdark\b/i.test(content) ? 'dark' : 'light';
      sheets[0].insertRule(`:where(:root) { color-scheme: ${value}; }`);
    }

    // Template fragment parsing normally discards html/body and their styles.
    // Keep those wrappers inert too; no parsed node is ever adopted or cloned.
    let tokens = 0;
    for (let at = source.indexOf('<'); at !== -1; at = source.indexOf('<', at + 1)) if (++tokens > 40000) limit();
    template.innerHTML = source.replace(/<(\/?)(html|body)(?=[\t\n\f\r />])/gi, '<$1dv-$2');
    // A field called "children" would replace its form's own property of that name.
    for (const field of template.content.querySelectorAll('button,fieldset,img,input,object,output,select,textarea')) {
      if (field.id in win.HTMLFormElement.prototype) field.removeAttribute('id');
      if (field.hasAttribute('name')) field.setAttribute('name', `dv-${field.getAttribute('name')}`);
    }
    sheets[0].replaceSync(steady);
    await copy(template.content, body, 0);
    await work.rest();
    doc.adoptedStyleSheets = sheets;
    doc.body.appendChild(body);
    doc.title = Array.from(template.content.querySelectorAll('title')).find(node => !node.closest('svg'))?.textContent || '';
    switches.push(night => doc.documentElement.style.setProperty('--dv-scheme', night ? 'dark' : 'light'));
    themes.set(doc, night => { for (const change of switches) change(night); });
    themes.get(doc)(false);
    return {left, links};
  }

  // A layout read flushes both viewport and container queries. No scripts,
  // downloadable fonts, images, transitions or animations are admitted.
  async function viewport(frame, doc, width) {
    const win = doc.defaultView, late = performance.now() + 1000;
    frame.style.width = `${width}px`;
    // Safari resizes the page inside only when it draws the next frame.
    while (win.innerWidth !== width && performance.now() < late) await new Promise(resolve => setTimeout(resolve, 20));
    const rect = frame.getBoundingClientRect();
    if (!frame.isConnected || frame.contentDocument !== doc || !frame.checkVisibility({checkOpacity: true,
      checkVisibilityCSS: true, contentVisibilityAuto: true}) || !rect.width || !rect.height ||
      win.innerWidth !== width || win.innerHeight !== HEIGHT || !doc.scrollingElement?.clientWidth)
      throw new PageError(`The preview couldn’t be set to ${width} px wide. Keep this page open in front of you and try again.`, true);
    return doc.scrollingElement;
  }

  const clean = text => text.replace(/\s+/g, ' ').trim();
  const quote = text => `“${text.length > 40 ? `${text.slice(0, 39).trimEnd()}…` : text}”`;
  const fieldText = `input:not(${buttons},[type=hidden i],[type=checkbox i],[type=radio i],[type=range i],[type=color i]),` +
    'textarea,select';
  function find(doc, where) {
    const [path, child] = where.split(' [childNodes[');
    const el = doc.querySelector(path);
    return child ? el.childNodes[parseInt(child, 10)] : el;
  }
  function name(node) {
    if (node.nodeType === 3) return quote(clean(node.data));
    const field = node.matches(fieldText);
    const label = node.labels?.length ? node.labels[0].textContent : '';
    const text = [field ? '' : node.value || node.textContent, node.getAttribute('aria-label'), label,
                  node.getAttribute('placeholder')].map(part => clean(String(part || ''))).find(Boolean);
    if (text) return quote(text);
    if (node.matches('input[type=submit i]')) return quote('Submit');
    if (node.matches('input[type=reset i]')) return quote('Reset');
    return field ? 'an unlabelled field' : node.matches('a') ? 'a link without text' : 'a button without text';
  }
  function tag(el) {
    const label = el.classList[0] ? ` class="${el.classList[0]}"` : el.id ? ` id="${el.id}"` : '';
    return `<${el.localName}${label}>`;
  }

  function visible(doc, selector) {
    return Array.from(doc.querySelectorAll(selector)).filter(el => {
      const box = el.getBoundingClientRect();
      return box.width > 1 && box.height > 1 && el.checkVisibility({checkOpacity: true, checkVisibilityCSS: true});
    });
  }

  // The command line's passes: every screen in each colour scheme, then the page at 320 px.
  async function screens(win, work, theme = '') {
    const found = [], total = Math.ceil((win.document.scrollingElement.scrollHeight - 100) / (HEIGHT - 100));
    for (let more = true; more;) {
      const now = found.length + 1;
      await work.start(`measuring ${theme}screen ${now} of ${Math.max(now, Math.min(total, limits.screens))}`);
      found.push(samplePage(win, {floor: limits.target_px, purposes: false, captions: !theme}));
      more = samplePage(win, {advance: true});
      if (!more || found.length < limits.screens) continue;
      found.at(-1).missing.push(['document', 'length']);
      more = false;
    }
    win.scrollTo({top: 0, behavior: 'instant'});
    return found;
  }
  async function measure(frame, doc, left, dark, work) {
    const win = doc.defaultView, change = themes.get(doc), unstyled = left.stylesheets > 0 || left.unsure;
    await work.start('laying out the page');
    await viewport(frame, doc, 1280);
    await work.start('looking at its style');
    const look = () => judgeLook({...sampleLook(win), unstyled});
    const looks = [look()], light = await screens(win, work);
    await work.start('measuring it at 320 px wide');
    await viewport(frame, doc, 320);
    const reflow = samplePage(win, {reflow: true});
    await viewport(frame, doc, 1280);
    // What this copy of the page lacks leaves the same questions open as it does there.
    for (const [code, lost] of Object.entries({scripts: left.scripts, styles: unstyled, resources: left.linked,
                                               shadow: left.shadow, fonts: left.fonts}))
      if (lost) light[0].missing.push(['document', code]);
    let night = null;
    if (dark) {
      await work.start('looking at its dark theme');
      change(true);
      looks.push(look());
      night = await screens(win, work, 'dark ');
      change(false);
    }
    return {...judgePage({light, dark: night, reflow}, limits), looks: pageLooks(...looks)};
  }

  // Name every place a finding points to, for the list and the outlines.
  async function observe(frame, doc, left, dark, work, node) {
    const report = await measure(frame, doc, left, dark, work), names = new Map();
    await work.start('naming what was found');
    function place(where, label) {
      if (!names.has(where)) names.set(where, name(node(where)));
      return {where, label: label ?? names.get(where)};
    }
    for (const finding of report.findings) {
      const {where, places = /^html./.test(where) ? [where] : []} = finding;
      finding.at = [];
      for (const at of places) {
        if (work.due()) await work.rest();
        if (at !== 'document') finding.at.push(place(at, 'overflow_px' in finding ? tag(node(at)) : finding.reason === 'media' ? '' : undefined));
      }
    }
    const fields = visible(doc, 'input,select,textarea').filter(field => /^(?:email|tel|password)$/.test(field.type));
    return {...report, left, purposes: fields.length};
  }

  // Mark what has a block in the copy, so that leaving something out can't look
  // like fixing it.
  async function markKept(doc, report, pattern, blocks, work, node) {
    const parts = new Set(blocks.flatMap(block => block.parts || []));
    const controls = blocks.filter((_, i) => ['link', 'action', 'field'].includes(pattern.nodes[i].kind)).map(({el}) => el);
    const kept = part => parts.has(part) || controls.some(el => el.contains(part) || (part.nodeType === 1 && part.contains(el)));
    const texts = new Set(report.observations.text_runs.map(({where}) => where));
    for (const finding of report.findings) for (const at of finding.at) {
      at.kept = kept(node(at.where));
      if (finding.status === 'UNKNOWN' && at.where.endsWith(']')) texts.add(at.where);
    }
    let text = 0;
    for (const where of texts) {
      if (work.due()) await work.rest();
      const part = node(where);
      if (!kept(part) && !part.parentElement.closest('a[href],button,summary,[role=button]')) text++;
    }
    const lost = selector => visible(doc, selector).filter(el => !kept(el)).length;
    report.omitted = {
      text,
      controls: lost(`a[href],button,summary,[role=button],${buttons}`),
      fields: lost(`input:not(${buttons}),select,textarea`),
      pictures: visible(doc, 'img,svg,canvas,video').length,
      embeds: report.left.embeds
    };
  }

  // Pair the blank blueprint with this page's words. Only the page that pasted
  // them sees the result; a saved blueprint stays blank.
  function ownWords(doc, pattern, blocks, links) {
    const plain = (text, limit) => Array.from(clean(text).replace(/[\x00-\x1f\x7f-\x9f\u202a-\u202e]|\p{Cs}/gu, ''))
      .slice(0, limit).join('').trim();
    const usable = text => /[\p{L}\p{N}\p{P}\p{S}]/u.test(text);
    let unnamed = 0, unlinked = 0;
    const radios = [];
    function field(node, el) {
      const label = el.labels[0];
      const block = label ? blocks.findIndex(({parts}) => parts?.some(part => label.contains(part))) : -1;
      const hint = plain(el.getAttribute('placeholder') || '', 256);
      const text = [block < 0 && label?.textContent, el.getAttribute('aria-label'), hint, el.getAttribute('title')]
        .map(part => plain(part || '', 4096)).find(usable);
      if (block < 0 && !text) unnamed++;
      const {type} = el, group = type === 'radio' && el.name;
      if (group && !radios.includes(group)) radios.push(group);
      return {node, text: text || (block < 0 ? '[Field]' : plain(label.textContent, 4096)), field: {
        type: type.startsWith('select') ? 'select' : type === 'image' || type === 'hidden' ? 'text' : type,
        label: block < 0 ? null : block,
        hint: usable(hint) && hint !== text ? hint : '',
        options: Array.from(el.options || [], option => plain(option.textContent, 256)).filter(usable).slice(0, 200),
        group: group ? radios.indexOf(group) : null
      }};
    }
    const items = pattern.content.items.map(({node, href}) => {
      const {el, parts} = blocks[node], {kind} = pattern.nodes[node];
      if (kind === 'field') return field(node, el);
      const text = [parts?.map(part => part.nodeType === 3 ? part.data : ' ').join(''), el.value,
                    el.getAttribute('aria-label'), el.textContent].map(part => plain(String(part || ''), 4096)).find(usable);
      const item = {node, text: text || (kind === 'link' ? '[Link]' : '[Button]')};
      if (!text) unnamed++;
      if (href === undefined) return item;
      item.href = '';
      if (kind !== 'link') return item;
      const target = links.get(el) || '';
      if (AuditCopy.publicHTTPS(target)) return {...item, href: target};
      const anchor = /^#./.test(target) && doc.getElementById(target.slice(1));
      const block = anchor ? blocks.findIndex(other => anchor.contains(other.el)) : -1;
      if (block < 1 || block === node) unlinked++;
      return {...item, href: `#block-${block < 1 || block === node ? 0 : block}`};
    });
    const heading = items.find(item => pattern.nodes[item.node].kind === 'h1');
    const lang = doc.documentElement.lang.trim();
    const known = /^[a-z]{2,3}(?:-[a-z]{4})?(?:-(?:[a-z]{2}|\d{3}))?$/i.test(lang);
    const title = plain(doc.title, 256);
    return {
      content: {title: usable(title) ? title : plain(heading?.text || 'Untitled page', 256), lang: known ? lang : 'en', items},
      unnamed, unlinked, language: known
    };
  }

  // The same page again, unmeasured, for the close-up.
  const render = (frame, source, options = {}) => inSteps(options, async work => {
    await work.start('preparing the close-up');
    await populate(await mount(frame), source, work);
    frame.inert = true;
  });

  async function inspect(frame, source, {generated = false, ...options} = {}) {
    if (source.length > largest || (source.length > largest / 3 && new TextEncoder().encode(source).length > largest))
      throw new PageError(generated ? 'The corrected copy is too large to measure.' : `Use HTML up to ${largest / 1024 / 1024} MiB.`);
    return inSteps(options, async work => {
      await work.start('opening the preview');
      const doc = await mount(frame);
      await work.start('reading the page');
      const {left, links} = await populate(doc, source, work);
      // Finding an element by its address is slow on a long page, so do it once.
      const nodes = new Map();
      function node(where) {
        if (!nodes.has(where)) nodes.set(where, find(doc, where));
        return nodes.get(where);
      }
      const report = await observe(frame, doc, left, /color-scheme|light-dark\(/.test(source), work, node), {counts} = report;
      if (!counts.text_runs && !counts.targets && !left.shadow &&
          !report.findings.some(({status, at}) => status === 'UNKNOWN' && at.length))
        throw new PageError(left.scripts
          ? 'No visible text or controls found. Scripts don’t run here, so paste the page’s rendered HTML.'
          : 'No visible text or controls found. Paste the HTML of a page that shows some.');
      let pattern = null, own = null, blueprint = null;
      if (!generated) {
        await work.start('reading its layout');
        const blocks = [];
        pattern = extractBlueprint(doc.defaultView, {fields: true, trace: (i, el, parts) => { blocks[i] = {el, parts}; }});
        if (pattern.content.items.length) {
          own = ownWords(doc, pattern, blocks, links);
          await markKept(doc, report, pattern, blocks, work, node);
        } else pattern = null;
        await work.rest();
        // The saved format has no form fields.
        blueprint = extractBlueprint(doc.defaultView);
        const codes = [left.embeds && 'media', (left.css.size || left.stylesheets) && 'unsupported paint',
                       (left.scripts || left.markup) && 'unsupported structure'].filter(Boolean);
        blueprint.omissions = [...new Set([...blueprint.omissions, ...codes])];
        if (!blueprint.content.items.length) blueprint = null;
      }
      // Nothing in the preview can take focus or a click from here on.
      frame.inert = true;
      return {pattern, own, blueprint, report};
    });
  }

  // Show a scheme in the preview without measuring it.
  const theme = (doc, dark) => themes.get(doc)?.(Boolean(dark));

  return {PageError, limits, largest, inspect, render, find, theme};
})();
