window.AuditFrame = (() => {
  'use strict';

  // The only navigation is to this constant, empty document. The page is then built in it without anything that runs.
  const shell = `<!doctype html><html><head>
    <meta http-equiv="Content-Security-Policy" content="default-src 'none'; base-uri 'none'; form-action 'none'; style-src 'unsafe-inline'">
    <meta http-equiv="X-DNS-Prefetch-Control" content="off">
    <meta name="referrer" content="no-referrer">
  </head><body></body></html>`;
  const HEIGHT = 800;
  // The command line takes these from policy.py and pagecheck.py. test_pagecheck.py compares the two.
  const limits = {text_ratio: 4.5, ui_ratio: 3, large_pt: 18, bold_pt: 14, bold_weight: 700, ink_max: 0.9, target_px: 24, screens: 40};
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
      throw new PageError(`The check failed while ${doing} (${error.name}). The fault is ours. Try again, or run the full audit below.`, true);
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
          reject(new PageError('Your browser didn’t open the preview. An extension may be blocking it. Run the full audit below instead.', true));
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
  // Pictures and frames keep their place and their names, but not their source.
  const tags = words(`a abbr address article aside b bdi bdo big blockquote br button canvas caption center cite code col colgroup
    datalist dd del details dfn dialog div dl dt em fieldset figcaption figure font footer form h1 h2 h3 h4 h5 h6 header
    hgroup hr i iframe img input ins kbd label legend li main mark menu meter nav noscript object ol optgroup option output p
    picture pre progress q rp rt ruby s samp search section select small span strike strong sub summary sup table tbody td
    textarea tfoot th thead time tr track tt u ul var video wbr`);
  const embeds = words('audio embed frame frameset iframe math object');
  const silent = words('base link meta param source template title');
  const attributes = words(`accesskey align autocomplete bgcolor border cellpadding cellspacing checked class color cols colspan
    contenteditable dir disabled draggable face for form headers height hidden id inert kind lang link multiple muted nowrap open placeholder
    popover preserveAspectRatio readonly required role rows rowspan scope selected size span start tabindex text title type valign viewBox width`);
  const buttons = 'input:is([type=button i],[type=submit i],[type=reset i])';
  const properties = words(`all anchor-name anchor-scope animation-duration animation-iteration-count animation-name appearance aspect-ratio backdrop-filter bottom
    caption-side clear clip clip-path color color-scheme contain content content-visibility counter-increment counter-reset
    counter-set cursor direction display field-sizing filter float gap hyphens isolation left letter-spacing line-break
    line-height mask-image mix-blend-mode object-fit object-position opacity order overscroll-behavior overscroll-behavior-x overscroll-behavior-y perspective perspective-origin pointer-events position
    position-anchor position-area right rotate row-gap scale scroll-margin-top scroll-padding-top scroll-snap-type tab-size table-layout top translate unicode-bidi user-select
    vertical-align visibility z-index zoom -webkit-border-horizontal-spacing -webkit-border-vertical-spacing
    -webkit-line-clamp -webkit-text-fill-color -webkit-text-stroke-color -webkit-text-stroke-width -webkit-user-select -webkit-writing-mode`);
  const families = /^(?:(?:-webkit-)?box|align|background|border|break|column|container|flex|font|grid|inset|justify|list-style|margin|offset|outline|overflow|padding|place|text|transform|white-space|word|writing)(?:-|$)/;
  const dimensions = /^(?:min-|max-)?(?:width|height|block-size|inline-size)$/;
  // Left out without a note: these can't change what is measured in a still page. Text under an
  // animation stays unmeasured because its name is kept.
  const irrelevant = /^(?:-webkit-(?:app-region|font-smoothing|highlight|locale|mask|overflow-scrolling|tap-highlight-color|touch-callout|user-)|accent-color|animation|app-region|backface-visibility|baseline-|caret|clip-rule|color-(?:interpolation|rendering)|contain-intrinsic|dominant-baseline|fill|flood|forced-color-adjust|image-rendering|interpolate-size|lighting|marker|mask|math-|orphans|page|paint-order|position-(?:try|visibility)|print-color-adjust|quotes|resize|scroll|shape-rendering|speak|stop-|stroke|timeline|touch-action|transition|user-|vector-effect|view-|widows|will-change)/;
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
    'prefers-contrast': 'no-preference', 'prefers-reduced-motion': 'no-preference',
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

  async function populate(doc, source, work, idCounts) {
    const win = doc.defaultView;
    const template = doc.createElement('template');
    const body = doc.createDocumentFragment(), sheets = [new win.CSSStyleSheet()], roots = new Set(), switches = [];
    // `whole` is false for a section pasted on its own.
    const left = {stylesheets: 0, scripts: 0, embeds: 0, markup: 0, linked: false, shadow: false, fonts: false,
                  css: new Set(), unsure: false, whole: /<(?:!doctype|html|head|title|body)\b/i.test(source)};
    const alternatives = [], radios = new Map();
    let nodes = 0, rules = 0, frames = 0, inBody = false;
    function limit() {
      throw new PageError('This page is too large to measure here. Paste one section, or run the full audit below.');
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
    const placeholderHost = /^https?:\/\/(?:via\.placeholder\.com|placehold\.co|placehold\.it|dummyimage\.com|(?:www\.)?placeholder\.com|loremflickr\.com|picsum\.photos)\b/i;
    function copyAttributes(node, output) {
      for (const {name, value} of node.attributes) {
        if (attributes.has(name) || /^(?:aria|data)-[\w-]+$/.test(name)) output.setAttribute(name, value);
        else if (name === 'value' && node.matches(`${buttons},li,meter,progress`)) output.setAttribute(name, value);
        else if (name === 'name' && node.localName === 'a') output.setAttribute(name, value);
        else if (name === 'name' && node.matches('input[type=radio i]')) {
          if (!radios.has(value)) radios.set(value, `dv-${radios.size}`);
          output.setAttribute(name, radios.get(value));
        } else if (name === 'dv-id') output.id = value;
        else if (name === 'onpaste') output.setAttribute('dv-onpaste', value);
        else if (name === 'onclick') output.setAttribute('dv-onclick', value);
        else if (name === 'popovertarget' || name === 'commandfor' || name === 'command') output.setAttribute('dv-' + name, value);
        else if (name === 'onmousedown' || name === 'onpointerdown' || name === 'ontouchstart') output.setAttribute('dv-' + name, value);
        else if (name === 'onmouseup' || name === 'onpointerup' || name === 'ontouchend' || name === 'ondragstart') output.setAttribute('dv-' + name, '1');
        else if (name === 'alt') alternatives.push([output, value]);
        else if (name === 'style') {
          declarations(node.style);
          output.style.cssText = node.style.cssText;
        } else if (name === 'href' && node.localName === 'a') {
          if (/^\s*javascript\s*:/i.test(value))
            output.setAttribute('dv-dead-href', samplePage.scriptEffect(value.trim()) === 'unknown' ? 'javascript-action' : 'javascript');
          else if (value.trim() === '#') output.setAttribute('dv-dead-href', 'hash');
          if (placeholderHost.test(value.trim())) output.setAttribute('dv-placeholder-url', '1');
          // Only a link within the page keeps its destination. A bare '#' would lead to *this* page.
          output.setAttribute('href', `about:srcdoc${local && /^\s*#/.test(value) ? value.trim() : '#'}`);
        } else if (name === 'src' && node.localName === 'img') {
          if (placeholderHost.test(value.trim())) output.setAttribute('dv-placeholder-url', '1');
        }
      }
      if (output.localName === 'button') {
        if (node.type !== 'button') output.setAttribute('dv-button-type', node.type);
        output.type = 'button';
      }
      // Browsers write the state of form controls to disk: the names of radio buttons and the value of the chosen
      // option. So groups only get numbers, and no option has its own value.
      if (output.localName === 'option') output.value = '-';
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
          if (samplePage.scriptType.test((node.getAttribute('type') || '').trim())) left.scripts++;
          place(target);
        } else if (tag === 'style') {
          await stylesheet(node);
          place(target);
        } else if (silent.has(tag)) {
          if (node.matches('link[rel~=stylesheet i]:not([disabled])')) left.stylesheets++;
          if (node.matches('meta[name=color-scheme i]')) scheme(node.content);
          // Neither does anything here, but one says how a phone would show the page and the other when it would leave.
          const timed = node.matches('meta[http-equiv=refresh i]');
          if ((timed || node.matches('meta[name=viewport i]')) && !node.closest('noscript')) {
            const output = doc.head.appendChild(doc.createElement('meta'));
            output.name = timed ? 'dv-refresh' : 'viewport';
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
          if (embeds.has(tag)) left.embeds++;
          if (tag === 'iframe' && ++frames > 100) limit();
          if (tag === 'svg') {
            const output = doc.createElementNS(node.namespaceURI, tag);
            copyAttributes(node, output);
            // The drawing is left out. What could name it stays, unseen.
            for (const part of node.querySelectorAll('*')) {
              const text = Array.from(part.childNodes, child => child.nodeType === 3 ? child.data : '').join('');
              if (part.matches('script,style,iframe,object,embed') || (!/\S/.test(text) && !part.matches('[aria-label],[aria-labelledby],[title]'))) continue;
              if (++nodes > 20000) limit();
              const named = output.appendChild(doc.createElementNS(part.namespaceURI, part.localName));
              copyAttributes(part, named);
              named.textContent = text;
              named.setAttribute('fill', 'none');
            }
            target.appendChild(output);
          } else if (node.namespaceURI === 'http://www.w3.org/1999/xhtml' &&
                     (tags.has(tag) || /^[a-z][a-z0-9]*-[a-z0-9-]*$/.test(tag))) {
            const output = doc.createElement(tag);
            copyAttributes(node, output);
            await copy(node, output, depth + 1);
            target.appendChild(output);
          } else {
            if (!embeds.has(tag)) left.markup++;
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
    // With a base address, even #part leads to another page.
    const local = !template.content.querySelector('base[href]');
    // Count even the IDs of omitted elements, before renaming fields. Never expose them in the report.
    if (idCounts) samplePage.countIds(template.content.querySelectorAll('[id]'), idCounts);
    // A field called "children" would replace its form's own property of that name, so hide the name until it is copied.
    for (const field of template.content.querySelectorAll('button,fieldset,img,input,object,output,select,textarea')) {
      if (field.localName === 'object' && field.id in doc) field.removeAttribute('id');
      if (field.id in win.HTMLFormElement.prototype) {
        field.setAttribute('dv-id', field.id);
        field.removeAttribute('id');
      }
      if (field.hasAttribute('name')) field.setAttribute('name', `dv-${field.getAttribute('name')}`);
    }
    sheets[0].replaceSync(steady);
    await copy(template.content, body, 0);
    await work.rest();
    doc.adoptedStyleSheets = sheets;
    doc.body.appendChild(body);
    // Chrome shows the words in place of a missing picture, but not if they come later.
    for (const [picture, words] of alternatives) picture.setAttribute('alt', words);
    doc.title = Array.from(template.content.querySelectorAll('title')).find(node => !node.closest('svg'))?.textContent || '';
    switches.push(night => doc.documentElement.style.setProperty('--dv-scheme', night ? 'dark' : 'light'));
    themes.set(doc, night => { for (const change of switches) change(night); });
    themes.get(doc)(false);
    return left;
  }

  // A layout read flushes both viewport and container queries. No scripts,
  // downloadable fonts, images, transitions or animations are admitted.
  async function viewport(frame, doc, width, height = HEIGHT) {
    const win = doc.defaultView, late = performance.now() + 1000;
    frame.style.width = `${width}px`;
    frame.style.height = `${height}px`;
    // Safari resizes the page inside only when it draws the next frame.
    while ((win.innerWidth !== width || win.innerHeight !== height) && performance.now() < late)
      await new Promise(resolve => setTimeout(resolve, 20));
    const rect = frame.getBoundingClientRect();
    if (!frame.isConnected || frame.contentDocument !== doc || !frame.checkVisibility({checkOpacity: true,
      checkVisibilityCSS: true, contentVisibilityAuto: true}) || !rect.width || !rect.height ||
      win.innerWidth !== width || win.innerHeight !== height || !doc.scrollingElement?.clientWidth)
      throw new PageError(`The preview couldn’t be set to ${width} px wide. Keep this page open in front of you and try again.`, true);
    return doc.scrollingElement;
  }

  // The page's own fields can hide its elements' properties, so take them from the prototype.
  const nodesOf = Object.getOwnPropertyDescriptor(Node.prototype, 'childNodes').get;
  function find(doc, where) {
    const [path, child] = where.split(' [childNodes['), el = doc.querySelector(path);
    return child ? nodesOf.call(el)[parseInt(child, 10)] : el;
  }

  // The command line's passes: every screen in each colour scheme, then the page at 320 px.
  async function screens(win, work, theme = '', idCounts) {
    const found = [], total = Math.ceil((win.document.scrollingElement.scrollHeight - 100) / (HEIGHT - 100));
    for (let more = true; more;) {
      const now = found.length + 1;
      await work.start(`measuring ${theme}screen ${now} of ${Math.max(now, Math.min(total, limits.screens))}`);
      found.push(samplePage(win, {floor: limits.target_px, captions: !theme, idCounts}));
      more = samplePage(win, {advance: true});
      if (!more || found.length < limits.screens) continue;
      found.at(-1).missing.push(['document', 'length']);
      more = false;
    }
    win.scrollTo({top: 0, behavior: 'instant'});
    return found;
  }
  async function measure(frame, doc, left, dark, work, idCounts) {
    const win = doc.defaultView, change = themes.get(doc), unstyled = left.stylesheets > 0 || left.unsure;
    await work.start('laying out the page');
    await viewport(frame, doc, 1280);
    const light = await screens(win, work, '', idCounts);
    await work.start('checking increased text spacing');
    const spacing = samplePage(win, {spacing: true});
    await work.start('checking 200% text size');
    const zoom = samplePage(win, {zoom: true});
    await work.start('measuring it at 320 px wide');
    await viewport(frame, doc, 320);
    const reflow = samplePage(win, {reflow: true});
    await work.start('measuring landscape orientation at 568 × 320');
    await viewport(frame, doc, 568, 320);
    const orientation = samplePage(win, {reflow: true});
    await viewport(frame, doc, 1280);
    // What this copy of the page lacks leaves the same questions open as it does there.
    for (const [code, lost] of Object.entries({scripts: left.scripts, styles: unstyled, resources: left.linked,
                                               shadow: left.shadow, fonts: left.fonts}))
      if (lost) light[0].missing.push(['document', code]);
    let night = null;
    if (dark) {
      await work.start('looking at its dark theme');
      change(true);
      night = await screens(win, work, 'dark ');
      change(false);
    }
    return judgePage({light, dark: night, reflow, orientation, spacing, zoom, whole: left.whole}, limits);
  }

  const spaced = text => (text || '').replace(/\s+/g, ' ').trim();
  // The sampler gives only the start of long words. Find up to 300 letters of them, so that the list can show the rest.
  function restore(node, words) {
    const start = words.slice(1, -2), texts = [];
    if (node.nodeType === Node.TEXT_NODE) texts.push(node.data);
    else {
      const walker = node.ownerDocument.createTreeWalker(node, NodeFilter.SHOW_TEXT);
      while (texts.length < 100 && walker.nextNode()) texts.push(walker.currentNode.data);
      texts.splice(0, texts.length, texts.join(' '), node.labels?.[0]?.textContent,
        ...['value', 'aria-label', 'alt', 'placeholder', 'title'].map(name => node.getAttribute(name)));
    }
    const found = texts.map(spaced).find(text => text.startsWith(start));
    return found ? `“${AuditFindings.cut(found, 300)}”` : words;
  }

  // Name every place that a finding points to: by its words, or else by its tag and what it is in. Say in which language.
  async function label({findings}, win, work) {
    await work.start('naming what was found');
    const places = ({where, places = [where]}) => places.filter(place => /^html./.test(place));
    const wanted = [...new Set(findings.flatMap(places))], names = new Map();
    for (let i = 0; i < wanted.length; i += 50) {
      if (work.due()) await work.rest();
      const some = wanted.slice(i, i + 50);
      for (const [n, name] of samplePage(win, {names: some}).entries()) {
        const [, tag, words] = /^(.*?)(?: (“.*))?$/s.exec(name), node = words && find(win.document, some[n]);
        names.set(some[n], {tag, words: words?.endsWith('…”') ? restore(node, words) : words,
                            lang: words && (node.nodeType === Node.TEXT_NODE ? node.parentElement : node).closest('[lang]')?.lang});
      }
    }
    for (const finding of findings) finding.at = places(finding).map(where => {
      const {tag, words, lang} = names.get(where);
      return 'overflow_px' in finding || !words ? {where, label: tag} : {where, label: words, lang};
    });
  }

  // The same page again, unmeasured, for the close-up.
  const render = (frame, source, options = {}) => inSteps(options, async work => {
    await work.start('preparing the close-up');
    await populate(await mount(frame), source, work);
    frame.inert = true;
  });

  async function inspect(frame, source, options = {}) {
    if (source.length > largest || (source.length > largest / 3 && new TextEncoder().encode(source).length > largest))
      throw new PageError(`Use HTML up to ${largest / 1024 / 1024} MiB.`);
    return inSteps(options, async work => {
      await work.start('opening the preview');
      const doc = await mount(frame), win = doc.defaultView;
      await work.start('reading the page');
      const idCounts = new Map();
      const left = await populate(doc, source, work, idCounts);
      const report = await measure(frame, doc, left, /color-scheme|light-dark\(/.test(source), work, idCounts);
      await label(report, win, work);
      if (!report.observations.text_runs.length && !report.observations.targets.length && !left.shadow &&
          !report.findings.some(({status, disposition, at}) => (status === 'UNKNOWN' || disposition === 'exempt') && at.length))
        throw new PageError(left.scripts
          ? 'No visible text or controls found. Scripts don’t run here, so use the page’s rendered HTML.'
          : 'No visible text or controls found. Use the HTML of a page that shows some.');
      // Nothing in the preview can take focus or a click from here on.
      frame.inert = true;
      return {...report, left, title: spaced(doc.title)};
    });
  }

  // Show a scheme in the preview without measuring it.
  const theme = (doc, dark) => themes.get(doc)?.(Boolean(dark));

  return {PageError, limits, largest, inspect, render, find, theme};
})();
