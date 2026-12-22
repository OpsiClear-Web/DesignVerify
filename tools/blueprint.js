// One rendering in the CLI's isolated world or an inert preview. Keep DOM
// references here; return only the allowlisted records at the end. `trace` lets
// a caller in the same page see which nodes became each block. It can't cross
// the CLI's JSON boundary, and no page text enters the returned blueprint.
// `fields` records enabled form fields as blocks. Saved blueprints omit them.
function extractBlueprint(win, {trace, fields: keepFields = false} = {}) {
    const {document, DOMRect, innerWidth, innerHeight, Node} = win;
    const getComputedStyle = win.getComputedStyle.bind(win);
    const screen = new DOMRect(0, 0, innerWidth, innerHeight), range = document.createRange();
    const omissions = new Set(), nodes = [], styles = [], items = [];
    const media = 'iframe,frame,object,embed,img,video,audio,canvas,svg,math,input[type=image i]';
    const buttons = 'input:is([type=button i],[type=submit i],[type=reset i])';
    const fields = `input:not(${buttons}),textarea,select,[contenteditable]:not([contenteditable=false i]),` +
        '[role=textbox i],[role=combobox i],[role=checkbox i],[role=switch i],[role=radio i],[role=slider i]';
    const actions = `button,summary,[role=button i],${buttons}`;
    const limit = () => omissions.add('limit');
    const paint = () => omissions.add('unsupported paint');
    const structure = () => omissions.add('unsupported structure');
    const transparent = value => /^rgba\(\d+, \d+, \d+, 0\)$/.test(value);
    const visible = el => el.checkVisibility({checkOpacity: true, checkVisibilityCSS: true, contentVisibilityAuto: true});
    const validType = s => parseFloat(s.fontSize) > 0 && parseFloat(s.fontSize) <= 4096;
    let visited = 0, samples = 0;

    function colour(value) {
        if (transparent(value)) return null;
        const rgb = /^rgb\((\d{1,3}), (\d{1,3}), (\d{1,3})\)$/.exec(value);
        if (rgb) return '#' + rgb.slice(1).map(n => Number(n).toString(16).padStart(2, '0')).join('');
        paint();
        return null;
    }
    function paper(s) {
        if (s.backgroundImage === 'none' && s.backgroundClip !== 'text' && !s.boxShadow.includes('inset'))
            return colour(s.backgroundColor);
        paint();
        return null;
    }
    function family(s) {
        const match = /(?:^|, )"?(monospace|ui-monospace|courier(?: new)?|consolas|menlo|serif|ui-serif|times(?: new roman)?|georgia|sans-serif|ui-sans-serif|system-ui|arial|helvetica)"?(?=,|$)/i.exec(s.fontFamily);
        if (!match) paint();
        else if (/^(mono|ui-mono|courier|consolas|menlo)/i.test(match[1])) return 'mono';
        else if (/^(serif|ui-serif|times|georgia)/i.test(match[1])) return 'serif';
        return 'sans';
    }
    function length(value) {
        const px = value.endsWith('px') ? Number(value.slice(0, -2)) : NaN;
        if (px >= 0 && px <= 1e7) return px;
        if (Number.isFinite(px)) limit(); else paint();
        return 0;
    }
    function alignment(s) {
        const value = s.textAlign.replace(/^-webkit-/, '');
        if (value === 'center') return 'center';
        if (value === 'end') return 'end';
        if (value === 'right' || value === 'left') return (value === 'right') === (s.direction === 'rtl') ? 'start' : 'end';
        if (value !== 'start') structure();
        return 'start';
    }

    function onscreen(r) {
        if (!(r.width > 0 && r.height > 0)) return false;
        if (!(r.left < screen.right && r.right > 0 && r.top < screen.bottom && r.bottom > 0)) {
            omissions.add('offscreen');
            return false;
        }
        if (Math.abs(r.x) <= 1e7 && Math.abs(r.y) <= 1e7 && r.width <= 1e7 && r.height <= 1e7) return true;
        limit();
        return false;
    }
    function union(a, b) {
        if (!a) return b;
        const x = Math.min(a.left, b.left), y = Math.min(a.top, b.top);
        return new DOMRect(x, y, Math.max(a.right, b.right) - x, Math.max(a.bottom, b.bottom) - y);
    }
    // Test a visible fragment, not the centre of an arbitrarily long wrapped
    // paragraph. This also excludes clipped screen-reader text and covered boxes.
    function exposed(el, s, r, control) {
        if (s.pointerEvents === 'none') return !control;
        const x = (Math.max(0, r.left) + Math.min(screen.right, r.right)) / 2;
        const y = (Math.max(0, r.top) + Math.min(screen.bottom, r.bottom)) / 2;
        const hit = document.elementFromPoint(x, y);
        if (hit === el || (control && el.contains(hit)) || (s.display === 'contents' && hit?.contains(el))) return true;
        structure();
        return false;
    }
    function text(node, el, s, mixed, out) {
        if (!/\S/.test(node.data)) { out.at(-1)?.parts?.push(node); return; }
        if (transparent(s.webkitTextFillColor) && s.textShadow === 'none' &&
            s.backgroundClip !== 'text' && !parseFloat(s.webkitTextStrokeWidth)) return;
        if (!validType(s)) { limit(); return; }
        if (node.length > 16384) limit();
        range.setStart(node, 0);
        range.setEnd(node, Math.min(node.length, 16384));
        const parts = range.getClientRects();
        let rect;
        for (let i = 0; i < parts.length; ++i) {
            if (++samples > 2048) { limit(); break; }
            const part = parts[i];
            if (onscreen(part) && exposed(el, s, part, false)) rect = union(rect, part);
        }
        if (!rect) return;
        const prev = out.at(-1);
        if (prev?.kind === 'run') {
            // Formatting does not make another content slot. A control or a
            // block breaks the run, so text on either side stays in source order.
            prev.rect = union(prev.rect, rect);
            prev.parts.push(node);
            if (prev.type.fontSize !== s.fontSize || prev.type.fontWeight !== s.fontWeight ||
                prev.type.color !== s.color || prev.type.fontFamily !== s.fontFamily ||
                prev.type.backgroundColor !== s.backgroundColor) {
                prev.formatted = true;
                paint();
            }
            prev.mixed ||= mixed;
        } else out.push({kind: 'run', rect, type: s, mixed, el, parts: [node]});
    }
    function role(el) {
        if (el.matches(actions)) return 'action';
        if (el.matches('a[href],[role=link i]')) return 'link';
        if (el.matches('h1,[role=heading i][aria-level="1"]')) return 'h1';
        if (el.matches('h2,[role=heading i]:is([aria-level="2"],:not([aria-level]))')) return 'h2';
        if (el.matches('h3,[role=heading i][aria-level="3"]')) return 'h3';
        if (el.matches('h4,h5,h6,[role=heading i]')) structure();
        return null;
    }
    function composite(s) {
        if (s.opacity === '1' && s.filter === 'none' && s.backdropFilter === 'none' &&
            s.mixBlendMode === 'normal' && s.maskImage === 'none') return false;
        paint();
        return true;
    }
    function walk(el, out, depth, mixed) {
        if (depth > 64) { limit(); return; }
        if (el.matches('script,style,template,[hidden]')) return;
        if (el.localName === 'br') { out.at(-1)?.parts?.push(el); return; }
        const s = getComputedStyle(el);
        if (s.display === 'none' || s.contentVisibility === 'hidden' || s.opacity === '0') return;
        const contents = s.display === 'contents', shown = contents ? s.visibility === 'visible' : visible(el);
        const bounds = shown && !contents ? el.getBoundingClientRect() : null;
        const rect = bounds && onscreen(bounds) ? bounds : null;
        const embedded = el.matches(media);
        if (embedded || el.matches(fields)) {
            if (keepFields && rect && validType(s) && el.matches('input,select,textarea') && !el.matches(':disabled') &&
                !el.closest('[inert]') && exposed(el, s, rect, true)) {
                out.push({kind: 'field', rect, type: s, surface: s, controls: true, mixed: composite(s) || mixed, el, children: null});
                return;
            }
            if (shown && (rect || !bounds?.width || !bounds.height)) omissions.add(embedded ? 'media' : 'fields');
            return;
        }
        const clipped = bounds && (bounds.width <= 1 || bounds.height <= 1) &&
            (s.clip !== 'auto' || s.clipPath !== 'none' || s.overflowX !== 'visible' || s.overflowY !== 'visible');
        // Let :disabled on each control account for fieldset inheritance and the first legend.
        if (clipped || el.matches('[inert],:disabled:not(fieldset),[aria-disabled=true i],[aria-hidden=true i]') || el.shadowRoot) {
            if (rect || contents) structure();
            return;
        }
        if (rect) {
            if (s.backgroundImage !== 'none' || s.boxShadow !== 'none' || s.clipPath !== 'none' ||
                ['::before', '::after'].some(p => !['none', 'normal'].includes(getComputedStyle(el, p).content))) paint();
            if (s.transform !== 'none' || s.writingMode !== 'horizontal-tb' || s.order !== '0' ||
                s.flexDirection.endsWith('reverse')) structure();
        }
        mixed ||= composite(s);
        const kind = role(el), control = kind === 'link' || kind === 'action';
        const inline = depth && !kind && (contents || s.display === 'inline');
        const children = inline ? out : [];
        for (let child = el.firstChild; child; child = child.nextSibling) {
            if (++visited > 5000 || samples > 2048) { limit(); break; }
            if (child.nodeType === Node.ELEMENT_NODE) walk(child, children, depth + 1, mixed);
            else if (shown && child.nodeType === Node.TEXT_NODE) text(child, el, s, mixed, children);
        }
        if (inline) return;
        const onlyRun = children.length === 1 && children[0].kind === 'run';
        if (control) {
            if (!shown || s.pointerEvents === 'none') { if (rect) structure(); return; }
            if (!children.length && (!rect || !exposed(el, s, rect, true))) return;
            if (children.length && !onlyRun) structure();
        } else if (!children.length && depth) return;

        const nested = children.some(c => c.controls);
        const leaf = depth && (onlyRun || (control && !nested));
        let type = leaf && children.length && !children[0].formatted ? children[0].type : s;
        if (!validType(type)) {
            limit();
            if (depth && !children.length) return;
            type = children[0]?.type || html;
        }
        if (!leaf) {
            // A heading containing a link is not another copy of the link.
            // Keep its first independent text slot as the heading, if present.
            if (kind) {
                const title = children.find(c => c.kind === 'run' || c.kind === 'p');
                if (title) title.kind = kind; else structure();
            }
            for (const child of children) if (child.kind === 'run') child.kind = 'p';
        }
        const box = rect || (depth ? children.reduce((r, c) => union(r, c.rect), null) : screen);
        out.push({kind: leaf ? kind || 'p' : 'group', rect: box, type, surface: rect ? s : null,
                  controls: control || nested, mixed: mixed || (leaf && children[0]?.mixed),
                  el, parts: leaf ? children[0]?.parts : null,
                  children: leaf ? null : children});
    }

    const beside = (a, b) => a.bottom > b.top && a.top < b.bottom && (a.right <= b.left || b.right <= a.left);
    function layoutOf(s, children) {
        if (!children) return 'stack';
        // A grid can be a vertical stack, or start with a heading spanning all columns.
        if (s?.display.endsWith('grid')) return children.some((c, i) =>
            i && beside(children[i - 1].rect, c.rect)) ? 'grid' : 'stack';
        if (s?.display.endsWith('flex')) return s.flexDirection.startsWith('row') ? 'row' : 'stack';
        if (s?.display === 'table-row' || (children.length > 1 && children.every((c, i) =>
            !i || beside(children[i - 1].rect, c.rect)))) return 'row';
        return 'stack';
    }
    function gap(s, children, layout) {
        if (!children) return 0;
        if (s && /(?:grid|flex)$/.test(s.display)) {
            const row = s.rowGap === 'normal' ? 0 : length(s.rowGap);
            const column = s.columnGap === 'normal' ? 0 : length(s.columnGap);
            if (layout === 'grid' && row !== column) structure();
            const px = layout === 'grid' ? column || row : layout === 'row' ? column : row;
            if (px) return px;
        }
        // Measure used separation (including collapsed margins), not a sum of
        // declarations. Prefer the typical interval over an outlying pair.
        const distances = [];
        for (let i = 1; i < children.length; ++i) {
            const a = children[i - 1].rect, b = children[i].rect;
            const px = beside(a, b) ? Math.max(b.left - a.right, a.left - b.right) : b.top - a.bottom;
            if (px >= 0 && px <= 1e7) distances.push(px);
        }
        return distances.length ? distances.sort((a, b) => a - b)[Math.floor(distances.length / 2)] : 0;
    }
    function tokens(node, layout, root) {
        const {surface: s, type: t, mixed, children} = node;
        // Only an empty root can have no eligible type sample in the document.
        const size = validType(t) ? parseFloat(t.fontSize) : Math.min(4096, parseFloat(t.fontSize) || 1);
        const weight = Number(t.fontWeight);
        let leading = t.lineHeight === 'normal' ? null : parseFloat(t.lineHeight) / size;
        if (leading !== null && !(leading >= 0 && leading <= 256)) { limit(); leading = null; }
        if (t.textShadow !== 'none' || parseFloat(t.webkitTextStrokeWidth) || t.fontStyle !== 'normal' ||
            t.fontVariationSettings !== 'normal' || t.fontSizeAdjust !== 'none') paint();
        let base = s;
        if (!s || (transparent(s.backgroundColor) && s.backgroundImage === 'none')) {
            if (root) base = html;
            else if (!children && t.display === 'inline') base = t;
        }
        return {paper: !mixed && base ? paper(base) : null, ink: mixed ? null : colour(t.webkitTextFillColor),
                font: family(t), size, weight, leading, align: alignment(t),
                padding: s ? [s.paddingTop, s.paddingRight, s.paddingBottom, s.paddingLeft].map(length) : [0, 0, 0, 0],
                gap: gap(s, children, layout), radius: s ? length(s.borderRadius) : 0};
    }
    const styleIds = new Map();
    function emit(node, parent, depth) {
        if (nodes.length === 128) { limit(); return; }
        const {kind, rect: r, children} = node;
        if (children && (depth === 12 || nodes.length === 127)) {
            // Spend the last level or record on content, not an empty wrapper.
            limit();
            for (const child of children) emit(child, parent, depth);
            return;
        }
        const index = nodes.length, layout = layoutOf(node.surface, children);
        const style = tokens(node, layout, parent === null), key = JSON.stringify(style);
        if (!styleIds.has(key)) { styleIds.set(key, styles.length); styles.push(style); }
        let box = [r.x, r.y, r.width, r.height];
        if (r.width > 1e7 || r.height > 1e7) {
            // A union can exceed the bound even when each fragment fits.
            limit();
            const x = Math.max(0, r.left), y = Math.max(0, r.top);
            box = [x, y, Math.min(screen.right, r.right) - x, Math.min(screen.bottom, r.bottom) - y];
        }
        nodes.push({parent, kind, layout, style: styleIds.get(key), box});
        trace?.(index, node.el, node.parts);
        if (children) {
            for (const child of children) emit(child, index, depth + 1);
        } else {
            const item = {node: index, text: ''};
            if (kind === 'link' || kind === 'action') item.href = '';
            items.push(item);
        }
    }

    const html = getComputedStyle(document.documentElement), roots = [];
    if (document.body && html.display !== 'none' && html.opacity !== '0' && html.contentVisibility !== 'hidden' &&
        !document.documentElement.matches('[hidden],[inert],[aria-hidden=true i]'))
        walk(document.body, roots, 0, composite(html));
    const root = roots[0] || {kind: 'group', rect: screen, surface: html, type: html, children: []};
    if (!validType(root.type)) limit();
    emit(root, null, 1);
    return {version: 1, viewport: [screen.width, screen.height], omissions: [...omissions], nodes, styles,
            content: {title: '', lang: 'en', items}};
}
