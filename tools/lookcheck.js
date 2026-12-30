// Which looks does a rendered page have, and does it break the rules that belong to them?
//
// `sampleLook` reads one rendered state. It changes nothing and returns geometry, paint and counts, never text,
// form values, URLs, IDs or class names. `judgeLook` is arithmetic on those facts, so it can be repeated without a
// browser. Load colour.js, pagecheck.js and then this file, as scripts or in an isolated world, and call
// `judgeLook(sampleLook(globalThis), {claims: ['glass']})`.
//
// The research behind the limits counted pixels in screenshots. This reads computed styles and repaints the page on
// a grid of 4 px cells. So fills and borders are measured; the areas of text, icons, gradients and shadows are
// estimates; and nothing inside a picture, canvas or frame is read. In return it sees the whole page without
// scrolling, isn't misled by the coloured fringes of smoothed text, and knows which colours can change behind a layer.

function sampleLook(win, {elements = 10000, screens = 24} = {}) {
    const {document, innerWidth, innerHeight, scrollX, scrollY} = win, styleOf = win.getComputedStyle.bind(win);
    // A field called "parentElement" replaces its form's own property, so read everything from the prototypes.
    const getter = (type, name) => {
        const {get} = Object.getOwnPropertyDescriptor(win[type].prototype, name);
        return target => get.call(target);
    };
    const method = (type, name) => (target, ...args) => win[type].prototype[name].apply(target, args);
    const parentOf = getter('Node', 'parentNode'), nodesOf = getter('Node', 'childNodes');
    const typeOf = getter('Node', 'nodeType'), textOf = getter('Node', 'textContent');
    const nameOf = getter('Element', 'localName'), shadowOf = getter('Element', 'shadowRoot');
    const scrollHeight = getter('Element', 'scrollHeight'), clientHeight = getter('Element', 'clientHeight');
    const scrollWidth = getter('Element', 'scrollWidth'), clientWidth = getter('Element', 'clientWidth');
    const matches = method('Element', 'matches'), attribute = method('Element', 'getAttribute');
    const closest = method('Element', 'closest');
    const rectOf = method('Element', 'getBoundingClientRect'), all = method('Element', 'querySelectorAll');
    const rendered = method('Element', 'checkVisibility'), slotted = method('HTMLSlotElement', 'assignedNodes');
    const root = getter('Document', 'documentElement')(document), body = getter('Document', 'body')(document);
    const range = method('Document', 'createRange')(document);

    const CELL = 4, FIXED = -1, bump = (map, key, by) => map.set(key, (map.get(key) || 0) + by);
    const view = {x: scrollX, y: scrollY, w: Math.max(innerWidth, 1), h: Math.max(innerHeight, 1)};
    const length = Math.max(view.h, root ? scrollHeight(root) : 0);
    const sheet = {x: 0, y: 0, w: view.w, h: Math.min(length, screens * view.h)};
    // A page can stack thousands of full-size layers, so bound the painting as well as the elements.
    let read = 0, frames = 0, work = 1e8, cut = null;

    const PUSH = 'button,[role=button],input:is([type=button i],[type=submit i],[type=reset i])';
    const TOGGLE = '[role=switch],[role=checkbox],[role=radio],input:is([type=checkbox i],[type=radio i])';
    const FIELD = 'input:not([type=hidden i]),textarea,select,[role=textbox],[role=searchbox],[role=combobox],' +
        '[role=spinbutton],[contenteditable=true i]';
    const CONTROL = `a[href],summary,[role=link],[role=tab],[role=menuitem],[role=slider],${PUSH},${TOGGLE},${FIELD}`;
    const DIALOG = 'dialog,[role=dialog],[role=alertdialog]';
    const FLOATING = `${DIALOG},[popover],[role=menu],[role=listbox],[role=tooltip]`;
    const STATUS = '[role=alert],[role=status],[role=alertdialog],[aria-invalid=true i]';
    const HEADER = 'header,nav,[role=banner],[role=navigation]';
    // Words side by side in a menu, table or sentence aren't blocks on a grid.
    const WORDED = 'nav,table,p,button,a,[role=navigation],[role=menubar],[role=tablist],[role=toolbar]';
    const PICTURES = new Set(['img', 'video', 'canvas', 'iframe', 'frame', 'object', 'embed']);
    const SILENT = new Set(['script', 'style', 'noscript', 'template', 'option', 'audio']);

    // ---------------------------------------------------------------- colours
    const reader = colourReader(), {colour} = reader, toned = new Map(), none = css => !css || css === 'none';
    const shows = css => (colour(css)?.[3] || 0) > 0;
    const isGrey = rgb => Math.max(...rgb.slice(0, 3)) - Math.min(...rgb.slice(0, 3)) < 3;

    // What a filter does to a flat colour. Blur and drop shadows leave it alone.
    const tone = css => none(css) ? '' : css.replace(/(?:blur|drop-shadow)\((?:[^()]|\([^()]*\))*\)/g, '').trim();
    // Some filters do more than turn one colour into another.
    const uneven = css => /url\(|opacity\(/.test(css) || css !== '' && !reader.filters;
    function filtered(css, rgb) {
        const flat = `rgb(${rgb.slice(0, 3).map(Math.round).join(', ')})`, key = css + flat;
        if (css && !toned.has(key)) toned.set(key, reader.paint(flat, css));
        return css ? toned.get(key) : rgb.slice(0, 3);
    }

    // Split at the commas outside brackets and quotes.
    function list(css) {
        const parts = [];
        let level = 0, from = 0;
        for (let i = 0; i < css.length; i++) {
            if (css[i] === '"') {
                do i = css.indexOf('"', i + 1); while (i > 0 && css[i - 1] === '\\');
                if (i < 0) break;
            } else if (css[i] === '(') level++;
            else if (css[i] === ')') level--;
            else if (css[i] === ',' && !level) {
                parts.push(css.slice(from, i).trim());
                from = i + 1;
            }
        }
        return [...parts, css.slice(from).trim()];
    }

    // Shadows that paint something. A ring has no offset and no blur: it's a border by another name.
    function shadows(css) {
        if (none(css)) return [];
        return list(css.slice(0, 2e4)).map(part => {
            const [x = 0, y = 0, blur = 0, spread = 0] = (part.match(/-?[\d.e-]+px/g) || []).map(parseFloat);
            const rgba = colour(part.slice(0, Math.max(0, part.search(/ -?[\d.e-]+px/))));
            return {rgba, x, y, blur, spread, inset: part.endsWith('inset'), ring: !x && !y && !blur};
        }).filter(shadow => shadow.rgba?.[3] > 0 && (!shadow.ring || shadow.spread)).slice(0, 8);
    }

    // A gradient as 16 flat bands, mixed in sRGB as browsers do unless told otherwise.
    const BANDS = 16, SIDES = {top: 0, right: 90, bottom: 180, left: 270};
    function gradient(css, box) {
        const [, again, kind, inside] = /^(repeating-)?(linear|radial|conic)-gradient\((.*)\)$/s.exec(css) || [];
        if (!inside || css.length > 8000) return null;
        const parts = list(inside), stops = [], side = /^to (\w+)(?: (\w+))?/.exec(parts[0]);
        let turn = parseFloat(/^(?:from )?(-?[\d.]+)deg/.exec(parts[0])?.[1] ?? 180);
        if (side) {
            const [a, b = a] = side.slice(1).filter(Boolean).map(name => SIDES[name]);
            turn = Math.abs(a - b) > 180 ? 315 : (a + b) / 2;
        }
        const sin = Math.sin(turn * Math.PI / 180), cos = Math.cos(turn * Math.PI / 180);
        const across = Math.abs(box.w * sin) + Math.abs(box.h * cos);
        const span = (kind === 'linear' ? across : Math.hypot(box.w, box.h) / 2) || 1;
        for (const part of parts) {
            const [, paint, places] = /^(.*?)((?:\s+-?[\d.e-]+(?:%|[a-z]+))*)$/s.exec(part), rgba = colour(paint);
            if (!rgba) continue;
            for (const place of places.match(/-?[\d.e-]+(?:%|[a-z]+)/g) || [null]) stops.push({
                rgba, at: place && parseFloat(place) / (place.endsWith('%') ? 100 : place.endsWith('deg') ? 360 : span)
            });
        }
        if (!stops.length) return null;
        stops[0].at ??= 0;
        stops.at(-1).at ??= 1;
        for (let i = 1, last = 0; i < stops.length; i++) {
            if (stops[i].at === null) continue;
            stops[i].at = Math.max(stops[i].at, stops[last].at);
            for (let k = last + 1; k < i; k++)
                stops[k].at = stops[last].at + (stops[i].at - stops[last].at) * (k - last) / (i - last);
            last = i;
        }
        const first = stops[0].at, period = stops.at(-1).at - first;
        const bands = Array.from({length: BANDS}, (_, k) => {
            let t = (k + .5) / BANDS;
            if (again && period > 0) t = first + (((t - first) % period) + period) % period;
            const next = stops.findIndex(stop => stop.at >= t);
            if (next <= 0) return stops.at(next).rgba;
            const {rgba: a, at} = stops[next - 1], {rgba: b, at: end} = stops[next], share = (t - at) / (end - at || 1);
            const alpha = a[3] + (b[3] - a[3]) * share;
            return [0, 1, 2].map(i => (a[i] * a[3] * (1 - share) + b[i] * b[3] * share) / (alpha || 1)).concat(alpha);
        });
        const same = (a, b) => !a[3] && !b[3] || a.every((v, i) => v === b[i]);
        return {
            bands, colours: [...stops.map(stop => stop.rgba), ...bands],
            // Hard stops paint stripes, not a blend.
            blends: stops.some((stop, i) => i && stop.at > stops[i - 1].at && !same(stop.rgba, stops[i - 1].rgba)),
            band(x, y) {
                const dx = x - box.x - box.w / 2, dy = y - box.y - box.h / 2;
                const angle = Math.atan2(dx, -dy) * 180 / Math.PI - (/^from/.test(parts[0]) ? turn : 0);
                const t = kind === 'linear' ? (dx * sin - dy * cos) / span + .5 :
                    kind === 'radial' ? Math.hypot(dx, dy) / span : (angle / 360 + 2) % 1;
                return Math.min(BANDS - 1, Math.max(0, Math.floor(t * BANDS)));
            }
        };
    }
    const images = s => none(s.backgroundImage) ? [] : list(s.backgroundImage);
    // The web preview swaps each background image for a clear gradient, so that is a picture too.
    const isPicture = css => /^(?:url|image-set|-webkit-image-set|image|cross-fade|element|paint)\(/.test(css) ||
        css.includes('gradient(') && !!gradient(css, view)?.colours.every(rgba => !rgba[3]);

    // --------------------------------------------- the page as boxes, in paint order
    const place = r => ({x: r.left + scrollX, y: r.top + scrollY, w: r.width, h: r.height});
    const meet = (a, b) => {
        const x = Math.max(a.x, b.x), y = Math.max(a.y, b.y);
        const w = Math.min(a.x + a.w, b.x + b.w) - x, h = Math.min(a.y + a.h, b.y + b.h) - y;
        return {x, y, w: Math.max(0, w), h: Math.max(0, h)};
    };
    const join = (a, b) => {
        if (!a?.w || !a.h) return b;
        if (!b?.w || !b.h) return a;
        const x = Math.min(a.x, b.x), y = Math.min(a.y, b.y);
        return {x, y, w: Math.max(a.x + a.w, b.x + b.w) - x, h: Math.max(a.y + a.h, b.y + b.h) - y};
    };
    const borders = s => ['Top', 'Right', 'Bottom', 'Left'].map(side => ({
        side, wide: parseFloat(s[`border${side}Width`]) || 0, style: s[`border${side}Style`], css: s[`border${side}Color`]
    })).filter(b => b.wide > 0 && !/none|hidden/.test(b.style) && shows(b.css));
    const strip = ({side, wide}, {x, y, w, h}) => ({
        Top: {x, y, w, h: wide}, Right: {x: x + w - wide, y, w: wide, h},
        Bottom: {x, y: y + h - wide, w, h: wide}, Left: {x, y, w: wide, h}
    })[side];
    const backed = s => shows(s.backgroundColor) || !none(s.backgroundImage) || !none(s.backdropFilter);
    // Chrome draws a control itself until the page sets its background or border. `appearance` stays "auto" either
    // way, so compare with Chrome's own colours.
    function native(el, s) {
        if (s.appearance === 'none' || !matches(el, 'button,input,select,textarea,progress,meter')) return false;
        if (matches(el, `progress,meter,${TOGGLE},input:is([type=range i],[type=color i],[type=file i])`)) return true;
        const line = s.borderTopStyle;
        return none(s.backgroundImage) &&
            /^rgba?\((239|240|107|255|59), \1, \1(?:, 0\.\d+)?\)$/.test(s.backgroundColor) &&
            (/^(?:in|out)set$/.test(line) && s.borderTopWidth === '2px' ||
             line === 'solid' && /^rgba?\((118|133), \1, \1/.test(s.borderTopColor));
    }

    // `frame` names what a box moves with: 0 for the page, FIXED for the view, or its own number for each sticky box
    // and each list that scrolls. `inner` is the same for its content. `flow` holds what is painted in source order,
    // `layers` what is stacked above or below that.
    const base = {
        frame: 0, inner: 0, clip: sheet, depth: 0, chars: 0, pictures: 0, flow: [], layers: [], kids: [],
        s: {display: 'block', opacity: '1', filter: 'none', mixBlendMode: 'normal'}
    };
    base.host = base.context = base.anchor = base.block = base;
    const nodes = [], raised = [], texts = [], blocks = new Map(), pictures = [], fields = [], charts = [], guessed = [];
    let unloaded = 0, canvases = 0;

    function visit(el, up) {
        if (cut) return;
        if (++read > elements || up.depth > 600) {
            cut = read > elements ? `only the first ${elements} elements were read` : 'the page nests too deeply to read';
            return;
        }
        const tag = nameOf(el), s = styleOf(el), boxless = s.display === 'contents';
        if (SILENT.has(tag) || s.display === 'none' || s.opacity === '0') return;
        if (!boxless && !rendered(el)) return;
        const box = place(rectOf(el)), clips = !boxless && el !== root && el !== body && s.overflow !== 'visible';
        // Clipped to nothing, as a note for screen readers or a closed panel is.
        if (clips && (box.w <= 1 || box.h <= 1) && s.display !== 'inline' ||
            /^inset\((?:50|100)%/.test(s.clipPath) || /^rect\((?:[01]px,? ?){4}\)$/.test(s.clip)) return;

        const top = matches(el, ':is(:modal,:popover-open)'), stays = top || s.position === 'fixed';
        const placed = top || s.position !== 'static', from = s.position === 'absolute' ? up.anchor : up;
        const aloft = up.aloft || stays || s.position === 'absolute', control = matches(el, CONTROL);
        const floats = (placed || aloft) && matches(el, FLOATING);
        const node = {
            el, s, tag, up, id: nodes.length, box: boxless ? null : box, depth: up.depth + 1,
            chars: 0, pictures: 0, kids: [], floats, aloft,
            frame: stays ? FIXED : s.position === 'sticky' ? ++frames : from.inner, clip: stays ? view : from.clip,
            floating: floats ? {why: matches(el, DIALOG) ? 'dialog' : 'popover'} : up.floating,
            region: floats ? 'overlay' : matches(el, HEADER) ? 'header' :
                matches(el, 'aside,[role=complementary]') ? 'side' : up.region,
            status: up.status || matches(el, STATUS), worded: up.worded || matches(el, WORDED)
        };
        node.control = control ? node : up.control;
        node.block = !control && /^(?:inline|contents|ruby)/.test(s.display) ? up.block : node;
        node.seen = node.extent = boxless ? {...box, w: 0, h: 0} : meet(box, node.clip);
        node.anchor = placed || !none(s.transform) ? node : up.anchor;
        node.inner = clips && /auto|scroll/.test(s.overflow) &&
            (scrollHeight(el) > clientHeight(el) + 1 || scrollWidth(el) > clientWidth(el) + 1) ? ++frames : node.frame;
        // A flat backing that fills the view shows a scrolling layer nothing new.
        node.still = stays && box.w >= view.w && box.h >= view.h;
        if (clips) node.clip = node.seen;
        if (!boxless) up.kids.push(node);

        const ordered = s.zIndex !== 'auto' && (placed || /flex|grid/.test(up.s.display));
        const context = stays || ordered || s.position === 'sticky' || +s.opacity < 1 || !none(s.transform) ||
            !none(s.filter) || !none(s.backdropFilter) || s.mixBlendMode !== 'normal' || s.isolation === 'isolate' ||
            !none(s.clipPath) || !none(s.maskImage) || !none(s.perspective) ||
            /transform|opacity|filter/.test(s.willChange) || /paint|layout|strict|content/.test(s.contain);
        node.z = ordered ? +s.zIndex : 0;
        (top ? raised : context || placed ? up.context.layers : up.host.flow).push(node);
        node.host = context || placed ? node : up.host;
        node.context = context ? node : up.context;
        if (node.host === node) Object.assign(node, {flow: [], layers: []});
        nodes.push(node);

        if (tag === 'svg') draw(node);
        else if (PICTURES.has(tag)) {
            node.pictures = 1;
            if (tag === 'canvas' && box.w * box.h > 9216) canvases++;
            // An image that didn't load and has no size would still take up space. A tracking pixel wouldn't.
            const width = attribute(el, 'width');
            if (tag === 'img' && Math.min(box.w, box.h) < 8 && box.y < view.y + view.h && attribute(el, 'src') &&
                (width === null || width >= 8) && !getter('HTMLImageElement', 'naturalWidth')(el)) unloaded++;
        } else if (!/^(?:input|select|textarea|progress|meter)$/.test(tag)) {
            generate(node, '::before');
            const shadow = shadowOf(el), given = tag === 'slot' ? slotted(el) : [];
            const closed = tag === 'details' && attribute(el, 'open') === null;
            const kids = shadow ? nodesOf(shadow) : given.length ? given : nodesOf(el);
            for (let i = 0; !cut && i < kids.length; i++) {
                const type = typeOf(kids[i]);
                if (type === 3 && !closed) write(kids[i], node, i);
                else if (type === 1 && (!closed || nameOf(kids[i]) === 'summary')) visit(kids[i], node);
            }
            generate(node, '::after');
        }
        // Until a `content-visibility: auto` section nears the view, its height is a guess. If the content is taller,
        // everything below it will move.
        if (s.contentVisibility === 'auto') {
            range.selectNodeContents(el);
            if (range.getBoundingClientRect().bottom + scrollY > box.y + box.h + CELL) guessed.push(box);
        }
        up.chars += node.chars;
        up.pictures += node.pictures;
        up.extent = join(up.extent, node.extent);
    }

    // Generated boxes have no rectangle to ask for. Work it out for those placed by offsets.
    function generate(node, which) {
        const s = styleOf(node.el, which);
        if (none(s.content) || s.content === 'normal' || s.display === 'none' || s.opacity === '0') return;
        const paints = backed(s) || !none(s.boxShadow) || borders(s).length > 0;
        if (paints || s.content !== '""') node.generated = true;
        if (!paints) return;
        const [w, h, x, y] = [s.width, s.height, s.left, s.top].map(parseFloat), {anchor} = node;
        if (!(w > 0 && h > 0)) return;
        if (!/absolute|fixed/.test(s.position) || isNaN(x) || isNaN(y) || !anchor.box) {
            // Its colour still counts, wherever it sits.
            node.spare = [...node.spare || [], {css: s.backgroundColor, area: w * h}];
            return;
        }
        const edge = k => parseFloat(anchor.s[`border${k}Width`]) || 0;
        const box = s.position === 'fixed' ? {x: view.x + x, y: view.y + y, w, h} :
            {x: anchor.box.x + edge('Left') + x, y: anchor.box.y + edge('Top') + y, w, h};
        const layer = {
            ...node, s, box, seen: meet(box, node.clip), tag: '', pseudo: which, z: s.zIndex === 'auto' ? 0 : +s.zIndex,
            floats: false, still: false, spare: null, flow: [], layers: [], kids: []
        };
        layer.host = layer.context = layer;
        layer.extent = layer.seen;
        node.context.layers.push(layer);
        nodes.push(layer);
        node.extent = join(node.extent, layer.seen);
    }

    // Pixels that letters touch, edges included, fitted on six fonts from 12 to 96 px.
    const touched = (chars, px, weight) => chars * px * (px * (weight >= 600 ? .135 : .087) + .9);
    const lengthOf = text => text.slice(0, 1e5).replace(/\s+/g, ' ').trim().length;
    const EMOJI = /\p{Emoji_Presentation}|\p{Emoji}\uFE0F/gu;
    function write(raw, node, index) {
        const data = textOf(raw), {s} = node, lines = [];
        if (!/\S/.test(data) || s.visibility !== 'visible' || !(parseFloat(s.fontSize) > 0)) return;
        range.selectNodeContents(raw);
        for (const r of range.getClientRects()) {
            const line = meet(place(r), node.clip);
            if (line.w > 1 && line.h > 1 && line.x < sheet.w && line.x + line.w > 0) lines.push(line);
            if (lines.length === 500) break;
        }
        if (!lines.length) return;
        const chars = lengthOf(data), box = lines.reduce(join), emoji = data.match(EMOJI)?.length || 0;
        // Emoji bring their own colours. Lone symbols and private-use letters are icons, not language.
        const worded = /[\p{L}\p{N}]/u.test(data.replace(EMOJI, ''));
        if (worded && node.control) node.control.parts = (node.control.parts || 0) + 1;
        node.host.flow.push({
            node, index, lines, chars, emoji, px: parseFloat(s.fontSize), weight: +s.fontWeight,
            single: worded && !!node.control && samplePage.singleLetter.test(data),
            kind: worded ? 'text' : emoji ? 'emoji' : chars < 3 ? 'icon' : 'text'
        });
        node.chars += chars;
        blocks.set(node.block, join(blocks.get(node.block), box));
        node.extent = join(node.extent, box);
    }

    const named = id => id && method('Document', 'getElementById')(document, id);
    const linked = el => named((attribute(el, 'href') || attribute(el, 'xlink:href') || '').replace(/^#/, ''));
    // The colours of a gradient that fills part of a drawing, or none for a pattern or a picture.
    function blend(css) {
        const source = named(/^url\("?#([^")]+)"?\)/.exec(css)?.[1]), own = source ? all(source, 'stop') : [];
        return Array.from(own.length || !source || !linked(source) ? own : all(linked(source), 'stop'), stop => {
            const s = styleOf(stop), rgba = colour(s.stopColor);
            return rgba && [...rgba.slice(0, 3), rgba[3] * s.stopOpacity];
        }).filter(Boolean);
    }
    // A part of something that <use> copies. What it leaves open comes from the copy, not from where the original stands.
    function copied(part, source, use) {
        const [own, base, given] = [part, parentOf(source), use].map(el => styleOf(el));
        const paint = name => /^currentcolor$/i.test(attribute(part, name)) ? given.color : own[name] === base[name] ? given[name] : own[name];
        const {fillOpacity, strokeOpacity, opacity, strokeWidth, strokeDasharray} = own;
        return {fill: paint('fill'), stroke: paint('stroke'), fillOpacity, strokeOpacity, opacity, strokeWidth, strokeDasharray};
    }
    // The pixels a stroke paints: its length by its width, at the size shown, less the gaps between dashes.
    const matrixOf = method('SVGGraphicsElement', 'getScreenCTM'), outlineOf = method('SVGGeometryElement', 'getTotalLength');
    function stroked({el, s, w, h, copy}) {
        const width = parseFloat(s.strokeWidth), dashes = none(s.strokeDasharray) ? [] : s.strokeDasharray.split(',').map(parseFloat);
        const total = dashes.reduce((a, b) => a + b, 0), drawn = dashes.filter((_, i) => i % 2 === 0).reduce((a, b) => a + b, 0);
        const inked = width * (!total ? 1 : dashes.length % 2 ? .5 : drawn / total), at = !copy && matrixOf(el);
        if (!at) return (w + h) * inked;
        const scale = Math.sqrt(Math.abs(at.a * at.d - at.b * at.c));
        return outlineOf(el) * scale * inked * (s.vectorEffect === 'non-scaling-stroke' ? 1 : scale);
    }
    // An inline drawing over 96 px square is an illustration, unless it carries labels, as a chart does.
    function draw(node) {
        const labels = Array.from(all(node.el, 'text')).slice(0, 500).filter(el => /\S/.test(textOf(el)));
        const size = node.seen.w * node.seen.h, inks = new Map(), marks = new Map();
        const chart = {node, labels: labels.length, dashed: false, patterned: false, tones: new Set()};
        node.drawing = size <= 9216 ? 'icon' : labels.length > 1 ? 'chart' : 'illustration';
        node.pictures = 1;
        node.words = [];
        for (const el of labels) {
            const r = rectOf(el), box = meet(place(r), node.clip), {fill, fontWeight} = styleOf(el), rgba = colour(fill);
            if (!(box.w > 1 && box.h > 1)) continue;
            blocks.set(el, box);
            const chars = lengthOf(textOf(el)), px = r.height / 1.15, weight = +fontWeight;
            if (rgba?.[3] > 0) node.words.push({rgba, chars, px, weight, area: touched(chars, px, weight)});
        }
        const SHAPES = 'path,rect,circle,ellipse,line,polyline,polygon';
        const shapes = Array.from(all(node.el, `${SHAPES},use`)).slice(0, 400).flatMap(el => {
            const box = rectOf(el), s = styleOf(el);
            let hidden = s.display === 'none' || s.visibility !== 'visible' || s.opacity === '0';
            for (let up = parentOf(el); !hidden && up !== node.el; up = parentOf(up))
                hidden = /^(?:defs|clipPath|mask|pattern|symbol|marker)$/.test(nameOf(up));
            if (hidden) return [];
            const source = nameOf(el) === 'use' && linked(el);
            if (!source) return [{el, s, w: box.width, h: box.height}];
            // Nothing says where each part of the copy lies, so give each an equal share of it.
            const parts = [...matches(source, SHAPES) ? [source] : [], ...all(source, SHAPES)].slice(0, 40);
            return parts.map(part => ({el: part, s: copied(part, source, el), w: box.width / parts.length, h: box.height, copy: true}));
        });
        for (const shape of shapes) {
            const {el, s, w, h} = shape, tag = nameOf(el), stroke = parseFloat(s.strokeWidth);
            const outline = attribute(el, 'd') || '', squared = /^[\sMmHhVvZz\d.,-]+$/.test(outline);
            const pieces = tag === 'rect' ? 1 : squared ? outline.split(/[Mm]/).length - 1 : 0;
            // A run of level or upright strokes has no inside to fill.
            const open = tag === 'line' || squared && !(/[Hh]/.test(outline) && /[Vv]/.test(outline));
            const filled = pieces === 1 ? 1 : /^(?:circle|ellipse)$/.test(tag) ? Math.PI / 4 : .5;
            for (const [css, alpha, area] of [[s.fill, s.fillOpacity, open ? 0 : w * h * filled],
                                              [s.stroke, s.strokeOpacity, w + h > 0 && !none(s.stroke) ? stroked(shape) : 0]]) {
                if (css.startsWith('url(')) {
                    chart.patterned = node.shaded = true;
                    const stops = blend(css);
                    for (const [r, g, b, a] of stops) if (a * alpha > 0 && area > 0) bump(inks, [r, g, b, a * alpha].join(), area / stops.length);
                    if (!stops.length) node.unread = true;
                }
                const rgba = !none(css) && colour(css), a = rgba && rgba[3] * alpha * s.opacity;
                if (!(a > 0 && area > 0)) continue;
                const key = [...rgba.slice(0, 3), a].join();
                bump(inks, key, area);
                // Hairlines are axes and grids, not series.
                if (css !== s.stroke || stroke >= 1.5) chart.tones.add(key);
                if (pieces === 1 && css === s.fill && w * h > size / 2) node.panel = rgba;
                else bump(marks, key, pieces);
            }
            chart.dashed ||= !none(s.strokeDasharray) && stroke >= 1.5;
        }
        // Many squared-off pieces in one colour, without labels, are how barcodes are drawn. The shortest have 17 bars.
        const [mark, pieces] = Array.from(marks).sort((a, b) => b[1] - a[1])[0] || [];
        if (pieces >= 17 && labels.length < 2) node.code = mark.split(',').map(Number);
        if (all(node.el, 'image,foreignObject').length) node.unread = true;
        const list = Array.from(inks, ([key, area]) => ({rgba: key.split(',').map(Number), area})).sort((a, b) => b.area - a.area).slice(0, 24);
        node.host.flow.push({node, kind: 'icon', drawing: node.drawing, inks: list});
        if (node.drawing === 'chart') charts.push(chart);
    }

    // ------------------------------------------------------------- repainting
    // A painted spot is `part` (colour known for certain, premultiplied) plus the share `free` of whatever can pass
    // behind it. Inside a see-through group, the remainder is still open to the layer below. `rest` is the colour as
    // rendered now, or null over a picture. `behind` says what can pass, why, and which layer it shows through.
    const CLEAR = [0, 0, 0, 0], ANY = {lo: [0, 0, 0], hi: [255, 255, 255]};
    const SPREAD = [[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1], [1, 1, 0], [1, 0, 1], [0, 1, 1], [1, 1, 1],
                    [.25, .25, .25], [.5, .5, .5], [.75, .75, .75]];
    const paints = [{part: CLEAR, rest: CLEAR, free: 0, frame: null}];
    const mix = (a, b, share) => a.map((v, i) => v + b[i] * share);
    const flat = ([r, g, b, a], more) => {
        const part = [r * a, g * a, b * a, a];
        return {part, rest: part, free: 0, ...more};
    };
    const unknown = (why, more) => ({part: CLEAR, rest: null, free: 1, behind: {...ANY, why}, ...more});

    // Why what lies under this layer can change, if it can. A gradient that keeps still can't leave its own colours.
    function changes(node, under) {
        const moved = under.frame !== null && under.frame !== node.frame;
        const why = under.range ? 'gradient' :
            node.floating && under.node?.floating !== node.floating ? node.floating.why :
            !moved ? null : node.frame === FIXED ? 'fixed' : node.s.position === 'sticky' ? 'sticky' : 'scrolling';
        return why && {...ANY, ...!moved && under.range, why};
    }

    function lay(layer, under, node, change = under === paints[0] ? null : changes(node, under)) {
        const open = 1 - layer.part[3] - layer.free, {filter = ''} = layer, solid = under.rest?.[3] > 1 - 1e-6;
        const made = {node, frame: node.still ? null : node.frame};
        // Every band of a gradient has the same range: all of its colours, over whatever shows through them.
        if (layer.colours && (open < 1e-6 || under.rest)) {
            const among = layer.colours.map(rgba => mix(flat(rgba).part, under.rest || CLEAR, 1 - rgba[3]).slice(0, 3));
            const each = pick => [0, 1, 2].map(i => pick(...among.map(rgb => rgb[i])));
            made.range = {among, lo: each(Math.min), hi: each(Math.max)};
        }
        if (open < 1e-6) return {...layer, ...made};
        const rest = solid && filter ? [...filtered(filter, under.rest), 1] : under.rest;
        let {part, free, behind} = layer;
        const found = under.free > 0 ? under.behind : change;
        if (found) {
            // A filter can make a strong colour lighter than it makes white, so keep what it does to each.
            const {lo, hi} = found, spread = filter ? SPREAD.map(at => at.map((t, i) => lo[i] + (hi[i] - lo[i]) * t)) : null;
            const among = (found.among || spread)?.map(rgb => filtered(filter, rgb));
            const ends = [...among || [lo, hi], ...behind ? [behind.lo, behind.hi] : []];
            const each = pick => [0, 1, 2].map(i => pick(...ends.map(rgb => rgb[i])));
            behind = {
                why: found.why, layer: found.layer || layer.tinted && node, among: !behind && among,
                lo: each(Math.min), hi: each(Math.max)
            };
        }
        if (change && !under.free) free += open * under.part[3];
        else {
            part = mix(part, solid && !under.free ? rest : under.part, open);
            free += open * under.free;
        }
        for (const mark of ['unsure', 'picture', 'drawn', 'blurs']) made[mark] = layer[mark] || under[mark];
        return {...made, part, free, behind, rest: layer.rest && rest && mix(layer.rest, rest, open)};
    }

    function sheetOf(box) {
        const x = Math.max(0, Math.floor(box.x / CELL)), y = Math.max(0, Math.floor(box.y / CELL));
        const w = Math.max(0, Math.min(Math.ceil(sheet.w / CELL), Math.ceil((box.x + box.w) / CELL)) - x);
        const h = Math.max(0, Math.min(Math.ceil(sheet.h / CELL), Math.ceil((box.y + box.h) / CELL)) - y);
        work -= w * h;
        return {x, y, w, h, cells: new Int32Array(work < 0 ? 0 : w * h), notes: []};
    }
    const page = sheetOf(sheet);
    let target = page;
    function cellAt(x, y, on = target) {
        const i = Math.floor(x / CELL) - on.x, j = Math.floor(y / CELL) - on.y;
        return i < 0 || j < 0 || i >= on.w || j >= on.h ? -1 : j * on.w + i;
    }

    // Paint the cells whose centres lie in the box. `next` turns the paint that is there into the paint that will be.
    function fill(box, next, band = null) {
        const t = target, from = v => Math.ceil(v / CELL - .5);
        const x0 = Math.max(from(box.x), t.x), x1 = Math.min(from(box.x + box.w), t.x + t.w);
        const y0 = Math.max(from(box.y), t.y), y1 = Math.min(from(box.y + box.h), t.y + t.h);
        if (x1 <= x0 || y1 <= y0) return;
        if ((work -= (x1 - x0) * (y1 - y0)) < 0) {
            cut ||= 'the page stacks too many large layers to read';
            return;
        }
        for (let y = y0; y < y1; y++) {
            const start = (y - t.y) * t.w - t.x;
            if (typeof next === 'number') t.cells.fill(next, start + x0, start + x1);
            else for (let x = x0, was = -1, at = 0, value = 0; x < x1; x++) {
                const old = t.cells[start + x], k = band ? band((x + .5) * CELL, (y + .5) * CELL) : 0;
                if (old !== was || k !== at) value = next(was = old, at = k);
                t.cells[start + x] = value;
            }
        }
    }
    const remember = make => {
        const made = new Map();
        return (q, k = 0) => {
            const key = q * BANDS + k;
            if (!made.has(key)) made.set(key, make(q, k));
            return made.get(key);
        };
    };
    // `below` leads from a see-through paint to the one it was laid on, which is always an earlier one.
    const add = (paint, below = 0) => paints.push({...paint, below}) - 1;
    function coat(box, layers, node, band) {
        const solid = layer => layer.part[3] + layer.free > 1 - 1e-6;
        const next = remember((q, k) => add(lay(layers[k], paints[q], node), solid(layers[k]) ? 0 : q));
        fill(box, layers.length === 1 && solid(layers[0]) ? next(0) : next, band);
    }

    // A note remembers what a point was painted on, and with what, until every group around it has closed.
    function note(x, y, node, rgba, on = target.cells[cellAt(x, y)] || 0) {
        const made = {x, y, on, ink: rgba ? lay(flat(rgba), paints[on], node, null) : null};
        target.notes.push(made);
        return made;
    }
    // The commonest backing among nine points inside a box, or a ring of points around it.
    function backing(node, {x, y, w, h}, around) {
        const points = around ? [.1, .3, .5, .7, .9].flatMap(t =>
            [[x + w * t, y - 4], [x + w * t, y + h + 4], [x - 4, y + h * t], [x + w + 4, y + h * t]]) :
            [.1, .5, .9].flatMap(i => [.15, .5, .85].map(j => [x + w * i, y + h * j]));
        const votes = new Map();
        for (const point of points) {
            const at = cellAt(...point), id = target.cells[at];
            if (at >= 0) votes.set(id, [...votes.get(id) || [], point]);
        }
        const [best] = Array.from(votes.values()).sort((a, b) => b.length - a.length);
        return best ? note(...best[0], node) : null;
    }

    // Opacity, filters and blending apply to a layer and everything in it at once.
    function group(node) {
        const {s} = node, opacity = +s.opacity, filter = tone(s.filter), blend = s.mixBlendMode !== 'normal';
        if (opacity >= 1 && !filter && !blend || !node.extent?.w || !node.extent.h) return null;
        const outer = target, inner = target = sheetOf(node.extent);
        return () => {
            target = outer;
            const times = v => v && v.map(c => c * opacity);
            const fade = p => {
                const a = p.part[3];
                if (blend || filter && a > 0 && (p.free || uneven(filter)))
                    return unknown('blending', {unsure: true});
                if (filter && a > 0) return flat([...filtered(filter, p.part.map(c => c / a)), a * opacity], {tinted: true});
                const {behind, unsure, picture, drawn, blurs} = p;
                return {part: times(p.part), rest: times(p.rest), free: p.free * opacity, tinted: a + p.free > 0,
                        behind, unsure, picture, drawn, blurs};
            };
            const faded = remember(p => fade(paints[p])), merged = new Map();
            const merge = (p, q) => {
                const key = p * 1e7 + q;
                if (p && !merged.has(key)) merged.set(key, add(lay(faded(p), paints[q], node), q));
                return p ? merged.get(key) : q;
            };
            // Notes first: they need the outer cells as they were. Text and its backing see the same thing behind.
            for (const made of inner.notes) {
                const q = outer.cells[cellAt(made.x, made.y)] || 0, change = made.on && q ? changes(node, paints[q]) : null;
                if (made.ink) made.ink = lay(fade(made.ink), paints[q], node, change);
                made.on = merge(made.on, q);
                outer.notes.push(made);
            }
            for (let y = 0, i = 0; y < inner.h; y++) for (let x = 0; x < inner.w && i < inner.cells.length; x++, i++) {
                const at = inner.cells[i] ? cellAt((x + inner.x) * CELL, (y + inner.y) * CELL) : -1;
                if (at >= 0) outer.cells[at] = merge(inner.cells[i], outer.cells[at]);
            }
        };
    }

    const UNSURE = unknown('blending', {unsure: true}), PICTURE = unknown('picture', {picture: true});
    const DRAWING = unknown('picture', {picture: true, drawn: true});
    function backgrounds(node, box) {
        const {s} = node, rgba = colour(s.backgroundColor);
        const glazed = !none(s.backdropFilter), filter = tone(s.backdropFilter);
        if (uneven(filter) || !/^normal(?:, normal)*$/.test(s.backgroundBlendMode)) {
            coat(box, [UNSURE], node);
            return;
        }
        if (rgba?.[3] > 0 || glazed) coat(box, [flat(rgba || CLEAR, {tinted: true, filter, blurs: glazed && node})], node);
        const layers = images(s), sizes = list(s.backgroundSize), repeats = list(s.backgroundRepeat);
        for (let i = Math.min(layers.length, 8) - 1; i >= 0; i--) {
            const css = layers[i], size = sizes[i % sizes.length];
            const once = repeats[i % repeats.length].startsWith('no-repeat');
            const [w, h = w] = size.split(' ').map(v => v.endsWith('px') ? parseFloat(v) : NaN);
            const shade = css.includes('gradient(') && gradient(css, box);
            if (none(css)) continue;
            if (isPicture(css)) {
                // A small mark, such as the icon in a search field, isn't a surface.
                if (once && (w <= 96 || isNaN(w) && box.h <= 96 && !/cover|contain|%/.test(size))) continue;
                const part = once && w > 0 ? {...box, w: Math.min(w, box.w), h: Math.min(h || w, box.h)} : box;
                coat(part, [PICTURE], node);
            } else if (!shade) coat(box, [UNSURE], node);
            else coat(box, shade.bands.map(band => flat(band, {tinted: true, colours: shade.colours})), node, shade.band);
        }
    }

    // ----------------------------------------------------------- what to note
    const depths = [], pictured = [], boxes = [], strays = [], codes = [], undrawn = [], hues = new Set();
    const paintable = ({box, s, seen}) => box && s.visibility === 'visible' && seen.w > 0 && seen.h > 0;

    // Describe a control, card or overlay before it is painted, while what lies under it still shows.
    function describe(node) {
        const {el, s, seen, tag, control} = node, area = seen?.w * seen?.h, screen = view.w * view.h;
        if (!paintable(node) || node.pseudo || el === body || el === root) return;
        const edges = borders(s), shade = shadows(s.boxShadow), drawn = backed(s) || edges.length > 0 || shade.length > 0;
        // Not marked up as a menu, but placed over the page with a shadow to lift it.
        const lifted = (/absolute|fixed/.test(s.position) || s.position === 'static' && node.z > 0) && node.chars > 0 &&
            seen.w < .6 * view.w && shade.some(d => !d.ring && !d.inset);
        const roomy = seen.w >= 80 && seen.h >= 40 && area < .6 * screen && node.chars + node.pictures > 0;
        const kind = node.floats ? (area < .95 * screen ? 'overlay' : null) :
            matches(el, '[role=slider],input[type=range i]') ? 'slider' : matches(el, TOGGLE) ? 'switch' :
            matches(el, PUSH) || tag === 'a' && control === node && s.display !== 'inline' && drawn ? 'button' :
            matches(el, FIELD) ? 'field' : control === node || !drawn || s.display === 'inline' ? null :
            lifted ? 'panel' : roomy && (shade.length || edges.length === 4 || backed(s)) ? 'card' : null;
        if (kind) node.about = {
            node, kind, edges, shade, texts: [], icons: [], under: backing(node, seen, /overlay|panel/.test(kind))
        };
    }

    function box(node) {
        const {el, s, seen, tag, about} = node, own = !node.pseudo;
        if (!paintable(node)) return;
        const area = seen.w * seen.h, rgba = colour(s.backgroundColor), edges = borders(s), shade = shadows(s.boxShadow);
        const plain = own && native(el, s), centre = [seen.x + seen.w / 2, seen.y + seen.h / 2];
        // A dark veil over the whole view belongs to the moment, not to the design's surfaces.
        node.veil = rgba?.[3] > 0 && rgba[3] < 1 && node.frame === FIXED && area >= .9 * view.w * view.h &&
            Math.max(...rgba.slice(0, 3)) < 64;
        if (node.veil && !node.chars && !node.pictures) return;

        if (s.webkitBackgroundClip === 'text' || s.backgroundClip === 'text') node.lettered = true;
        else if (/url\(|gradient\(/.test(s.maskImage) && area <= 9216) {
            // An icon cut out of a flat colour.
            if (rgba?.[3] > 0) glyph({node, kind: 'icon', inks: [{rgba, area}]});
        } else if (node !== backdrop) backgrounds(node, seen);
        if (own && node.drawing) {
            // What a drawing is on shows only until it is painted: its own panel, or the surface below it.
            const under = target.cells[cellAt(...centre)] || 0;
            const on = node.panel ? add(lay(flat(node.panel), paints[under], node)) : under;
            const spot = ink => Object.assign(note(...centre, node, ink, on), {sure: true});
            if (node.code) codes.push({node, marks: spot(node.code), panel: spot(CLEAR)});
            if (node.drawing !== 'illustration') for (const word of node.words)
                texts.push({...word, node, kind: 'text', lines: true, made: [spot(word.rgba)]});
        }
        if (own && PICTURES.has(tag)) coat(seen, [PICTURE], node);
        if (own && node.drawing && node.drawing !== 'icon') coat(seen, [DRAWING], node);
        if (own && node.unread) undrawn.push(node);
        // What scrolls inside a box always sees that box's own flat backing, so treat them as moving together.
        if (own && node.inner !== node.frame) fill(seen, remember(q => {
            const {rest, free, range} = paints[q];
            return !rest || free || range ? q : add({...paints[q], frame: node.inner}, q);
        }));

        // An outline is an edge unless it's there to show focus.
        const wide = !shows(s.outlineColor) || /none|auto/.test(s.outlineStyle) || matches(el, ':focus') ? 0 : parseFloat(s.outlineWidth);
        if (about) {
            const middle = about.fill = backing(node, seen), at = middle ? [middle.x, middle.y] : centre;
            const lines = [...edges.map(b => colour(b.css)), ...wide > 0 ? [colour(s.outlineColor)] : []];
            about.plain = plain;
            about.lines = lines.map(ink => note(...at, node, ink));
            about.rings = shade.filter(d => d.ring).map(d => note(...at, node, d.rgba));
            about.glows = shade.filter(d => !d.ring).map(d =>
                ({...d, made: note(...at, node, d.rgba, d.inset ? middle?.on : about.under?.on)}));
            boxes.push(about);
        }
        const stray = (ink, size, ...points) => size > 0 && !isGrey(ink) &&
            strays.push({node, area: size, made: points.map((at, i) => note(...at, node, i ? null : ink))});
        // What covers the middle of a box may leave its border in sight. A child can touch the border from inside and
        // a neighbour from outside, so look at both sides.
        for (const b of edges) {
            const {x, y, w, h} = meet(strip(b, node.box), node.clip), inward = /Top|Left/.test(b.side) ? 2 : -2;
            const [dx, dy] = /Top|Bottom/.test(b.side) ? [0, inward] : [inward, 0], cx = x + w / 2, cy = y + h / 2;
            stray(colour(b.css), w * h, [cx + dx, cy + dy], [cx - dx, cy - dy]);
        }
        if (wide > 0) {
            const {x, y, w, h} = node.box, far = parseFloat(s.outlineOffset) + wide / 2;
            stray(colour(s.outlineColor), 2 * wide * (w + h), [centre[0], y - far], [centre[0], y + h + far], [x - far, centre[1]], [x + w + far, centre[1]]);
        }
        for (const d of shade) if (!d.inset) {
            const reach = Math.max(1, d.spread + d.blur / 2), faint = d.rgba[3] / (d.blur ? 2 : 1);
            // Something can cover one side of a ring and leave the others.
            const sides = [[centre[0], seen.y + seen.h + reach / 2], [centre[0], seen.y - reach / 2],
                           [seen.x - reach / 2, centre[1]], [seen.x + seen.w + reach / 2, centre[1]]];
            stray([...d.rgba.slice(0, 3), faint], 2 * reach * (seen.w + seen.h + 2 * reach), ...d.ring ? sides : [sides[0]]);
        }
        for (const {css, area: size} of node.spare || []) if (shows(css)) stray(colour(css), size, centre);
        // Chrome fills a ticked box, a slider and a progress bar with its own blue unless told otherwise.
        if (plain && matches(el, ':checked,progress,input[type=range i]'))
            stray(colour(s.accentColor) || [0, 117, 255, 1], area / 2, centre);

        const deep = what => depths.push({node, what}), layers = images(s);
        if (shade.some(d => !d.ring) || /drop-shadow\(/.test(s.filter)) deep('shadow');
        if (layers.some(css => css.includes('gradient(') && gradient(css, seen)?.blends !== false)) deep('gradient');
        if (!plain && edges.some(b => b.wide >= 1 && /inset|outset|ridge|groove/.test(b.style))) deep('bevel');
        if (!own) return;
        const {control} = node, image = node !== backdrop && layers.some(isPicture);
        if (image && (control === node || node.chars && area < .6 * view.w * view.h) || node.shaded && control ||
            matches(el, 'input[type=image i]')) pictured.push(node);
        // A control counts once, whatever pictures its label comes with.
        const spoken = control && control !== node && (control.chars > 0 || control.shown);
        if (!spoken && seen.w >= 8 && seen.h >= 8 && (tag === 'svg' || PICTURES.has(tag) || image && area >= 400)) {
            pictures.push(seen);
            if (control) control.shown = true;
        }
        if (/^(?:input|select|textarea)$/.test(tag)) fields.push(seen);
    }

    function words(item) {
        const {node, lines, px, weight} = item, {s} = node, ink = colour(s.webkitTextFillColor);
        // Clear letters may show the background of the box they are cut from.
        let from = ink?.[3] > 0 ? null : node;
        while (from && !from.lettered) from = from.up;
        const shade = from && gradient(images(from.s)[0] || '', from.box);
        const inks = !from ? [ink] : shade ? [shade.bands[1], shade.bands[BANDS - 2]] : [colour(from.s.backgroundColor)];
        if (!(inks[0]?.[3] > 0)) return;
        item.made = Array.from(new Set([lines[0], lines[lines.length >> 1], lines.at(-1)]))
            .flatMap(line => inks.map(rgba => note(line.x + line.w / 2, line.y + line.h / 2, node, rgba)));
        item.area = touched(item.chars, px, weight);
        if (shadows(s.textShadow).length) depths.push({node, what: 'text shadow'});
        texts.push(item);
        const about = node.control?.about;
        if (item.kind === 'emoji') {
            if (about) about.unread = true;
            return;
        }
        about?.[item.kind === 'icon' ? 'icons' : 'texts'].push(item);
        // The colours a reader takes for the design's: the text's own, and the fill of its block or control.
        const own = [...inks], last = node.control || node.block;
        for (let up = node; up.el; up = up.up) {
            const rgba = colour(up.s.backgroundColor);
            if (rgba?.[3] > .05) own.push(rgba);
            if (rgba?.[3] > .05 || up === last) break;
        }
        for (const rgba of own) if (rgba[3] > .05) hues.add(rgba.slice(0, 3).join());
    }

    function glyph(item) {
        const {node, inks, drawing = 'icon'} = item, {x, y, w, h} = node.seen, total = inks.reduce((sum, ink) => sum + ink.area, 0);
        if (!inks.length || !paintable(node)) return;
        // A label can cover the middle of a drawing.
        const corners = drawing === 'icon' ? [] : [[.1, .1], [.9, .1], [.1, .9], [.9, .9]].map(([i, j]) => note(x + w * i, y + h * j, node));
        item.made = inks.map(({rgba, area}) => {
            const made = note(x + w / 2, y + h / 2, node, rgba), size = area * Math.min(1, w * h / total);
            if (!isGrey(rgba)) strays.push({node, made: [made, ...corners], area: size, fill: drawing !== 'icon'});
            return made;
        });
        if (drawing !== 'icon') return;
        Object.assign(item, {chars: 0, px: 0, weight: 400});
        node.control?.about?.icons.push(item);
        texts.push(item);
    }

    function paint(node) {
        describe(node);
        const close = group(node), order = node.context === node ? [...node.layers].sort((a, b) => a.z - b.z) : [];
        box(node);
        for (const layer of order) if (layer.z < 0) paint(layer);
        for (const item of node.flow) {
            if (item.el) {
                describe(item);
                box(item);
            } else if (item.lines) words(item);
            else glyph(item);
        }
        for (const layer of order) if (layer.z >= 0) paint(layer);
        close?.();
    }

    // ------------------------------------------------------------------- run
    if (root) visit(root, base);
    // The page's own background covers the canvas, which Chrome paints #121212 in a dark colour scheme.
    const meta = root && all(root, 'meta[name="color-scheme" i]')[0];
    const scheme = `${root ? styleOf(root).colorScheme : ''} ${meta ? attribute(meta, 'content') : ''}`;
    const declared = /\bdark\b/.test(scheme);
    const dark = declared && (!/\blight\b/.test(scheme) || win.matchMedia('(prefers-color-scheme: dark)').matches);
    const backdrop = [root, body].map(el => nodes.find(node => node.el === el && !node.pseudo))
        .find(node => node && backed(node.s));
    const whole = {...sheet, w: sheet.w + CELL, h: sheet.h + CELL};
    coat(whole, [flat(dark ? [18, 18, 18, 1] : [255, 255, 255, 1])], base);
    if (backdrop) backgrounds(backdrop, whole);
    paint(base);
    for (const node of raised) paint(node);

    // ----------------------------------------------------------------- facts
    const paths = new Map(), short = v => Math.round(v * 1e4) / 1e4;
    function path(el) {
        if (paths.has(el)) return paths.get(el);
        const up = parentOf(el), host = up && typeOf(up) === 11 && getter('ShadowRoot', 'host')(up);
        if (!up || typeOf(up) === 9) return 'html';
        let n = 0;
        for (const kid of nodesOf(up)) if (typeOf(kid) === 1)
            paths.set(kid, `${host ? `${path(host)} >>>` : `${path(up)} >`} :nth-child(${++n})`);
        return paths.get(el) || 'html';
    }
    const where = (node, index) => (node.el ? path(node.el) : 'document') + (node.pseudo || '') +
        (index === undefined ? '' : ` [childNodes[${index}]]`);
    const rgb = v => v && v.slice(0, 3).map(short);
    // [r, g, b] when the colour is certain. Otherwise the certain part, premultiplied, and what can be behind it.
    const fact = p => !p || p.unsure ? null : p.free < 1e-6 ? rgb(p.part) : {
        part: p.part.map(short), now: p.rest && rgb(p.rest), why: p.behind.why, lo: rgb(p.behind.lo), hi: rgb(p.behind.hi),
        ...p.behind.among && {among: p.behind.among.map(rgb)}
    };
    // The elements that paint most of a colour. Greys never stray, so nobody needs to find them.
    const largest = by => Array.from(by).sort((a, b) => b[1] - a[1]).slice(0, 5).map(([node]) => where(node));
    const sources = (ink, by) => isGrey(ink) ? [] : largest(by);
    const onto = made => paints[made.on];
    const inView = b => b.y < view.y + view.h && b.y + b.h > view.y && b.x < view.x + view.w && b.x + b.w > view.x;
    // A later layer may have covered the point.
    function covered({x, y, on, sure}) {
        const at = cellAt(x, y, page);
        let id = sure || at < 0 ? on : page.cells[at];
        while (id > on) id = paints[id].below;
        return id !== on;
    }

    const areas = new Map(), screen = view.w * view.h, spot = CELL * CELL, area = {seen: 0, pictures: 0, unsure: 0};
    let drawings = 0;
    const measure = (from, to, slot) => {
        for (let i = Math.max(0, Math.ceil(from)), next; i < Math.min(to, page.cells.length); i = next) {
            const id = page.cells[i];
            for (next = i + 1; next < to && page.cells[next] === id;) next++;
            (areas.get(id) || areas.set(id, [0, 0]).get(id))[slot] += (next - i) * spot;
        }
    };
    measure(0, page.cells.length, 0);
    measure(view.y / CELL * page.w, (view.y + view.h) / CELL * page.w, 1);
    const tally = new Map(), patches = new Map();
    let painted = false;
    // `surface` is what boxes paint. `fill` adds the shapes of inline drawings.
    function count(ink, px, node, surface, fill = surface) {
        const tones = ink.slice(0, 3).map(Math.round), key = tones.join();
        if (!tally.has(key)) tally.set(key, {rgb: tones, px: 0, surface: 0, fill: 0, status: 0, by: new Map()});
        const entry = tally.get(key);
        entry.px += px;
        if (surface) entry.surface += px;
        if (fill) entry.fill += px;
        if (node.status) entry.status += px;
        bump(entry.by, node, px);
    }
    for (const [id, [px, now]] of areas) {
        const {rest, node, unsure, picture, drawn} = paints[id];
        if (unsure || !(rest?.[3] > .999)) {
            area[picture && !unsure ? 'pictures' : 'unsure'] += px;
            // Part of the pictures: inline drawings, whose colours are among those counted below.
            if (drawn && !unsure) drawings += px;
            continue;
        }
        area.seen += px;
        count(rest, px, node, true);
        if (node === base || node === backdrop) continue;
        painted = true;
        const key = `${rgb(rest)}|${node.id}|${node.pseudo}`;
        if (now) patches.set(key, {rgb: rgb(rest), node, px: now + (patches.get(key)?.px || 0)});
    }
    for (const {node, made, area: px, fill} of strays) {
        const {rest, unsure} = made[0].ink;
        if (rest?.[3] > .999 && !unsure && !made.every(covered)) count(rest, px, node, false, fill);
    }
    const listed = Array.from(tally.values()).sort((a, b) => b.px - a.px);
    for (const entry of listed.slice(500)) area.unsure += entry.px;

    const pairs = new Map(), reads = new Map(), layers = new Map(), idle = new Set(), letters = {pictures: 0, unsure: 0};
    let contrastUse;
    function contrastDoubt({node, kind, single}) {
        contrastUse ||= samplePage.contrastUse(document, parentOf, matches, attribute);
        const use = contrastUse(node.el, node.control?.el);
        if (use && use !== 'active') return use;
        // A hidden symbol alongside a visible caption can still be decorative.
        if (closest(node.el, '[aria-hidden=true i]') &&
            (use !== 'active' || kind === 'icon' || single && node.control.parts === 1 || samplePage.iconFont(node.s)))
            return 'decoration';
    }
    function holds(made, kind) {
        const {free, behind, unsure} = onto(made);
        if (!(free > 0) || !behind.layer || unsure) return;
        if (!layers.has(behind.layer)) layers.set(behind.layer, {why: behind.why, text: 0, icon: 0, control: 0});
        layers.get(behind.layer)[kind]++;
    }
    for (const item of texts) for (const made of item.made) if (!covered(made)) {
        const on = onto(made), {node, index, kind, px, weight} = item, chars = item.chars / item.made.length;
        if (item.emoji) area.unsure += item.emoji * px * px / item.made.length;
        if (kind === 'emoji') {
            holds(made, 'icon');
            continue;
        }
        if (on.unsure || made.ink.unsure) letters.unsure += chars;
        else if (!on.rest) letters.pictures += chars;
        else if (item.lines) {
            const [ink, back] = [rgb(made.ink.rest), rgb(on.rest)], key = `${ink}|${back}|${node.status}`;
            if (!pairs.has(key)) pairs.set(key, {ink, on: back, status: node.status, chars: 0, px: 0, by: new Map()});
            const pair = pairs.get(key), size = item.area / item.made.length;
            if (kind === 'text') pair.chars += chars;
            pair.px += size;
            bump(pair.by, node, size);
        }
        holds(made, kind);
        if (on.blurs && !(on.free > 0)) idle.add(on.blurs);
        // Several colours in one icon can't be judged as one.
        if (!on.behind?.layer || on.unsure || kind === 'icon' && item.inks?.length > 1) continue;
        // Disabled ink is still part of the look, but outside the active contrast test.
        // Don't group uncertain cues with active ones just because their colours match.
        const review = contrastDoubt(item);
        if (review === 'disabled') continue;
        const read = {kind, ink: fact(made.ink), on: fact(on), px, weight, review}, key = JSON.stringify(read);
        if (reads.has(key)) reads.get(key).n++;
        else reads.set(key, {...read, n: 1, where: where(node, index), layer: where(on.behind.layer)});
    }

    // Boxes that differ only in place count once, as on a page of cards. Words matter only among the buttons people see
    // first: the same label on several of them is one choice repeated. Only the grouping leaves the page.
    const labels = new Map(), described = new Map(), inside = item => item.made.slice(0, 1).map(made =>
        ({ink: fact(made.ink), on: fact(onto(made)), px: item.px, weight: item.weight}));
    function traits(about) {
        const {node, kind} = about, {el, s, seen, tag} = node, on = onto(about.fill), region = node.region || 'main';
        const view = inView(seen), inks = list => list.map(made => fact(made.ink)).filter(Boolean);
        // What a menu or dialog covers is the page, not the veil between them.
        let under = about.under.on;
        while (/overlay|panel/.test(kind) && paints[under].node?.veil && paints[under].below) under = paints[under].below;
        const box = {
            kind, region, view, fill: fact(on), under: fact(paints[under]),
            lines: inks(about.lines), rings: inks(about.rings),
            shadows: about.glows.map(({x, y, blur, inset, made}) => ({x, y, blur, inset, rgb: fact(made.ink)}))
        };
        if (node.control !== node) return box;
        holds(about.under, 'control');
        const value = !/^(?:button|field)$/.test(kind) ? '' : tag === 'input' ? getter('HTMLInputElement', 'value')(el) :
            tag === 'textarea' ? getter('HTMLTextAreaElement', 'value')(el) : '';
        // A field shows its value, or else its hint.
        const filled = value || tag === 'select', hint = !filled && kind === 'field' && !!attribute(el, 'placeholder');
        const ink = filled ? colour(s.color) : hint ? colour(styleOf(el, '::placeholder').color) : null;
        const [px, weight] = [parseFloat(s.fontSize), +s.fontWeight];
        const shown = ink ? [{ink: fact(lay(flat(ink), on, node, null)), on: fact(on), px, weight}] : [];
        const label = kind === 'button' && view && region === 'main' ? (value || textOf(el).slice(0, 2000)).trim() : '';
        if (label && !labels.has(label)) labels.set(label, labels.size + 1);
        return {
            ...box, native: about.plain, off: matches(el, ':disabled'), hint,
            review: matches(el, '[aria-disabled=true i]') ? 'aria-disabled' : undefined,
            unread: !!(about.unread || node.generated) || node.pictures > about.icons.length,
            texts: [...about.texts.flatMap(inside).slice(0, 4), ...shown],
            icons: about.icons.flatMap(inside).slice(0, 4), label: labels.get(label) || 0, key: /^(?:.|\d\d)$/u.test(label)
        };
    }
    for (const about of boxes) {
        if (!about.under || !about.fill || covered(about.fill)) continue;
        const box = traits(about), key = JSON.stringify(box);
        if (described.has(key)) described.get(key).n++;
        else described.set(key, {...box, n: 1, where: where(about.node)});
    }

    // Blocks beside each other, by the edges people see: the box if it is painted, otherwise its content.
    const columns = [];
    for (const {kids, worded, tag} of nodes) if (!worded && tag !== 'svg' && kids.length > 1 && columns.length < 400) {
        const row = kids.slice(0, 400).filter(kid => !/^(?:br|span|a|b|i|em|strong|img|button|svg|input)$/.test(kid.tag) &&
            kid.s.display !== 'inline' && !/absolute|fixed/.test(kid.s.position) && kid.s.visibility === 'visible');
        const blocks = row.map(({el, s, box: b}) => {
            const drawn = backed(s) || !none(s.boxShadow) || borders(s).length;
            const pad = side => drawn ? 0 : parseFloat(s[`padding${side}`]) || 0;
            return {el, left: b.x + pad('Left'), right: b.x + b.w - pad('Right'), top: b.y, end: b.y + b.h};
        }).filter(b => b.right - b.left > 24 && b.end - b.top > 8);
        for (const a of blocks) if (blocks.some(b => a !== b && a.top < b.end - 1 && b.top < a.end - 1 &&
            (a.right <= b.left + 1 || b.right <= a.left + 1)))
            columns.push({where: path(a.el), left: short(a.left), right: short(a.right)});
    }

    // Things in the first view: text blocks, pictures and fields. A picture inside a text block belongs to it.
    const corners = b => [b.x, b.y, b.x + b.w, b.y + b.h].map(Math.round).join();
    const wordy = Array.from(blocks.values()).filter(inView), taken = new Set(wordy.map(corners));
    const fresh = b => inView(b) && !taken.has(corners(b)) && taken.add(corners(b));
    const within = (b, o) => o.x - 1 <= b.x && o.y - 1 <= b.y && o.x + o.w + 1 >= b.x + b.w && o.y + o.h + 1 >= b.y + b.h;
    const shown = pictures.filter(b => inView(b) && !wordy.some(o => within(b, o))).filter(fresh);
    if (guessed.some(inView)) cut ||= 'part of the first view isn’t laid out yet';
    if (reads.size > 400 || pairs.size > 500 || described.size > 600 || layers.size > 200)
        cut ||= 'it holds more colours or controls than can be listed';

    return {
        view: {w: view.w, h: view.h}, page: {w: root ? clientWidth(root) : view.w, h: length},
        read: Math.min(read, elements), cut, beyond: length > sheet.h ? sheet.h : null, guessed: guessed.length,
        empty: !painted && !texts.length && !pictures.length && !boxes.length,
        scheme: {declared, dark}, area, drawings, letters, canvases,
        scripts: root ? all(root, 'script:not([type]),script[type=""],script[type=module i],script[type*="script" i]').length : 0,
        colours: listed.slice(0, 500).map(({rgb: ink, px, surface, fill, status, by}) =>
            ({rgb: ink, px: Math.round(px), surface, fill: Math.round(fill), status: Math.round(status), where: sources(ink, by)})),
        pairs: Array.from(pairs.values()).sort((a, b) => b.px - a.px).slice(0, 500)
            .map(({by, ...pair}) => ({...pair, px: Math.round(pair.px), where: sources(pair.ink, by)})),
        patches: Array.from(patches.values()).filter(p => p.px > .005 * screen).sort((a, b) => b.px - a.px).slice(0, 40)
            .map(({rgb: ink, px, node}) => ({rgb: ink, share: short(px / screen), where: where(node)})),
        layers: Array.from(layers).slice(0, 200).map(([node, entry]) => ({where: where(node), ...entry})),
        idle: Array.from(idle).slice(0, 20).map(node => where(node)),
        reads: Array.from(reads.values()).slice(0, 400),
        boxes: Array.from(described.values()).slice(0, 600),
        depths: depths.slice(0, 200).map(({node, what}) => ({what, where: where(node)})), deep: depths.length,
        pictured: pictured.slice(0, 40).map(node => where(node)), undrawn: undrawn.slice(0, 20).map(node => where(node)),
        things: {texts: wordy.length, pictures: shown.length, fields: fields.filter(fresh).length, unloaded},
        hues: Array.from(hues).slice(0, 400).map(key => key.split(',').map(Number)),
        codes: codes.slice(0, 20).map(({node, marks, panel}) =>
            ({where: where(node), marks: fact(marks.ink), panel: fact(panel.ink)})),
        charts: charts.slice(0, 40).map(({node, labels: n, dashed, patterned, tones}) =>
            ({where: where(node), labels: n, dashed, patterned, tones: tones.size})),
        columns: columns.slice(0, 400)
    };
}

// Set `facts.unstyled` if a stylesheet didn't load, and `facts.unscripted` if the page has scripts that weren't run.
// `claims` lists the looks the design claims. `grid` declares {columns, gutter, margin or width} for this view, or a
// list of them with the `view` width each is for. `behind` narrows what can pass behind glass to {lo, hi} colours.
// `asked` holds facts sampled while the browser asks for something, as {'less transparency': facts}. `limits` can be
// the LIMITS of policy.py: the names they share mean the same.
function judgeLook(facts, {claims = [], grid = null, behind = null, asked = {}, limits = {}} = {}) {
    const L = {
        text_ratio: 4.5, ui_ratio: 3, large_pt: 18, bold_pt: 14, bold_weight: 700,
        same_oklab: .02,                                    // how near two colours look the same
        grey_chroma: .02, hue_arc: 30, stray_share: .001,   // monochrome: OKLCH chroma, degrees, share of the area
        fill_chroma: .01, fill_share: .01,                  // a pale tint, and the share of the page that shows it
        glass_opacity: .9, vivid_chroma: .1,                // past these, a page isn't named glass or dark
        accent_limit: 2,                                    // buttons in the strongest fill per view
        dark_share: .5, light_patch: .01, dark_step: 1.1,   // dark: of area and characters, of the view, contrast
        soft_share: .5,                                     // of cards and buttons
        sparse_things: 20, crowded_things: 30,              // minimal
        hue_groups: 2, hue_gap: 30, tint_chroma: .04,       // minimal: groups, degrees between them, chroma of a colour
        dense_things: 80,
        on_grid: .9, off_grid: .5, edge_px: 1, grid_blocks: 6,
        read_share: .5,                                     // of the area, before anything is said about all of it
        ...limits
    };
    // Where a limit comes from. The rest are DesignVerify's own, tried on the pages in the research.
    const step = 'CSS Color 4 calls it one just noticeable difference; this use is ours';
    const SOURCES = {
        text_ratio: 'WCAG 1.4.3', ui_ratio: 'WCAG 1.4.11', accent_limit: 'Apple', same_oklab: step,
        dark_step: 'ours, just under Google’s smallest step of 1.12'
    };
    const basis = key => SOURCES[key] || 'ours', held = key => ({limit: L[key], basis: basis(key)});
    // The rule that tests each claim, as in graph/looks.yaml.
    const CLAIM = {
        glass: 'color-glass-backdrops', monochrome: 'color-one-hue', dark: 'color-dark-paint', soft: 'shape-soft-edges',
        minimal: 'space-minimal-account', flat: 'depth-flat-claim', grid: 'space-column-claim', dense: 'space-dense-claim'
    };
    const UNKNOWN = 'can’t tell';

    // ---------------------------------------------------------------- colours
    const linear = v => v / 255 <= .04045 ? v / 255 / 12.92 : ((v / 255 + .055) / 1.055) ** 2.4;
    const luminance = ([r, g, b]) => .2126 * linear(r) + .7152 * linear(g) + .0722 * linear(b);
    const contrast = (a, b) => {
        const [dark, light] = [luminance(a), luminance(b)].sort((x, y) => x - y);
        return (light + .05) / (dark + .05);
    };
    const oklab = rgb => {
        const [r, g, b] = rgb.map(linear);
        const l = Math.cbrt(.4122214708 * r + .5363325363 * g + .0514459929 * b);
        const m = Math.cbrt(.2119034982 * r + .6806995451 * g + .1073969566 * b);
        const s = Math.cbrt(.0883024619 * r + .2817188376 * g + .6299787005 * b);
        return [.2104542553 * l + .793617785 * m - .0040720468 * s, 1.9779984951 * l - 2.428592205 * m + .4505937099 * s,
                .0259040371 * l + .7827717662 * m - .808675766 * s];
    };
    const alike = (a, b) => {
        const [p, q] = [oklab(a), oklab(b)];
        return Math.hypot(p[0] - q[0], p[1] - q[1], p[2] - q[2]) < L.same_oklab;
    };
    const polar = rgb => {
        const [, a, b] = oklab(rgb);
        return {a, b, chroma: Math.hypot(a, b), hue: (Math.atan2(b, a) * 180 / Math.PI + 360) % 360};
    };
    // Dark enough that white text has more contrast on it than black: (L + 0.05)² < 1.05 × 0.05.
    const isDark = rgb => (luminance(rgb) + .05) ** 2 < 1.05 * .05;
    const hex = rgb => '#' + rgb.map(v => Math.round(v).toString(16).padStart(2, '0')).join('');
    // A colour as rendered now, and as it would be over some background.
    const now = colour => Array.isArray(colour) ? colour : colour?.now;
    const over = (colour, back) => Array.isArray(colour) ? colour :
        back.map((v, i) => Math.min(255, colour.part[i] + (1 - colour.part[3]) * v));

    // ----------------------------------------------------------------- wording
    // Never let rounding put a figure on the limit that it missed.
    const percent = (share, limit) => {
        if (share > 0 && share < .0001) return 'less than 0.01%';
        const text = digits => share > 0 && share < .1 ? +(100 * share).toPrecision(digits) :
            +(100 * share).toFixed(digits - 2);
        return `${share !== limit && text(2) === 100 * limit ? text(4) : text(2)}%`;
    };
    const ratio = (value, limit) => {
        const shown = Number(value.toFixed(2));
        return value < limit && shown >= limit ? `<${limit}:1` : `${shown}:1`;
    };
    const count = (n, one, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;
    const places = n => n > 1 ? `; ${n} places` : '', numberOf = list => list.reduce((sum, {n}) => sum + n, 0);
    // A measured number, with the limit it was held to and where that limit comes from.
    const number = (name, value, test, key) => ({name, value, ...test && {[test]: L[key], basis: basis(key)}});

    const looks = [], findings = [];
    // A wrong look is worse than none. After reading only part of a page, say nothing about the whole of it.
    const {area} = facts, readShare = area.seen / (area.seen + area.pictures + area.unsure || 1);
    const gaps = [
        ...facts.cut ? [facts.cut] : [], ...facts.beyond ? [`it goes on past ${facts.beyond} px`] : [],
        ...facts.guessed ? [`${count(facts.guessed, 'section')} laid out only when someone scrolls there`] : [],
        ...readShare < L.read_share ? [`only ${percent(readShare)} of its area could be read`] : []
    ];
    const partial = gaps.length > 0, unread = partial ? [`The rest of the page: ${gaps.join('; ')}.`] : [];
    // Without its styles, any page looks flat and grey. Only the caller knows whether they loaded.
    const blank = facts.unstyled ? {
        fits: UNKNOWN, says: 'A stylesheet didn’t load.', missing: ['The page with all of its styles.']
    } : facts.empty ? {
        fits: UNKNOWN, says: 'The page is empty.',
        missing: ['Nothing was painted. If scripts build this page, sample it while it runs.']
    } : null;

    // `check` says whether the claim holds. It reports broken rules through `fault`; those count only when the page
    // has the look or claims it. A failed claim is a finding only when the claim was made. `tried` counts what each
    // rule was tested on: silence about a rule means nothing if there was nothing to test. `clear` marks a fit that
    // is worth naming when the design doesn't claim it.
    function judge(look, wanted, check) {
        const claimed = claims.includes(look), faults = [];
        const fault = (status, rule, where, observed, expected, next, numbers) =>
            faults.push({status, rule, look, where, observed, expected, next, ...numbers});
        const {fits, says, numbers = [], breaks = [], missing = [], tried = {}, clear = false, ...claim} =
            blank || check(fault);
        looks.push({
            look, claimed, fits, clear: clear && fits === 'yes', says, numbers, breaks: breaks.slice(0, 40), missing, tried
        });
        if (claimed && fits !== 'yes') findings.push({
            status: fits === UNKNOWN ? 'UNKNOWN' : claim.status || 'FAIL', rule: CLAIM[look], look,
            where: breaks[0]?.where || 'document', ...breaks.length > 1 && {places: [...new Set(breaks.map(({where}) => where))].slice(0, 40)},
            observed: says, expected: wanted,
            next: fits === UNKNOWN ? missing.join(' ') :
                `${claim.next} A failed claim means the label is wrong, not that the page is bad.`
        });
        if (claimed || fits === 'yes') findings.push(...faults);
    }

    // ------------------------------------------------------------------- glass
    // If anything can pass behind, the two ends decide it, as long as the ink keeps its own colour (theorem
    // glass_worst_between). Ink that is see-through too changes with what is behind, so also try strong colours and
    // mid tones. A gradient that keeps still shows only its own colours, so try those.
    const CORNERS = [0, 1, 2, 3, 4, 5, 6, 7].map(n => [n & 1, n >> 1 & 1, n >> 2 & 1]);
    const MIDDLES = [.25, .5, .75].map(t => [t, t, t]);
    function against(ink, on) {
        const narrow = behind && !on.among, steady = Array.isArray(ink) || ink.part[3] > 1 - 1e-4;
        const lo = narrow ? on.lo.map((v, i) => Math.max(v, behind.lo[i])) : on.lo;
        const hi = narrow ? on.hi.map((v, i) => Math.min(v, behind.hi[i])) : on.hi;
        const tries = steady ? [CORNERS[0], CORNERS[7]] : [...CORNERS, ...MIDDLES];
        const spots = (on.among || tries.map(at => at.map((t, i) => lo[i] + (hi[i] - lo[i]) * t))).map(back => {
            const [front, ground] = [over(ink, back), over(on, back)];
            return {back, tone: luminance(ground), ratio: contrast(front, ground)};
        });
        const least = by => spots.reduce((a, b) => by(b) < by(a) ? b : a);
        const ends = [least(spot => spot.tone), least(spot => -spot.tone)], worst = least(spot => spot.ratio);
        // Ink between the darkest and lightest results meets a background of its own tone somewhere, and vanishes.
        const tone = luminance(over(ink, lo)), lost = steady && tone > ends[0].tone && tone < ends[1].tone;
        const name = ({back}) => ({'0,0,0': 'black', '255,255,255': 'white'})[back] || hex(back);
        return {
            ratio: lost ? 1 : worst.ratio, lost, over: name(worst),
            ends: ends.map(end => ({over: name(end), ratio: end.ratio}))
        };
    }
    const need = ({kind, px, weight}) => kind === 'icon' || !px || px * .75 >= L.large_pt ||
        px * .75 >= L.bold_pt && weight >= L.bold_weight ? 'ui_ratio' : 'text_ratio';
    // The least opacity at which the same tint and ink pass, in whole percent, painted in 255ths as Chrome does.
    function enough({ink, on, limit}) {
        const alpha = on.part?.[3];
        if (!Array.isArray(ink) || !(alpha > 0)) return null;
        for (let k = Math.floor(alpha * 100) + 1; k <= 100; k++) {
            const part = on.part.map(v => v * Math.round(k * 2.55) / 255 / alpha);
            if (against(ink, {...on, part}).ratio >= limit) return k;
        }
        return null;
    }

    // Controls that nothing inside may give away: a field, a switch, a slider or a button without a label.
    const bare = facts.boxes.filter(box => /^(?:field|switch|slider|button)$/.test(box.kind) && !box.native &&
        !box.off && box.fill && box.under);
    // `at` turns a colour into the one it has over some background.
    const readable = (box, at) => [...box.texts, ...box.icons.map(icon => ({...icon, kind: 'icon'}))].some(cue =>
        cue.ink && cue.on && contrast(at(cue.ink), at(cue.on)) >= L[need(cue)]);
    // The strongest edge that isn't a blurred shadow: the fill against its surroundings, or a line against either.
    function edge(box, lines, at) {
        const [fill, under] = [at(box.fill), at(box.under)];
        const drawn = lines.map(at).flatMap(line => [contrast(line, under), contrast(line, fill)]);
        return Math.max(contrast(fill, under), ...drawn);
    }

    judge('glass', 'see-through layers that hold text, an icon or a control', fault => {
        const {layers, idle} = facts, requests = Object.entries(asked);
        const reads = facts.reads.filter(read => read.ink && read.on)
            .map(read => ({...read, ...held(need(read)), ...against(read.ink, read.on)}));
        for (const read of reads) if (read.ratio < read.limit) {
            const {kind, ends, n, limit} = read, least = enough(read), opacity = read.on.part[3];
            const each = ends.map(end => `${ratio(end.ratio)} over ${end.over}`).join(', ');
            const next = [least === null ? 'Change its colour or the layer’s: more opacity won’t help.' :
                `Make the layer at least ${least}% opaque, or change its colour.`];
            if (opacity <= .45 && limit >= 4.5 && ends[0].over === 'black' && ends[1].over === 'white')
                next.push('At 45% or less, no colour of ordinary text can pass.');
            if (read.on.why !== 'gradient')
                next.push('If only some colours can pass behind, test the darkest and the lightest of them.');
            fault(read.review ? 'REVIEW' : 'FAIL', 'color-glass-backdrops', read.where, `${kind} on glass: ` +
                (read.lost ? `some background hides it (${each})` : `${ratio(read.ratio, limit)} over ${read.over}`) +
                places(n),
                `at least ${limit}:1 over ${ends.map(end => end.over).join(' and over ')}`, next.join(' '), {
                    ratio: read.ratio, limit, basis: read.basis, over: read.over, opacity, review: read.review,
                    needed_opacity: least && least / 100
                });
        }
        for (const box of bare.filter(one => one.under.part && !one.unread)) {
            const worst = Math.min(...(box.under.among || [box.under.lo, box.under.hi]).map(back => {
                const at = colour => over(colour, back);
                return readable(box, at) ? Infinity : edge(box, [...box.lines, ...box.rings], at);
            }));
            if (worst < L.ui_ratio) fault(box.review ? 'REVIEW' : 'FAIL', 'color-glass-backdrops', box.where,
                `${box.kind} on glass: its edge is ${ratio(worst, L.ui_ratio)} at worst${places(box.n)}`,
                `an edge of at least ${L.ui_ratio}:1 over the darkest and lightest backgrounds`,
                'Give it a border or fill that stands out over both, or a readable label inside.',
                {ratio: worst, review: box.review, ...held('ui_ratio')});
        }
        for (const [name, sample] of requests) for (const layer of sample.layers.slice(0, 40))
            fault('FAIL', 'depth-glass-solid', layer.where, `still see-through when the browser asks for ${name}`,
                'a solid layer', 'Use the same tint without transparency or a backdrop filter. Text that is safe over ' +
                'black and white on the glass stays safe on it.');
        const blended = facts.letters.unsure > 0;
        return {
            fits: layers.length ? 'yes' : partial || idle.length || blended ? UNKNOWN : 'no',
            says: !layers.length ? 'No see-through layer holds text, an icon or a control here.' :
                `${count(layers.length, 'see-through layer holds', 'see-through layers hold')} text, icons or controls.`,
            numbers: [number('see-through layers', layers.length), number('colour pairs tested on them', reads.length),
                      ...reads.length ? [number('lowest contrast', Math.min(...reads.map(read => read.ratio)))] : []],
            // At 96% or so, nobody sees what passes behind.
            clear: reads.some(({kind, on}) => kind === 'text' && on.part[3] < L.glass_opacity + .005),
            tried: {'color-glass-backdrops': reads.length, 'depth-glass-solid': layers.length * requests.length},
            // The bar, menu or dialog that uses glass may not be open in this state.
            status: 'REVIEW', next: 'Open the menus, bars and dialogs that use glass and repeat, or drop the claim.',
            missing: [
                ...unread,
                ...blended ? ['Text that is blended with what is behind it. Check it in a screenshot.'] : [],
                // A blur over flat colour does nothing, so the design must expect something else to pass.
                ...idle.length ? [`What can pass behind the blurred layer at ${idle[0]}. It’s only flat colour now.`] : [],
                ...layers.length && !requests.length ? ['Whether the glass turns solid on request. Sample again while the ' +
                    'browser asks for less transparency, then for more contrast.'] : []
            ]
        };
    });

    // -------------------------------------------------------------- monochrome
    // Smoothed letters fade into what is under them. Each shade on the way has a hue of its own, until it looks grey.
    const FADE = [.05, .15, .25, .35, .45, .55, .65, .75, .85, .95];
    const kept = `at most ${percent(L.stray_share)} of the painted area outside one ${L.hue_arc}° range of hue`;
    judge('monochrome', kept, fault => {
        const {seen, unsure, pictures} = facts.area, total = seen + facts.drawings;
        const sum = (list, key) => list.reduce((px, entry) => px + (entry[key] || 0), 0);
        // Colours that only mark errors or status don't decide the label, so they're counted apart.
        const inks = [
            ...facts.colours.map(row => ({row, fill: row.fill, px: row.px - row.status, marked: row.status, ...polar(row.rgb)})),
            ...facts.pairs.flatMap(row => FADE.map(t => {
                const px = row.px / FADE.length, shade = row.ink.map((v, i) => row.on[i] + (v - row.on[i]) * t);
                return {row, px: row.status ? 0 : px, marked: row.status ? px : 0, ...polar(shade)};
            }))
        ];
        // Text of a pale tint looks grey. A large fill shows its tint, but as a second colour only beside another one.
        const pale = inks.filter(({chroma, fill}) => fill > 0 && chroma > L.fill_chroma && chroma <= L.grey_chroma);
        const large = pale.filter(({fill}) => fill >= L.fill_share * total);
        const paired = large.filter(one => large.some(other => Math.hypot(one.a - other.a, one.b - other.b) >= L.same_oklab));
        const coloured = [...inks.filter(({chroma}) => chroma > L.grey_chroma), ...paired].sort((a, b) => a.hue - b.hue);
        const turn = (hue, start) => (hue - start + 360) % 360, near = start => entry => turn(entry.hue, start) <= L.hue_arc;
        // The best range starts at a hue that is on the page (theorem arc_can_start_at_a_hue).
        const n = coloured.length;
        let best = 0, most = 0;
        for (let from = 0, to = 0, px = 0; from < n; px -= coloured[from++].px) {
            while (to < from + n && near(coloured[from].hue)(coloured[to % n])) px += coloured[to++ % n].px;
            if (px > most) [best, most] = [coloured[from].hue, px];
        }
        const strays = coloured.filter(entry => !near(best)(entry)), all = sum(coloured, 'px') / total;
        const share = sum(strays, 'px') / total, marked = sum(strays, 'marked') / total, blind = unsure / (total + unsure);
        const grey = all <= L.stray_share, mixed = share > L.stray_share;
        const vague = blind > L.stray_share || partial || facts.undrawn.length > 0;
        // The unread rest of a page could still bring the share down.
        const sure = !partial || sum(strays, 'px') > L.stray_share * facts.page.h * facts.view.w;

        const {boxes, charts} = facts;
        const markedOff = b => b.off || b.review === 'aria-disabled';
        const solid = boxes.filter(b => b.kind === 'button' && b.view && b.region === 'main' && !markedOff(b) && !b.key)
            .filter(b => now(b.fill) && now(b.under))
            .map(b => ({...b, strength: contrast(now(b.fill), now(b.under))}))
            .filter(b => b.strength >= L.ui_ratio).sort((a, b) => b.strength - a.strength);
        // The same words on many buttons, as on product cards, are one choice.
        const top = solid.filter(b => alike(now(b.fill), now(solid[0].fill))), named = top.filter(b => b.label);
        const choices = new Set(named.map(b => b.label)).size + numberOf(top.filter(b => !b.label));
        if (choices > L.accent_limit) fault('REVIEW', 'state-primary-actions', solid[0].where,
            `${choices} different buttons share the strongest fill in this view`,
            `at most ${L.accent_limit}, outside headers, dialogs and side panels`,
            'Keep the strongest fill for the main action and outline the rest. Equal choices, such as answers, may match.',
            {count: choices, ...held('accent_limit')});
        const cues = b => [b.texts[0]?.ink || b.icons[0]?.ink, b.fill, b.lines[0] || b.rings[0]].map(now);
        const twins = (a, b) => {
            const other = cues(b);
            return a.kind === b.kind &&
                cues(a).every((ink, i) => ink && other[i] ? alike(ink, other[i]) : !ink && !other[i]);
        };
        const controls = boxes.filter(b => /^(?:button|field|switch)$/.test(b.kind));
        const idle = controls.filter(b => markedOff(b) && !b.icons.length && !b.unread);
        for (const b of controls) if (!markedOff(b) && idle.some(other => twins(b, other)))
            fault('REVIEW', 'state-quiet-disabled', b.where,
                `looks the same as a ${b.kind} marked disabled${places(b.n)}`,
                `text, fill or border that differs by ${L.same_oklab} or more in OKLab, or another cue`,
                'Give the unavailable one a lock, a label or a reason, or make this one stronger.', held('same_oklab'));
        for (const {where, tones, labels, dashed, patterned} of charts) if (tones > 1 && !dashed && !patterned)
            fault('REVIEW', 'color-tone-series', where,
                `a chart in ${tones} tones, without dashes or patterns, and ${count(labels, 'label')}`,
                'a label, marker, line style or pattern for every series',
                'Check that each series can be told apart without its tone.', {tones, labels});

        // Never call a tinted page grey, or one hue if a tint lies outside that hue.
        const main = grey && !large.length ? 'grey, black and white' : 'one hue', other = grey ? all : share;
        const faint = grey && !large.length ? sum(pale, 'fill') / total : 0;
        const tinted = coloured.length ? sum(large.filter(entry => !coloured.includes(entry) && !near(best)(entry)), 'fill') / total : 0;
        const list = (word, ...parts) => parts.some(Boolean) ? `, ${word} ${parts.filter(Boolean).join(' and ')}` : '';
        const read = `${vague ? 'what was read' : 'the page'} is ${main}` +
            list('with', other && `${percent(other)} in other colours`, faint > L.stray_share && `${percent(faint)} in faint tints`) +
            list('apart from', tinted && `faintly tinted fills on ${percent(tinted)}`, marked && `${percent(marked)} that marks errors or status`) + '.';
        const apart = pictures > facts.drawings || facts.things.unloaded ? 'Apart from its pictures, ' : '';
        // Name every element that strays, even under the limit.
        const astray = new Map([...facts.colours, ...facts.pairs].map(row => [row, 0]));
        for (const {row, px, marked: status} of grey ? coloured : strays) astray.set(row, astray.get(row) + (px || status));
        return {
            fits: total && mixed && sure ? 'no' : !total || mixed || vague ? UNKNOWN : 'yes',
            says: !total ? 'No plain area could be read.' :
                mixed ? `${percent(share, L.stray_share)} of the painted area falls outside one range of hue.` :
                apart ? apart + read : read[0].toUpperCase() + read.slice(1),
            numbers: [number('stray share', share, 'max', 'stray_share'), number('coloured share', all),
                      number('share that marks errors or status', marked), number('share that wasn’t read', blind)],
            // Near the limit, smoothed text can tip a page either way.
            clear: other <= L.stray_share / 2 && !tinted,
            tried: {'color-one-hue': total ? 1 : 0, 'state-quiet-disabled': idle.length, 'color-tone-series': charts.length},
            breaks: Array.from(astray).filter(([, px]) => px > 0).sort((a, b) => b[1] - a[1]).flatMap(([{rgb, ink = rgb, where: places}, px]) => places.map(where =>
                ({where, observed: `${hex(ink)}, ${percent(px / total)} of the area`}))),
            next: 'Change those colours or drop the claim. Logos and colours that only mark errors or status don’t count: ' +
                'name them as exceptions, and give messages an alert or status role.',
            missing: [
                ...unread,
                ...facts.canvases ? ['A canvas isn’t read. If it draws a chart, look at its colours.'] : [],
                ...facts.undrawn.length ? [`Part of the drawing at ${facts.undrawn[0]} couldn’t be read. Look at its colours.`] : [],
                ...blind > L.stray_share ? [`${percent(blind)} of the area is blended, filtered or emoji. Check its ` +
                    'colours in a screenshot.'] : [],
                ...total || unsure ? [] : ['Anything outside the pictures.']
            ]
        };
    });

    // -------------------------------------------------------------------- dark
    judge('dark', 'a page that is mostly dark, with mostly light text', fault => {
        const {seen, unsure} = facts.area, sum = (list, key) => list.reduce((total, entry) => total + entry[key], 0);
        const dark = facts.colours.filter(entry => isDark(entry.rgb)), surfaces = sum(dark, 'surface'), chars = sum(facts.pairs, 'chars');
        const light = sum(facts.pairs.filter(pair => luminance(pair.ink) > luminance(pair.on)), 'chars');
        const hidden = facts.letters.unsure + facts.letters.pictures, half = L.dark_share;
        // Leave room for what wasn't read: both ends of the possible range must fall on the same side.
        const span = (part, whole, blind) => [part, part + blind].map(n => n / (whole + blind || 1));
        const area = span(surfaces, seen, unsure), text = span(light, chars, hidden);
        const low = area[1] < half || text[1] < half;
        const fits = !(seen + unsure) || !(chars + hidden) || partial ? UNKNOWN : low ? 'no' :
            area[0] >= half && text[0] >= half ? 'yes' : UNKNOWN;
        const menus = facts.boxes.filter(b => /^(?:overlay|panel)$/.test(b.kind));
        for (const box of menus) {
            const [fill, under] = [now(box.fill), now(box.under)];
            if (!fill || !under || !isDark(under)) continue;
            const lines = [...box.lines, ...box.rings].map(now).filter(Boolean);
            const best = Math.max(...[fill, ...lines].map(ink => contrast(ink, under)));
            // Something that only looks like a menu needs a person to say what it is.
            if (best <= L.dark_step) fault(box.kind === 'overlay' ? 'FAIL' : 'REVIEW', 'depth-dark-edges', box.where,
                `its fill and border reach ${ratio(best)} against the ${hex(under)} beneath` +
                (box.shadows.length ? '; its shadow doesn’t count' : '') + places(box.n),
                `a fill or border more than ${L.dark_step}:1 from what is beneath`,
                'Use a lighter fill or a border. On a dark surface a shadow or a dimmed page barely shows.',
                {ratio: best, ...held('dark_step')});
        }
        if (!facts.scheme.declared) fault('FAIL', 'color-dark-paint', 'html', 'no dark color-scheme declared',
            'color-scheme: dark on the root element',
            'Declare it, so that the first paint, scrollbars and form controls are dark too.');
        const patches = facts.patches.filter(patch => !isDark(patch.rgb));
        for (const {rgb, share, where} of patches) if (share > L.light_patch)
            fault('REVIEW', 'color-dark-paint', where,
                `a light ${hex(rgb)} area covers ${percent(share, L.light_patch)} of the view`,
                `no light area over ${percent(L.light_patch)} of the view`,
                'Darken it, unless light is the content, as in a photo, a document preview or a barcode.',
                {share, ...held('light_patch')});
        for (const {where, marks, panel} of facts.codes)
            if (now(marks) && now(panel) && luminance(now(marks)) > luminance(now(panel)))
                fault('REVIEW', 'color-barcode-polarity', where, 'looks like a barcode with light marks on a dark panel',
                    'dark marks on a light panel, with a light margin',
                    'Keep the code dark on light in every theme. Scan a screenshot with the readers people will meet.');
        const first = 'What shows while the page loads. Record it from navigation until two seconds after loading.';
        const vague = chars + hidden ? 'Too much of the page is blended or over pictures. Judge it from a screenshot.' :
            'Text to compare with its background. There is none.';
        return {
            fits, says: `${percent(area[0], half)} of the area is dark and ${percent(text[0], half)} of characters are ` +
                'lighter than what is under them.',
            numbers: [number('dark share of the area', area[0], 'min', 'dark_share'),
                      number('light share of the characters', text[0], 'min', 'dark_share'),
                      number('share of the area that wasn’t read', area[1] - area[0]),
                      number('share of the characters that wasn’t read', text[1] - text[0])],
            // People call a page of strong red red, however dark it is.
            clear: sum(dark.filter(entry => polar(entry.rgb).chroma <= L.vivid_chroma), 'surface') >= half * (seen + unsure),
            tried: {'color-dark-paint': 1, 'depth-dark-edges': menus.length, 'color-barcode-polarity': facts.codes.length},
            breaks: patches.map(({rgb, share, where}) => ({where, observed: `${hex(rgb)}, ${percent(share)} of the view`})),
            next: 'Sample the dark theme, or say that the design has none.',
            missing: [...unread, ...fits === 'yes' ? [first] : fits === 'no' ? [] : [vague]]
        };
    });

    // -------------------------------------------------------------------- soft
    judge('soft', 'most cards and buttons share their parent’s fill and are drawn by a light and a dark shadow', fault => {
        const parts = facts.boxes.filter(b => /^(?:card|button)$/.test(b.kind) && !b.native).map(b => {
            const [fill, under] = [now(b.fill), now(b.under)], {shadows} = b;
            if (!fill || !under) return {...b, soft: null};
            const plain = alike(fill, under) && [...b.lines, ...b.rings].map(now).every(line => line && alike(line, fill));
            const tone = ({rgb}) => Math.sign(luminance(now(rgb) || fill) - luminance(fill));
            const paired = shadows.some(a => tone(a) > 0 && shadows.some(c =>
                tone(c) < 0 && a.inset === c.inset && a.x * c.x + a.y * c.y < 0));
            // A box that only repeats its parent's fill isn't a card at all.
            return plain && !shadows.length && b.kind === 'card' ? null : {...b, soft: plain && paired};
        }).filter(Boolean);
        const [soft, vague] = [true, null].map(kind => numberOf(parts.filter(b => b.soft === kind))), all = numberOf(parts);
        // As with shadows off. Forced colours remove them, rings included.
        for (const box of bare.filter(b => now(b.fill) && now(b.under) && b.lines.every(now))) {
            const best = edge(box, box.lines, now), named = readable(box, colour => now(colour) || [0, 0, 0]);
            if (best >= L.ui_ratio || named && !box.hint) continue;
            fault(named || box.unread || box.review ? 'REVIEW' : 'FAIL', 'shape-soft-edges', box.where,
                `without its shadows, the edge of this ${box.kind} is ${ratio(best, L.ui_ratio)}` +
                (named ? '; only its hint shows where it is' : box.unread ? '; part of it wasn’t read' : '') + places(box.n),
                `a border, fill or icon of at least ${L.ui_ratio}:1 that isn’t a shadow`,
                'Add one. Shadows fade into the page, and forced colours remove them.', {ratio: best, review: box.review, ...held('ui_ratio')});
        }
        const most = n => all > 0 && n >= all * L.soft_share;
        const fits = partial ? UNKNOWN : most(soft) ? 'yes' : most(soft + vague) ? UNKNOWN : 'no';
        const pictured = `${count(vague, 'card or button', 'cards or buttons')} over pictures. Look at a screenshot.`;
        return {
            fits, says: !all ? 'There are no cards or buttons.' : `${soft} of ${all} cards and buttons ` +
                `${soft === 1 ? 'is' : 'are'} drawn only by a light and a dark shadow.`,
            numbers: [number('soft share of cards and buttons', all ? soft / all : 0, 'min', 'soft_share'),
                      number('cards and buttons', all)],
            clear: soft > 1, tried: {'shape-soft-edges': all},
            breaks: parts.filter(b => !b.soft).map(b =>
                ({where: b.where, observed: (b.soft === null ? 'over a picture' : `an ordinary ${b.kind}`) + places(b.n)})),
            next: 'Give cards and buttons the fill of what they sit on and a light and a dark shadow, or drop the claim.',
            missing: [...unread, ...fits === UNKNOWN && vague ? [pictured] : []]
        };
    });

    // ------------------------------------------------------- minimal and dense
    const {texts, pictures, fields, unloaded} = facts.things, things = texts + pictures + fields;
    // An image that didn't load and has no size still belongs to the view.
    const most = things + unloaded, tally = unloaded ? `${things} to ${most} things` : count(things, 'thing');
    judge('minimal', 'everything the task needs, and nothing else', () => {
        const tinted = facts.hues.map(polar).filter(({chroma}) => chroma > L.tint_chroma).map(({hue}) => hue)
            .sort((a, b) => a - b);
        const gaps = tinted.filter((hue, i) => (tinted[(i + 1) % tinted.length] - hue + 360) % 360 > L.hue_gap).length;
        const groups = gaps || Math.min(tinted.length, 1), many = groups > L.hue_groups;
        const sparse = things > L.crowded_things || many ? 'too much to look sparse' :
            most <= L.sparse_things ? 'sparse' : 'neither sparse nor crowded';
        return {
            fits: UNKNOWN, says: `${tally} in the first view and ${count(groups, 'group')} of hues: ${sparse}. ` +
                'That says nothing about what people need.',
            numbers: [number('things in the first view', things, 'max', 'sparse_things'),
                      number('groups of hues', groups, 'max', 'hue_groups')],
            missing: ['A list of what people need here, written by someone who hasn’t seen the page, and which elements ' +
                      'meet each need. Then hide each element once: if every need is still met, it is spare.']
        };
    });
    judge('dense', `at least ${L.dense_things} things in the first 1280 × 800 px`, () => {
        const sized = facts.view.w === 1280 && facts.view.h === 800, enough = things >= L.dense_things;
        return {
            fits: !sized ? UNKNOWN : enough ? 'yes' : most >= L.dense_things || facts.cut ? UNKNOWN : 'no',
            says: `${tally} in the first view: ${count(texts, 'text block')}, ${count(pictures, 'picture')} and ` +
                `${count(fields, 'field')}.`,
            numbers: [number('things in the first view', things, 'min', 'dense_things')],
            tried: {'space-dense-claim': sized ? 1 : 0},
            next: 'Bring in what people compare next, or set the density to regular.',
            missing: !sized ? [`A view of 1280 × 800 px. This one is ${facts.view.w} × ${facts.view.h}.`] : enough ? [] : [
                ...unloaded ? [`${count(unloaded, 'image')} that didn’t load and set no size.`] : [],
                ...facts.cut ? unread : []
            ]
        };
    });

    // ---------------------------------------------------------- flat and grid
    judge('flat', 'no offset or blurred shadow, gradient, bevel or text shadow', () => {
        const {deep, depths, pictured} = facts, kinds = [...new Set(depths.map(({what}) => what))];
        const drawn = `${count(pictured.length, 'control or panel', 'controls or panels')} drawn by pictures, starting at ` +
            `${pictured[0]}. Look for shading in them.`;
        return {
            fits: deep ? 'no' : pictured.length || partial ? UNKNOWN : 'yes',
            says: deep ? `${count(deep, 'effect')} of drawn depth: ${kinds.join(', ')}.` :
                'It has 0 shadows, gradients, bevels and text shadows.',
            numbers: [{name: 'effects of drawn depth', value: deep, max: 0, basis: 'what flat means'}],
            tried: {'depth-flat-claim': 1},
            breaks: depths.map(({where, what}) => ({where, observed: what})),
            next: 'Swap them for a solid edge, a fill or space, or drop the claim. A colour scale that encodes data ' +
                'doesn’t count: name it as an exception.',
            missing: deep ? [] : [...unread, ...pictured.length ? [drawn] : []]
        };
    });
    const wanted = `at least ${percent(L.on_grid)} of side-by-side blocks on the declared columns, and under ` +
        `${percent(L.off_grid)} on two other counts`;
    judge('grid', wanted, () => {
        const {columns: blocks, view, page} = facts, plans = [grid].flat().filter(Boolean);
        const plan = plans.find(one => !one.view || one.view === view.w);
        if (!plan) return {
            fits: UNKNOWN,
            says: plans.length ? `No grid is declared for a view ${view.w} px wide.` : 'No column grid is declared.',
            missing: ['The columns, gutter and margin for this width. Don’t guess them from the page: the same edges can ' +
                      'fit several grids.']
        };
        const {columns: n, gutter = 0, margin} = plan, span = plan.width ?? page.w - 2 * (margin ?? 0);
        const left = margin ?? (page.w - span) / 2;
        if (!(Number.isInteger(n) && n > 1 && gutter >= 0 && (span + gutter) / n > gutter)) return {
            fits: UNKNOWN, says: 'The declared grid has no room for its columns.',
            missing: ['A whole number of columns, at least two, that fit between the margins.']
        };
        const fit = k => {
            const pitch = (span + gutter) / k, near = d => Math.abs(d - Math.round(d / pitch) * pitch) <= L.edge_px;
            return blocks.map(b => near(b.left - left) && near(b.right + gutter - left));
        };
        const share = list => list.filter(Boolean).length / (list.length || 1);
        // Counts that neither divide nor multiply the declared one, so that its own halves and thirds don't fit them.
        const others = [n - 2, n - 4, n - 1, n + 1, n + 3].filter(k => k > 1 && n % k && k % n).slice(0, 2);
        const on = fit(n), own = share(on), rest = others.map(k => share(fit(k))), few = blocks.length < L.grid_blocks;
        const blurred = rest.some(v => v >= L.off_grid);
        return {
            fits: few || partial || own >= L.on_grid && blurred ? UNKNOWN : own < L.on_grid ? 'no' : 'yes',
            says: `${percent(own, L.on_grid)} of ${count(blocks.length, 'side-by-side block')} fit ${n} columns, ` +
                `${rest.map((v, i) => `${percent(v, L.off_grid)} fit ${others[i]}`).join(' and ')}.`,
            numbers: [number(`share on ${n} columns`, own, 'min', 'on_grid'),
                      ...rest.map((v, i) => number(`share on ${others[i]} columns`, v, 'max', 'off_grid')),
                      number('side-by-side blocks', blocks.length, 'min', 'grid_blocks')],
            breaks: blocks.filter((_, i) => !on[i])
                .map(b => ({where: b.where, observed: `from ${b.left} to ${b.right} px`})),
            next: 'Move those edges to a column line, or drop the claim.',
            missing: [
                ...unread,
                ...few ? [`At least ${L.grid_blocks} blocks side by side.`] : own >= L.on_grid && blurred ?
                    ['Proof that it is this grid: the same blocks also fit another number of columns.'] : []
            ]
        };
    });

    // A claim can fail without the page being defective. Neither a missing view nor
    // appearance alone establishes an exception to a requirement.
    for (const row of findings) {
        const {status, look, observed, review} = row;
        row.disposition = status === 'FAIL' ? 'violation' : 'unresolved';
        if (review === 'inactive') {
            row.disposition_reason = 'The linked control may be inactive, but its label may still convey necessary information.';
            row.next = 'Check whether the label is needed independently and test the enabled state. If needed: ' + row.next;
        } else if (review === 'aria-disabled' || review === 'decoration') {
            row.disposition_reason = review === 'aria-disabled' ?
                'aria-disabled alone does not show that keyboard and pointer activation are blocked.' :
                'aria-hidden alone does not establish that the cue is purely decorative.';
            row.next = (review === 'aria-disabled' ? 'Test actual operability. If active: ' :
                'Check whether the cue conveys information. If needed: ') + row.next;
        } else {
            const why = status === 'FAIL' ? `The ${look} requirement was not met` :
                status === 'UNKNOWN' ? `Insufficient evidence for the ${look} claim` : `Needs verification for the ${look} look`;
            row.disposition_reason = `${why}: ${observed}${/[.!?]$/.test(observed) ? '' : '.'}`;
        }
    }
    return {looks, findings, limits: L, unscripted: !!facts.unscripted};
}

// The looks that a page plainly has: as it opens, then dark if it can also turn dark. It leaves out minimal, flat, grid
// and dense, which a page can fit by accident. Each argument is what judgeLook made of one colour scheme. Leave out
// `night` if there is only one.
function pageLooks(day, night) {
    const has = ({looks}) => looks.filter(({clear}) => clear).map(({look, says}) => ({look, says}));
    const looks = has(day), dark = night && has(night).find(({look}) => look === 'dark');
    if (dark && !looks.some(({look}) => look === 'dark')) looks.push({...dark, says: `In its dark scheme, ${dark.says}`});
    return looks.map(({look, says}) => ({look, says: day.unscripted ? `Without its scripts: ${says}` : says}));
}
