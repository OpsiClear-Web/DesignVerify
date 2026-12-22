window.AuditCopy = (() => {
  'use strict';

  // Source-over in sRGB. Keep fractional channels through every layer, including the ink.
  function over(hex, back) {
    if (typeof hex !== 'string' || !/^#[0-9a-f]{6}(?:[0-9a-f]{2})?$/i.test(hex)) return null;
    const alpha = hex.length === 9 ? parseInt(hex.slice(7), 16) : 255;
    if (!back && alpha !== 255) return null;
    const rgb = parseInt(hex.slice(1, 7), 16);
    const channels = [rgb >> 16, (rgb >> 8) & 255, rgb & 255];
    if (alpha !== 255) {
      for (let i = 0; i < 3; i++) channels[i] = back[i] + (channels[i] - back[i]) * alpha / 255;
    }
    return channels;
  }

  function linear(byte) {
    const c = byte / 255;
    return c <= .04045 ? c / 12.92 : ((c + .055) / 1.055) ** 2.4;
  }
  const luminance = ([r, g, b]) => .2126 * linear(r) + .7152 * linear(g) + .0722 * linear(b);

  function contrast(foreground, layers) {
    if (!Array.isArray(layers) || !layers.length) return null;
    let back = null;
    for (const layer of layers) {
      back = over(layer, back);
      if (!back) return null;
    }
    const front = over(foreground, back);
    if (!front) return null;
    const a = luminance(front), b = luminance(back);
    return (Math.max(a, b) + .05) / (Math.min(a, b) + .05);
  }

  const omissions = ['media', 'fields', 'unsupported paint', 'limit', 'offscreen', 'unsupported structure'];
  const fonts = {sans: 'system-ui, sans-serif', serif: 'ui-serif, serif', mono: 'ui-monospace, monospace'};
  const heading = kind => kind === 'h1' || kind === 'h2' || kind === 'h3';
  const link = kind => kind === 'link' || kind === 'action';
  const inputs = ['text', 'search', 'email', 'tel', 'url', 'password', 'number', 'date', 'datetime-local', 'month',
                  'week', 'time', 'range', 'color', 'file', 'checkbox', 'radio'];
  const ticks = type => type === 'checkbox' || type === 'radio';
  const number = (n, min = 0, max = 1e7) => typeof n === 'number' && n >= min && n <= max;
  const paint = c => c === null || (typeof c === 'string' && /^#[0-9a-f]{6}$/i.test(c));

  function check(ok, message) {
    if (!ok) throw new Error(message);
  }

  function record(value, keys, where) {
    check(value && typeof value === 'object' && !Array.isArray(value) && Object.keys(value).length === keys.length &&
      keys.every(key => Object.hasOwn(value, key)), `Missing or unexpected fields in ${where}.`);
  }

  function validateStyles(styles) {
    check(Array.isArray(styles) && styles.length >= 1 && styles.length <= 128, 'Use 1 to 128 distinct styles.');
    const seen = new Set();
    for (const [i, style] of styles.entries()) {
      record(style, ['paper', 'ink', 'font', 'size', 'weight', 'leading', 'align', 'padding', 'gap', 'radius'], `style ${i}`);
      const {paper, ink, font, size, weight, leading, align, padding, gap, radius} = style;
      check(paint(paper) && paint(ink) && typeof font === 'string' && Object.hasOwn(fonts, font) &&
        number(size, 0, 4096) && size > 0 && number(weight, 1, 1000) && (leading === null || number(leading, 0, 256)) &&
        ['start', 'center', 'end'].includes(align) && Array.isArray(padding) && padding.length === 4 &&
        padding.every(p => number(p)) && number(gap) && number(radius), `Invalid paint, type or spacing in style ${i}.`);
      const key = JSON.stringify([paper?.toLowerCase(), ink?.toLowerCase(), font, size, weight, leading, align, padding, gap, radius]);
      check(!seen.has(key), `Style ${i} duplicates an existing style.`);
      seen.add(key);
    }
  }

  // Syntax only: no DNS lookup. Reject credentials, IP literals (including alternate
  // numeric spellings), private suffixes and addresses the browser would reinterpret.
  function publicHTTPS(value) {
    const url = /^https:\/\/([a-z0-9.-]+)(?::([1-9]\d{0,4}))?(?:[/?#][a-z0-9._~:/?#\[\]@!$&'()*+,;=%-]*)?$/i.exec(value);
    if (!url || url[1].length > 253 || Number(url[2]) > 65535) return false;
    const host = url[1].toLowerCase(), labels = host.split('.');
    if (labels.length < 2 || !/^(?:[a-z]{2,}|xn--[a-z0-9-]+)$/.test(labels.at(-1)) ||
        /\.(?:localhost|local|localdomain|internal|lan|home|corp|intranet|arpa|onion|invalid|test|example)$/.test(host) ||
        !labels.every(label => /^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$/.test(label))) return false;
    try {
      return new URL(value).hostname === host && !/[\x00-\x1f\x7f-\x9f\\]/.test(decodeURIComponent(value));
    } catch {
      return false;
    }
  }

  function textLength(text, limit, editable, where) {
    if (editable && text === '') return 0;
    const message = `Enter plain text for ${where} (up to ${limit} characters).`;
    check(typeof text === 'string' && text.length <= 2 * limit && /[\p{L}\p{N}\p{P}\p{S}]/u.test(text) &&
      !/[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\u202a-\u202e\ud800-\udfff]/u.test(text), message);
    let length = text.length;
    if (/[\ud800-\udbff]/.test(text)) for (const c of text) if (c.length === 2) length--;
    check(length <= limit, message);
    return length;
  }

  // `label` names the block that labels this field, or null when its own text must.
  function validateField(field, i, nodes) {
    record(field, ['type', 'label', 'hint', 'options', 'group'], `field ${i}`);
    const {type, label, hint, options, group} = field;
    check([...inputs, 'select', 'textarea'].includes(type) && (group === null || Number.isInteger(group)) &&
      (label === null || (Number.isInteger(label) && !['group', 'field', undefined].includes(nodes[label]?.kind))) &&
      Array.isArray(options) && options.length <= 200, `Invalid form field in block ${i}.`);
    for (const text of [hint, ...options]) textLength(text, 256, true, `the field in block ${i}`);
  }

  function validateContent({content, nodes}, leaves, editable) {
    record(content, ['title', 'lang', 'items'], 'content');
    textLength(content.title, 256, editable, 'the page title');
    check(typeof content.lang === 'string' && /^[a-z]{2,3}(?:-[a-z]{4})?(?:-(?:[a-z]{2}|\d{3}))?$/i.test(content.lang),
      'Use a language code such as en or zh-Hant-TW.');
    check(Array.isArray(content.items) && content.items.length === leaves.length, 'Provide one item per non-group block.');
    const targets = new Set();
    let total = 0;
    for (const [index, i] of leaves.entries()) {
      const item = content.items[index], isLink = link(nodes[i].kind), isField = nodes[i].kind === 'field';
      record(item, ['node', 'text', ...(isLink ? ['href'] : isField ? ['field'] : [])], `content for block ${i}`);
      if (isField) validateField(item.field, i, nodes);
      check(item.node === i, `Expected content for block ${i} in block order.`);
      total += textLength(item.text, 4096, editable, `block ${i}`);
      check(total <= 262144, 'Combined block text exceeds 262144 characters.');
      // An action without a destination stays a button.
      if (!isLink || (item.href === '' && (editable || nodes[i].kind === 'action'))) continue;
      const href = item.href;
      if (typeof href === 'string' && href.length <= 2048) {
        const fragment = /^#block-(0|[1-9]\d{0,2})$/.exec(href);
        if (fragment && Number(fragment[1]) < nodes.length && Number(fragment[1]) !== i) {
          targets.add(Number(fragment[1]));
          continue;
        }
        if (publicHTTPS(href)) continue;
      }
      throw new Error(`Give block ${i} a public HTTPS link or #block-N for another block (up to 2048 characters).`);
    }
    return targets;
  }

  function validate(pattern, editable) {
    record(pattern, ['version', 'viewport', 'omissions', 'styles', 'nodes', 'content'], 'the blueprint');
    const {viewport, styles, nodes, omissions: reasons} = pattern;
    check(pattern.version === 1 && Array.isArray(viewport) && viewport.length === 2 && viewport[0] === 1280 && viewport[1] === 800,
      'Use a version 1 blueprint with a 1280 × 800 viewport.');
    check(Array.isArray(reasons) && reasons.length <= omissions.length && reasons.every(r => omissions.includes(r)) &&
      new Set(reasons).size === reasons.length, 'Use unique, supported omission codes.');
    validateStyles(styles);
    check(Array.isArray(nodes) && nodes.length >= 2 && nodes.length <= 128, 'Use a root with content and at most 128 blocks.');
    const children = [], open = [], leaves = [];
    for (const [i, node] of nodes.entries()) {
      record(node, ['parent', 'kind', 'layout', 'style', 'box'], `block ${i}`);
      const {parent, kind, layout, style, box} = node;
      check((kind === 'group' || kind === 'p' || kind === 'field' || heading(kind) || link(kind)) &&
        (layout === 'stack' || (kind === 'group' && (layout === 'row' || layout === 'grid'))) &&
        Number.isInteger(style) && style >= 0 && style < styles.length && Array.isArray(box) && box.length === 4 &&
        number(box[0], -1e7) && number(box[1], -1e7) && number(box[2]) && box[2] > 0 && number(box[3]) && box[3] > 0,
        `Invalid kind, layout, style index or box for block ${i}.`);
      children.push([]);
      if (!i) check(parent === null && kind === 'group', 'Block 0 must be the root group.');
      else {
        // Preorder only: later siblings cannot reopen an earlier subtree.
        while (open.length && open.at(-1) !== parent) open.pop();
        check(open.length && open.length < 12, `Block ${i} must belong to an open group within 12 levels.`);
        children[parent].push(i);
      }
      if (kind === 'group') open.push(i);
      else leaves.push(i);
    }
    check(nodes.every((node, i) => node.kind !== 'group' || children[i].length), 'Each group needs content.');
    return {children, targets: validateContent(pattern, leaves, editable)};
  }

  // Compare decimal values, not spelling (e.g. 1.0 and 1), before accepting a
  // token that JSON.parse could silently round to a different size or index.
  function decimal(token) {
    const [mantissa, exponent = 0] = token.toLowerCase().split('e');
    const [whole, fraction = ''] = mantissa.split('.');
    const digits = (whole + fraction).replace(/^-?0*/, '');
    return digits ? `${digits.replace(/0+$/, '')}e${Number(exponent) + digits.length - fraction.length}` : '0';
  }

  function parse(text) {
    const limit = 1024 * 1024;
    check(typeof text === 'string' && text.length <= limit && (text.length <= limit / 3 || new TextEncoder().encode(text).length <= limit),
      'Use a UTF-8 JSON blueprint up to 1 MiB.');
    let pattern;
    try {
      pattern = JSON.parse(text);
    } catch {
      throw new Error('Use valid JSON from a DesignVerify blueprint.');
    }
    validate(pattern, true);
    // JSON.parse discards earlier duplicate fields. Scan the valid JSON tokens,
    // skipping string contents and comparing decoded names (including escapes).
    const objects = [];
    let field;
    for (const [token, name, colon] of text.matchAll(/("(?:[^"\\]|\\.)*")\s*(:?)|-?\d[\d.eE+-]*|[{}]/g)) {
      if (token === '{') {
        check(objects.length < 3, 'Unexpected object depth in the blueprint.');
        objects.push(new Set());
      } else if (token === '}') objects.pop();
      else if (colon) {
        field = JSON.parse(name);
        check(!objects.at(-1).has(field), 'Use unique JSON keys in the blueprint.');
        objects.at(-1).add(field);
      } else if (!name) {
        const printed = String(Number(token));
        check(token.length <= 64 && (printed === token || decimal(token) === decimal(printed)) &&
          (!['node', 'parent', 'style', 'version'].includes(field) || !/[.eE]/.test(token)),
          'Use representable numbers and integer block and style indices.');
      }
    }
    return pattern;
  }

  const clamp = (n, min, max) => Math.min(max, Math.max(min, n));
  const rounded = n => Number(n.toFixed(5));
  const rem = px => `${rounded(px / 16)}rem`;
  const entities = {'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'};
  const escape = text => text.replace(/[&<>"']/g, c => entities[c]);

  function median(values) {
    values.sort((a, b) => a - b);
    const middle = Math.floor(values.length / 2);
    return values.length % 2 ? values[middle] : (values[middle - 1] + values[middle]) / 2;
  }

  function typePlan({nodes, styles}, note) {
    const outline = [], prose = [];
    const roles = nodes.map(({kind, style}, i) => {
      const size = styles[style].size;
      if (heading(kind)) {
        while (outline.length && outline.at(-1) >= kind) outline.pop();
        outline.push(kind);
        const level = `h${outline.length}`;
        if (level !== kind) note('Closed a gap in the heading outline', i);
        return {kind: level, size};
      }
      const body = clamp(size, 16, 48);
      if (kind === 'p') prose.push(body);
      return {kind, size: body};
    });
    let reference = prose.length ? median(prose) : 16;
    for (const [level, ceiling] of [['h3', 64], ['h2', 80], ['h1', 96]]) {
      const floor = reference * 1.125;
      for (const role of roles) if (role.kind === level) {
        role.size = clamp(role.size, floor, ceiling);
        reference = Math.max(reference, role.size);
      }
    }
    return roles;
  }

  function groupRules(i, nodes, children, gap, css, note) {
    const {box: [x, y, width, height], parent, layout} = nodes[i], siblings = children[i];
    if (!i || nodes[parent].layout === 'stack') {
      const [left, , span] = i ? nodes[parent].box : [0, 0, 1280];
      const inset = x - left;
      if (width >= 160 && width < 1280 && inset >= 8 && Math.abs(span - width - 2 * inset) <= 2) {
        css.push(`inline-size: min(100%, ${rem(width)})`, 'margin-inline: auto');
        note('Kept the measured centred width as a responsive maximum', i);
      }
    }
    if (layout === 'grid') {
      const rows = new Map(), widths = [];
      for (const j of siblings) {
        const top = Math.round(nodes[j].box[1]);
        rows.set(top, (rows.get(top) || 0) + 1);
        widths.push(nodes[j].box[2]);
      }
      const columns = Math.max(...rows.values());
      if (columns > 1) {
        const floor = clamp(.9 * median(widths), 128, 256);
        css.push(`--track: max(${rem(floor)}, (100% - ${rem(gap * (columns - 1))}) / ${columns})`);
        note('Estimated the column count from aligned items; narrow grids can reflow', i);
      }
    } else if (siblings.length > 1) {
      const first = nodes[siblings[0]].box, last = nodes[siblings.at(-1)].box;
      if (layout === 'row' && last[0] - first[0] - first[2] > gap && last[0] + last[2] - first[0] > .9 * width)
        css.push('justify-content: space-between');
      if (!i && layout === 'stack' && height <= 800 && last[1] + last[3] - first[1] > .85 * height && first[1] >= y)
        css.push(`min-block-size: min(100vh, ${rem(height)})`, 'align-content: space-between');
    }
  }

  function spansGrid(i, nodes, children) {
    const {parent, box: [x, y, width, height]} = nodes[i], siblings = children[parent];
    return nodes[parent].layout === 'grid' && siblings.length >= 3 && siblings[0] === i && siblings.every(j => {
      const [left, top, span] = nodes[j].box;
      return j === i || (top >= y + height - 1 && left >= x - 1 && left + span <= x + width + 1);
    });
  }

  function blockRules(i, style, {kind, size}, parent, floor, css, note) {
    const paper = style.paper ?? parent.paper;
    let ink = style.ink ?? parent.ink;
    if (!style.paper || !style.ink) note('Used inherited paint or a white canvas and black ink where paint was missing', i);
    if (contrast(ink, [paper]) < floor) {
      ink = contrast('#000000', [paper]) > contrast('#ffffff', [paper]) ? '#000000' : '#ffffff';
      note(`Changed low-contrast ink to ${ink} for the ${floor}:1 minimum`, i);
    }
    const weight = Math.max(300, style.weight);
    const leading = clamp(style.leading ?? (heading(kind) ? 1.25 : 1.5), heading(kind) ? 1.2 : 1.25, 2);
    if (weight !== style.weight || leading !== style.leading) note('Set readable line spacing and a minimum weight of 300', i);
    if (size !== style.size) note('Adjusted type size for legibility and heading hierarchy', i);
    const fontSize = size > 32 ? `min(${rem(size)}, 2rem + ${rounded((size - 32) / 12.8)}vw)` : rem(size);
    const pad = style.padding.map(p => clamp(p, link(kind) ? 4 : 0, 64));
    const vertical = Math.min(pad[0], pad[2]), horizontal = Math.min(pad[1], pad[3]);
    // Keep the text rectangle on its own paper, even when side padding shrinks.
    const radius = Math.min(64, i && paper !== parent.paper ? vertical + horizontal : Infinity, style.radius);
    const corner = i && paper !== parent.paper && radius > vertical ? `min(${rem(radius)}, ${rem(vertical)} + var(--room))` : rem(radius);
    if (radius !== style.radius || style.gap > 64 || pad.some((n, j) => n !== style.padding[j]))
      note('Bounded spacing and corners to protect the text background and link focus', i);
    css.push(`color: ${ink}`, `font: ${rounded(weight)} ${fontSize}/${rounded(leading)} ${fonts[style.font]}`,
      `text-align: ${style.align}`, `padding: ${pad.map((p, j) => j % 2 ? `min(${rem(p)}, var(--room))` : rem(p)).join(' ')}`,
      `border-radius: ${corner}`);
    // The root paints on the whole canvas, so its first line stays on its paper.
    if (style.paper && i) css.push(`background-color: ${paper}`);
    return {paper, ink};
  }

  // The label sits on the parent's paper; the control keeps its own.
  function fieldRules(i, style, size, type, parent, width, css, note) {
    const paper = style.paper ?? parent.paper;
    let ink = style.ink ?? parent.ink;
    if (contrast(ink, [paper]) < 4.5) ink = contrast('#000000', [paper]) > contrast('#ffffff', [paper]) ? '#000000' : '#ffffff';
    css.push(`color: ${parent.ink}`, `font: 400 ${rem(size)}/1.5 ${fonts[style.font]}`);
    if (!ticks(type)) css.push(`inline-size: min(100%, ${rem(clamp(width, 176, 1280))})`);
    note('Gave form fields a visible label, an edge of at least 3:1 and room of at least 44 CSS px', i);
    return `#field-${i} { color: ${ink}; background-color: ${paper}; border-color: ${parent.ink}; }`;
  }

  function fieldHTML(i, {text, field: {type, label, hint, options, group}}, nodes) {
    let attrs = `id="field-${i}"`;
    if (label !== null && nodes[label].kind !== 'p') attrs += ` aria-labelledby="block-${label}"`;
    if (hint) attrs += ` placeholder="${escape(hint)}"`;
    const own = label === null ? `<label for="field-${i}">${escape(text)}</label>` : '';
    if (type === 'select') return `${own}<select ${attrs}>${options.map(option => `<option>${escape(option)}</option>`).join('')}</select>`;
    if (type === 'textarea') return `${own}<textarea ${attrs} rows="3"></textarea>`;
    if (group !== null) attrs += ` name="group-${group}"`;
    const input = `<input ${attrs} type="${type}">`;
    return ticks(type) ? input + own : own + input;
  }

  const layout = `body { margin: 0; overflow-wrap: anywhere; --room: max(0px, min(8vw, 50% - 5rem)); }
main, main * { box-sizing: border-box; margin: 0; min-inline-size: 0; max-inline-size: 100%; }
main { margin-inline: auto; max-inline-size: 80rem; }
.stack { display: grid; grid-template-columns: minmax(0, 1fr); align-content: start; }
.row { display: flex; align-items: center; flex-wrap: wrap; }
.row > :is(div, section) { flex: 1 1 14rem; }
.grid { display: grid; --track: 16rem; grid-template-columns: repeat(auto-fit, minmax(min(100%, var(--track)), 1fr)); }
p { max-inline-size: min(100%, 72ch); }
.field { display: grid; gap: .25rem; }
.row > :is(.field, .tick) { flex: 0 1 auto; }
.field > :is(input, select, textarea) { inline-size: 100%; min-block-size: 44px; padding: .5rem; font: inherit; border: 1px solid; border-radius: 2px; }
.field > ::placeholder { color: inherit; opacity: 1; }
.tick { display: flex; align-items: center; gap: .5rem; min-block-size: 44px; }
.tick > input { flex: none; inline-size: 24px; min-block-size: 24px; }
a, button { display: flex; align-items: center; justify-content: center; inline-size: fit-content;
    min-inline-size: 44px; min-block-size: 44px; }
button { background: none; border: 1px solid; cursor: pointer; }
a { text-decoration: underline; text-underline-offset: .15em; }
a:hover, a:focus-visible { text-decoration-thickness: .15em; }
:target { outline: 2px solid currentColor; outline-offset: 2px; }
:is(a, button, input, select, textarea):focus-visible { outline: 3px solid currentColor; outline-offset: -3px; }`;

  function compose(pattern) {
    const {children, targets} = validate(pattern, false);
    const {nodes, styles, content} = pattern;
    const changes = new Map();
    function note(message, i) {
      if (!changes.has(message)) changes.set(message, []);
      changes.get(message).push(i);
    }
    const roles = typePlan(pattern, note), rules = [], blocks = [];
    // One block can label several fields; its `for` names just the first.
    const labelled = new Map();
    for (const {node, field} of content.items)
      if (field && field.label !== null && !labelled.has(field.label)) labelled.set(field.label, node);
    let itemIndex = 0;
    function visit(i, parent, indent) {
      const node = nodes[i], {kind} = roles[i], style = styles[node.style], css = [];
      if (kind === 'field') {
        const item = content.items[itemIndex++], {type} = item.field;
        const control = fieldRules(i, style, roles[i].size, type, parent, node.box[2], css, note);
        const focus = targets.has(i) ? ' tabindex="-1"' : '';
        blocks.push(`${indent}<div id="block-${i}"${focus} class="${ticks(type) ? 'tick' : 'field'}">${fieldHTML(i, item, nodes)}</div>`);
        rules[i] = `#block-${i} { ${css.join('; ')}; }\n${control}`;
        return parent;
      }
      // A status dot keeps its colour at 3:1. Losing it could lose its meaning.
      const symbol = kind === 'p' && !/[\p{L}\p{N}]/u.test(content.items[itemIndex].text);
      const paint = blockRules(i, style, roles[i], parent, symbol ? 3 : 4.5, css, note);
      let attrs = `id="block-${i}"`;
      if (targets.has(i) && !link(kind)) attrs += ' tabindex="-1"';
      if (kind === 'group') {
        // Keep a field clear of its label and its neighbours.
        const gap = Math.max(children[i].some(j => nodes[j].kind === 'field') ? 8 : 0, Math.min(64, style.gap));
        css.push(`gap: ${rem(gap)}`);
        groupRules(i, nodes, children, gap, css, note);
        const label = children[i].find(j => heading(roles[j].kind));
        const tag = !i ? 'main' : label !== undefined ? 'section' : 'div';
        if (label !== undefined) attrs += ` aria-labelledby="block-${label}"`;
        blocks.push(`${indent}<${tag} ${attrs} class="${node.layout}">`);
        for (const child of children[i]) visit(child, paint, indent + '  ');
        blocks.push(`${indent}</${tag}>`);
      } else {
        const item = content.items[itemIndex++];
        const names = kind === 'p' && labelled.has(i);
        const tag = item.href ? 'a' : link(kind) ? 'button' : names ? 'label' : kind;
        if (names) attrs += ` for="field-${labelled.get(i)}"`;
        if (heading(kind) && spansGrid(i, nodes, children)) {
          css.push('grid-column: 1 / -1');
          note('Kept a full-width heading above the grid', i);
        }
        if (link(kind)) {
          attrs += item.href ? ` href="${escape(item.href)}"` : ' type="button"';
          note('Underlined links, added visible focus and made every link and button at least 44 × 44 CSS px', i);
        }
        blocks.push(`${indent}<${tag} ${attrs}>${escape(item.text)}</${tag}>`);
      }
      rules[i] = `#block-${i} { ${css.join('; ')}; }`;
      return paint;
    }

    const canvas = visit(0, {paper: '#ffffff', ink: '#000000'}, '  ');
    const notes = ['Replaced fixed boxes with flowing groups, shrinkable padding and relative type sizes.'];
    if (!styles[nodes[0].style].padding.some(Boolean)) {
      rules.push('body { padding: min(.5rem, var(--room)); }');
      note('Added an outer inset to the unpadded page', 0);
    }
    for (const [message, ids] of changes) {
      const more = ids.length > 6 ? ` and ${ids.length - 6} more` : '';
      notes.push(`${message} (block${ids.length > 1 ? 's' : ''} ${ids.slice(0, 6).join(', ')}${more}).`);
    }
    const html = `<!doctype html>
<html lang="${escape(content.lang)}" dir="auto">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="referrer" content="no-referrer">
<meta http-equiv="x-dns-prefetch-control" content="off">
<title>${escape(content.title)}</title>
<style>
html { background-color: ${canvas.paper}; }
${layout}
${rules.join('\n')}
</style>
</head>
<body>
${blocks.join('\n')}
</body>
</html>
`;
    return {html, notes};
  }

  return {contrast, publicHTTPS, parse, compose};
})();
