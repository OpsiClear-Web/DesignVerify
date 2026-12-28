// Called in a CDP isolated world. Keep references on the remote object, never on the page.
async function observeSurface(recipe, url, roles, modal) {
    function check(ok, message) { if (!ok) throw Error(message); }
    function inside(el) {
        if (el.localName !== 'iframe') return el.shadowRoot;
        const doc = el.contentDocument;
        check(doc && !el.hasAttribute('srcdoc') && el.hasAttribute('src') && doc.URL === el.src &&
              doc.location.origin === location.origin, 'need a static same-origin iframe');
        return doc;
    }
    function resolve({id, selector}) {
        let el;
        for (const part of selector.split('>>>')) {
            const root = el ? inside(el) : document;
            check(root, `${id}: expected an open shadow root or same-origin iframe`);
            const nodes = root.querySelectorAll(part.trim());
            check(nodes.length === 1, `${id}: expected one match for ${part}, got ${nodes.length}`);
            el = nodes[0];
        }
        return el;
    }
    function byId(id, allowRemoval = false) {
        // getElementById alone can silently pick one of several, including a hidden copy.
        const nodes = document.querySelectorAll('#' + CSS.escape(id));
        if (allowRemoval && !nodes.length) return null;
        check(nodes.length === 1 && nodes[0].id === id, `expected a unique document ID: ${id}`);
        return nodes[0];
    }
    const dialog = modal && byId(modal.id), opener = modal && byId(modal.opener);
    const targets = recipe.map(t => ({...t, el: resolve(t)}));
    const ids = new Map(targets.map(t => [t.el, t.id]));
    check(ids.size === targets.length, 'selectors alias the same element');

    const style = (el, pseudo) => el.ownerDocument.defaultView.getComputedStyle(el, pseudo);
    const parent = el => el.assignedSlot || el.parentElement ||
                         (el.parentNode.nodeType === Node.DOCUMENT_FRAGMENT_NODE ? el.parentNode.host : null);
    const outer = el => parent(el) || el.ownerDocument.defaultView.frameElement;
    const visible = el => el.checkVisibility({checkOpacity: true, checkVisibilityCSS: true, contentVisibilityAuto: true});
    const views = new Map();
    function rect(el, bounds = el.getBoundingClientRect()) {
        const view = views.get(el.ownerDocument);
        return {x: view.x + bounds.x, y: view.y + bounds.y, w: bounds.width, h: bounds.height};
    }
    function hit(el, x, y) {
        // Test the local target and every enclosing host/frame, not just the outer document.
        while (el) {
            const root = el.getRootNode(), view = views.get(el.ownerDocument);
            if (!el.contains(root.elementFromPoint(x - view.x, y - view.y))) return false;
            el = root === el.ownerDocument ? root.defaultView.frameElement : root.host;
        }
        return true;
    }
    const native = 'a[href],area[href],button,input:not([type=hidden]),select,textarea,summary,' +
                   'audio[controls],video[controls],object,embed';
    function withinDialog(el) {
        for (; el; el = outer(el)) if (el === dialog) return true;
        return false;
    }
    function inert(el) {
        for (; el; el = outer(el)) {
            if (el.inert) return true;
            if (el === dialog && el.matches('dialog:modal')) break;
        }
        return false;
    }
    function activeElement() {
        let el = document.activeElement;
        while (el) {
            const child = inside(el)?.activeElement;
            if (!child) break;
            el = child;
        }
        return el;
    }
    let roots;
    function surface(closing = false) {
        const seen = [], controls = [], focusable = [], open = [];
        const nativeModal = dialog?.matches('dialog:modal');
        function walk(root) {
            seen.push(root);
            for (const el of root.querySelectorAll('*')) {
                if (el.matches('dialog:modal') ||
                    (el.matches('[aria-modal="true" i]') && el.checkVisibility({checkVisibilityCSS: true})))
                    open.push(el);
                check(el.localName !== 'frame' && !el.isContentEditable, 'unsupported frame or editable content');
                check(!el.matches('label[for]') || el.control, 'dangling HTML label');
                const role = el.getAttribute('role')?.toLowerCase().split(/\s+/).some(r => roles.includes(r));
                const child = inside(el);
                if (child?.defaultView) {
                    check(!role && !el.hasAttribute('tabindex'), 'interactive iframe host is unsupported');
                    const box = rect(el), s = style(el), win = child.defaultView;
                    views.set(child, {x: box.x + el.clientLeft + parseFloat(s.paddingLeft),
                                      y: box.y + el.clientTop + parseFloat(s.paddingTop),
                                      w: win.innerWidth, h: win.innerHeight});
                    walk(child);
                    continue; // Tab enters the child document, not a separate iframe control.
                }
                if (child) walk(child);
                if (closing) continue;
                const tab = el.tabIndex >= 0 && !el.matches(':disabled') && !inert(el);
                const id = ids.get(el);
                if (!tab && !role && !el.matches(native) &&
                    (!el.hasAttribute('tabindex') || (dialog && (el === dialog || id === modal.initial)))) continue;
                // Opacity doesn't remove a Tab stop. A negative tabindex doesn't hide a control.
                if (!el.checkVisibility({checkVisibilityCSS: true})) continue;
                if (dialog && !withinDialog(el)) {
                    // showModal() makes the document inert without reflecting the inert attribute.
                    check(nativeModal || inert(el), 'interactive modal background is not inert');
                    continue;
                }
                check(id, `undeclared interactive or keyboard target: ${el.localName}`);
                controls.push(id);
                if (tab) focusable.push(id);
            }
        }
        views.set(document, {x: 0, y: 0, w: visualViewport.width, h: visualViewport.height});
        walk(document);
        if (closing) return open.map(el => el.id);
        if (dialog) {
            check(open.length === 1 && open[0] === dialog && visible(dialog) && byId(modal.id) === dialog &&
                  !dialog.matches('[aria-modal="false" i]'), 'expected one visible approved modal');
            check(byId(modal.opener) === opener && !withinDialog(opener), 'expected the same opener outside the modal');
            check(targets.every(t => t.el !== dialog && withinDialog(t.el)), 'target outside the approved modal');
        } else check(!open.length, 'open modal needs an approved modal recipe');
        if (!roots) roots = seen;
        else check(seen.length === roots.length && seen.every((r, i) => r === roots[i]), 'changed document or shadow root');
        return {controls, focusable};
    }
    function environment() {
        check(location.href === url, 'unexpected navigation or redirect');
        check(!visualViewport.offsetLeft && !visualViewport.offsetTop, 'panned visual viewport');
        for (const t of targets) check(resolve(t) === t.el, `${t.id}: selector changed during capture`);
        const device = {viewport: {w: innerWidth, h: innerHeight}, dpr: devicePixelRatio, scale: visualViewport.scale,
                        forced_colors: matchMedia('(forced-colors: active)').matches,
                        reduced_motion: matchMedia('(prefers-reduced-motion: reduce)').matches};
        return {device, max_touch_points: navigator.maxTouchPoints, ...surface()};
    }
    function colour(css) {
        const m = /^rgba?\((\d+), (\d+), (\d+)(?:, ([\d.]+))?\)$/.exec(css);
        check(m, `unsupported colour ${css}; need sRGB`);
        const bytes = m.slice(1, 4).map(Number);
        if (m[4] !== undefined) bytes.push(Math.round(255 * Number(m[4])));
        return '#' + bytes.map(n => n.toString(16).padStart(2, '0')).join('');
    }
    function layers(el) {
        const stack = [];
        for (; el; el = parent(el)) {
            const s = style(el);
            check(s.backgroundImage === 'none' && s.backgroundClip === 'border-box',
                  'non-flat background needs approved pixel samples');
            const c = colour(s.backgroundColor);
            if (c.length === 7 || !c.endsWith('00')) stack.unshift(c);
            if (c.length === 7 || c.endsWith('ff')) return stack;
        }
        throw Error('need an explicit opaque background behind the sampled element');
    }
    function paintStyle(el, sampled) {
        const s = style(el);
        check(s.clipPath === 'none' && s.clip === 'auto' && s.maskImage === 'none' &&
              s.perspective === 'none' && s.rotate === 'none' && s.offsetPath === 'none' && s.zoom === '1',
              'unsupported clipping or non-rectangular transform');
        check(sampled || (s.opacity === '1' && s.filter === 'none' && s.backdropFilter === 'none' &&
              s.mixBlendMode === 'normal' && !s.boxShadow.includes('inset') && s.transform === 'none' &&
              s.translate === 'none' && s.scale === 'none'), 'need approved pixels for compositing or transforms');
        return s;
    }
    function geometry(el, sampled, inset = 0) {
        const box = rect(el), {x, y, w, h} = box;
        let clipped = false, shown = visible(el), sx = 1, sy = 1;
        function clip(r, horizontal = true, vertical = true) {
            clipped ||= horizontal && (x - inset < r.x || x + w + inset > r.x + r.w);
            clipped ||= vertical && (y - inset < r.y || y + h + inset > r.y + r.h);
        }
        clip(views.get(document));
        // Frame content offsets require an untransformed embedding chain. Within a
        // document, accumulate positive axis scales for clips and rendered text size.
        const chain = [];
        for (let node = el; node; node = outer(node)) chain.push(node);
        for (let i = chain.length - 1; i >= 0; --i) {
            const node = chain[i], s = paintStyle(node, sampled && node.ownerDocument === el.ownerDocument);
            if (s.transform !== 'none') {
                const m = new DOMMatrixReadOnly(s.transform);
                check(m.is2D && !m.b && !m.c && m.a > 0 && m.d > 0, 'need a positive axis-aligned transform');
                sx *= m.a;
                sy *= m.d;
            }
            if (s.scale !== 'none') {
                const factors = s.scale.split(' ').map(Number);
                check(factors.length <= 2 && factors.every(n => n > 0), 'need positive 2D scale');
                sx *= factors[0];
                sy *= factors[1] ?? factors[0];
            }
            check(s.translate.split(' ').length <= 2, 'need 2D translation');
            if (node === el) continue;
            if (node.localName === 'iframe') {
                shown &&= visible(node);
                clip(views.get(node.contentDocument));
            } else if (s.overflowX !== 'visible' || s.overflowY !== 'visible') {
                const r = rect(node);
                clip({x: r.x + sx * node.clientLeft, y: r.y + sy * node.clientTop,
                      w: sx * node.clientWidth, h: sy * node.clientHeight},
                     s.overflowX !== 'visible', s.overflowY !== 'visible');
            }
        }
        const overflow = (el.clientWidth && el.scrollWidth > el.clientWidth) ||
                         (el.clientHeight && el.scrollHeight > el.clientHeight);
        const points = [.1, .5, .9];
        const occluded = points.some(a => points.some(b => !hit(el, x + w*a, y + h*b)));
        return {sx, sy, state: {box, visible: shown, overflow: !!overflow, clipped, occluded}};
    }
    function plain(el) {
        return el instanceof el.ownerDocument.defaultView.HTMLElement && !el.shadowRoot &&
               !el.matches('img,iframe,object,embed,canvas,video,audio') && style(el).appearance === 'none' &&
               ['::before','::after'].every(p => ['none','normal'].includes(style(el, p).content));
    }
    function label(el, id) {
        // Follow a single text run through wrappers; don't average unrelated paints or fonts.
        while (el.childElementCount) {
            const child = el.firstElementChild;
            check(el.childElementCount === 1 && !Array.from(el.childNodes).some(n => n.nodeType === 3 && n.data.trim()) &&
                  plain(child) && visible(child) && child.getClientRects().length === 1,
                  `${id}: need one visible text leaf`);
            const s = paintStyle(child, false);
            check(s.overflowX === 'visible' && s.overflowY === 'visible', `${id}: clipped text wrapper`);
            el = child;
        }
        check(el.innerText.trim(), `${id}: missing text`);
        return el;
    }
    function fieldPaint(el, id, box, sx, sy) {
        let value;
        if (el.localName === 'select') {
            check(!el.multiple && el.size <= 1 && !el.querySelector(':not(option,optgroup)'),
                  `${id}: need a native single select`);
            value = el.selectedOptions[0]?.label;
        } else {
            check(el.localName === 'textarea' || (el.type === 'text' && !el.list), `${id}: unsupported input type`);
            value = el.value;
        }
        check(value?.trim() && !/[\r\n]/.test(value) && !el.scrollTop && !el.scrollLeft,
              `${id}: need one visible line of actual field text`);
        // A DOM Range cannot address UA text. Exclude borders and padding, and require
        // matching rendered glyphs via CDP and actual ink and base pixels on replay.
        const s = style(el);
        const inset = side => parseFloat(s[`border${side}Width`]) + parseFloat(s[`padding${side}`]);
        const left = inset('Left'), top = inset('Top');
        return {x: box.x + sx * left, y: box.y + sy * top,
                w: box.w - sx * (left + inset('Right')), h: box.h - sy * (top + inset('Bottom'))};
    }
    const runFields = ['fontFamily', 'fontSize', 'fontWeight', 'fontStyle', 'fontStretch', 'fontSizeAdjust',
                       'fontVariationSettings', 'fontVariantCaps', 'color', 'textShadow', 'webkitTextFillColor',
                       'webkitTextStrokeWidth'];
    function textStyle(leaf, id) {
        const s = style(leaf);
        check(s.textShadow === 'none' && s.webkitTextFillColor === s.color && !parseFloat(s.webkitTextStrokeWidth) &&
              s.fontSizeAdjust === 'none' && !s.fontVariationSettings.includes('"wght"'),
              `${id}: unsupported text paint`);
        // First-line/letter styles can come from an enclosing block, including around a single inline leaf.
        for (let node = leaf; node; node = parent(node)) {
            const normal = style(node);
            for (const pseudo of ['::first-line', '::first-letter']) {
                const run = style(node, pseudo);
                check(runFields.every(k => run[k] === normal[k]) &&
                      (run.backgroundColor === 'rgba(0, 0, 0, 0)' || run.backgroundColor === normal.backgroundColor) &&
                      (run.backgroundImage === 'none' || run.backgroundImage === normal.backgroundImage),
                      `${id}: unsupported ${pseudo} text style`);
            }
        }
        return s;
    }
    function paint({id, el, kind, samples}, inset) {
        const text = kind === 'text', field = el.matches('input,textarea,select'), graphic = el.matches('svg,canvas');
        const sampled = !!samples?.length;
        check(el.getClientRects().length === 1 && (graphic ? !text && sampled : plain(el)),
              `${id}: need a single plain box or a graph surface with approved pixels`);
        const {sx, sy, state} = geometry(el, sampled && inset === undefined, inset), item = {};
        if (text) {
            const leaf = field ? el : label(el, id), s = textStyle(leaf, id);
            if (field) state.paint = fieldPaint(el, id, state.box, sx, sy);
            else {
                const range = leaf.ownerDocument.createRange();
                range.selectNodeContents(leaf);
                state.paint = rect(leaf, range.getBoundingClientRect());
            }
            item.text_px = parseFloat(s.fontSize) * Math.min(1, sx, sy);
            item.weight = Number(s.fontWeight);
            if (!sampled) Object.assign(item, {foreground: colour(s.color), background: layers(leaf)});
        } else {
            check(graphic ? !el.querySelector('text,foreignObject') : !field && !el.childElementCount && !el.innerText.trim(),
                  `${id}: ambiguous UI surface`);
            state.paint = state.box;
            if (!sampled) {
                const s = style(el);
                check(s.backgroundImage === 'none' && s.backgroundClip === 'border-box' &&
                      s.borderWidth === '0px' && s.borderRadius === '0px' && s.boxShadow === 'none',
                      `${id}: need a solid UI fill or approved pixel samples`);
                Object.assign(item, {foreground: colour(s.backgroundColor), background: layers(parent(el))});
            }
        }
        if (sampled) {
            for (const pair of samples) for (const p of [pair.ink, pair.base])
                check(hit(el, p.x, p.y), `${id}/${pair.id}: sample missed its surface`);
        }
        return {item, state};
    }
    function sample(target) {
        const {id, el} = target, {item, state} = paint(target);
        Object.assign(item, {id}, state.box);
        state.labels = Array.from(el.labels || [], label => label.id);
        for (const relation of ['labelledby', 'describedby', 'controls']) {
            const value = el.getAttribute('aria-' + relation);
            state[relation] = value === null ? [] : value.trim().split(/\s+/);
        }
        return {item, state};
    }

    const next = () => new Promise(resolve => requestAnimationFrame(resolve));
    const settled = () => next().then(next);
    surface();
    const documents = roots.filter(root => root.defaultView);
    await Promise.all(documents.map(doc => doc.fonts.ready));
    await settled();
    const baseline = JSON.stringify(environment()), shifts = [];
    const excursions = [];
    let pending, last = dialog && activeElement();
    function entered(e) {
        const el = e.composedPath()[0];
        if (e.isTrusted && (!ids.has(el) || !withinDialog(el))) excursions.push(el);
    }
    function key(e) {
        if (!e.isTrusted || !['Tab', 'Escape'].includes(e.key)) return;
        pending = {chord: e.shiftKey ? 'Shift+' + e.key : e.key, from: e.composedPath()[0], wait: settled()};
    }
    async function afterKey(chord) {
        check(pending?.chord === chord, `no trusted ${chord} event observed`);
        if (dialog) check(pending.from === last, 'modal focus changed between keystrokes');
        await pending.wait;
        pending = null;
        check(excursions.every(el => chord === 'Escape' && el === opener), 'focus escaped to an undeclared target');
        if (chord !== 'Escape') {
            check(JSON.stringify(environment()) === baseline, 'device or control surface changed during traversal');
            if (dialog) last = activeElement();
        }
    }
    function dismissal() {
        check(location.href === url, 'unexpected navigation on Escape');
        const open = surface(true), focus = activeElement();
        let hidden = !dialog.isConnected;
        for (let el = dialog; !hidden && el; el = el.parentElement) hidden = style(el).display === 'none';
        check(!open.length && hidden && (!dialog.isConnected || !dialog.open) &&
              byId(modal.id, true) === (dialog.isConnected ? dialog : null), 'Escape did not dismiss the modal');
        check(document.hasFocus() && focus === opener && byId(modal.opener) === opener &&
              visible(focus) && !inert(focus) && !focus.matches(':disabled'), 'Escape did not restore the opener');
        const {x, y, w, h} = rect(focus);
        check(w > 0 && h > 0 && hit(focus, x + w/2, y + h/2), 'returned opener is obscured');
        return {open, focus: focus.id};
    }
    const record = entries => entries.forEach(e => shifts.push(e.value));
    const observers = documents.map(({defaultView: win}) => {
        check(win.PerformanceObserver.supportedEntryTypes.includes('layout-shift'), 'layout shift API unavailable');
        const observer = new win.PerformanceObserver(list => record(list.getEntries()));
        observer.observe({type: 'layout-shift'});
        win.addEventListener('keydown', key, {capture: true, passive: true});
        if (dialog) win.addEventListener('focusin', entered, {capture: true, passive: true});
        return observer;
    });
    return {
        node(index) { return index === null ? dialog : targets[index].el; },
        snapshot() {
            const snapshot = {...environment(), locale: navigator.language, url: location.href, rows: targets.map(sample)};
            if (dialog) {
                const el = activeElement(), initial = ids.get(el);
                check(document.hasFocus() && initial === modal.initial && visible(el), 'wrong initial modal focus');
                snapshot.modal = {id: dialog.id, initial, mode: dialog.matches('dialog:modal') ? 'native' : 'aria'};
            }
            return snapshot;
        },
        async tab(chord) {
            await afterKey(chord);
            const el = activeElement();
            const id = ids.get(el);
            check(document.hasFocus() && id, `${chord} reached an undeclared element or left the page`);
            const s = style(el), width = parseFloat(s.outlineWidth), offset = parseFloat(s.outlineOffset);
            const {state: g, item: contrast} = paint(targets.find(t => t.el === el), Math.max(0, width + offset));
            const marker = colour(s.outlineColor);
            const visible = g.visible && !g.clipped && !g.overflow && el.matches(':focus-visible') &&
                            s.outlineStyle === 'solid' && width > 0 && offset >= 0 && marker.length === 7;
            return {id, box: g.box, paint: g.paint, contrast, visible, occluded: g.occluded, marker, width, offset};
        },
        async finish() {
            await afterKey(dialog ? 'Escape' : 'Tab');
            const result = {shifts};
            if (dialog) result.escape = dismissal();
            else check(!document.hasFocus() || document.activeElement === document.body, 'unexpected trailing Tab target');
            observers.forEach((observer, i) => {
                documents[i].defaultView.removeEventListener('keydown', key, true);
                if (dialog) documents[i].defaultView.removeEventListener('focusin', entered, true);
                record(observer.takeRecords());
                observer.disconnect();
            });
            return result;
        }
    };
}
