// Use the measured window's DOM, including its realm's input constructor.
// Return geometry and paint, never text, form values, URLs, IDs or class names.
function samplePage(win) {
    const {document, DOMRect, innerWidth, innerHeight, Node, NodeFilter, HTMLInputElement} = win;
    const getComputedStyle = win.getComputedStyle.bind(win);
    const runs = [], targets = [], missing = [], reasons = new Set();
    const walker = document.createTreeWalker(document.documentElement, NodeFilter.SHOW_ELEMENT | NodeFilter.SHOW_TEXT);
    const range = document.createRange(), boxes = [], samples = [], generated = new WeakSet();
    const labelParts = new WeakMap();
    const controls = 'a[href],button,input,select,textarea,summary,[role=button],[role=link],[role=checkbox],' +
                     '[role=switch],[role=radio],[role=tab],[role=menuitem],[role=slider]';
    const fields = 'input,textarea,select,[contenteditable]';
    const media = 'iframe,frame,object,embed,img,video,canvas,svg,math';
    const purposes = {
        email: ['email', 'username'],
        tel: ['tel', 'tel-country-code', 'tel-national', 'tel-area-code', 'tel-local',
              'tel-local-prefix', 'tel-local-suffix', 'tel-extension'],
        password: ['current-password', 'new-password', 'one-time-code']
    };
    const visible = el => el.checkVisibility({checkOpacity: true, checkVisibilityCSS: true, contentVisibilityAuto: true});
    const intersects = (a, b) => a.left < b.right && a.right > b.left && a.top < b.bottom && a.bottom > b.top;
    const covers = (a, b) => a.left <= b.left && a.right >= b.right && a.top <= b.top && a.bottom >= b.bottom;
    const screen = new DOMRect(0, 0, innerWidth, innerHeight);
    const onscreen = r => r.width > 0 && r.height > 0 && intersects(r, screen);
    const centre = r => document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2);

    function where(el) {
        const path = [];
        for (; el.parentElement; el = el.parentElement) {
            const n = Array.prototype.indexOf.call(el.parentElement.children, el) + 1;
            path.push(`:nth-child(${n})`);
        }
        return ['html', ...path.reverse()].join(' > ');
    }
    function unknown(reason, el) {
        if (!reasons.has(reason)) missing.push([el ? where(el) : 'document', reason]);
        reasons.add(reason);
    }
    function purposeIssue(input) {
        if (!(input instanceof HTMLInputElement) || input.readOnly || !Object.hasOwn(purposes, input.type) ||
            (input.type === 'email' && input.multiple)) return;
        // Chrome's IDL getter parses the ordered section, address and contact
        // qualifiers. Never export the tokens (section names can be private).
        const hints = input.autocomplete.toLowerCase().split(' ');
        if (hints.at(-1) === 'webauthn') hints.pop();
        const field = hints.at(-1);
        if (!field || field === 'on' || field === 'off') return 'no specific autocomplete purpose exposed';
        if (!purposes[input.type].includes(field)) return 'autocomplete purpose may not match the input type';
    }
    function colour(css) {
        const match = /^rgba?\((\d+), (\d+), (\d+)(?:, ([\d.]+))?\)$/.exec(css);
        if (!match) return null;
        const bytes = match.slice(1, 4).map(Number);
        if (match[4] !== undefined) bytes.push(Math.round(255 * Number(match[4])));
        return '#' + bytes.map(n => n.toString(16).padStart(2, '0')).join('');
    }

    const runFields = ['color', 'fontSize', 'fontWeight', 'textShadow', 'webkitTextFillColor', 'webkitTextStrokeWidth'];
    function paint(leaf, rect) {
        const style = getComputedStyle(leaf), foreground = colour(style.color);
        const text_px = parseFloat(style.fontSize), weight = Number(style.fontWeight);
        if (!(text_px > 0 && weight >= 1 && weight <= 1000) || !foreground || style.textShadow !== 'none' ||
            style.webkitTextFillColor !== style.color || parseFloat(style.webkitTextStrokeWidth) ||
            style.fontSizeAdjust !== 'none' || style.fontVariationSettings.includes('"wght"'))
            return 'unsupported text style or colour';
        const background = [];
        let opaque = false;
        for (let el = leaf; el; el = el.parentElement) {
            if (generated.has(el)) return 'generated paint';
            const s = getComputedStyle(el);
            if (s.opacity !== '1' || s.filter !== 'none' || s.backdropFilter !== 'none' || s.maskImage !== 'none' ||
                s.mixBlendMode !== 'normal' || s.boxShadow.includes('inset') || s.clip !== 'auto' ||
                s.clipPath !== 'none' || s.transform !== 'none' || s.scale !== 'none' || s.rotate !== 'none' ||
                s.translate !== 'none' || s.zoom !== '1' || s.animationName !== 'none' || s.appearance !== 'none')
                return 'clipped, transformed, native or composited paint';
            for (const pseudo of ['::first-line', '::first-letter']) {
                const run = getComputedStyle(el, pseudo);
                if (runFields.some(k => run[k] !== s[k]) ||
                    (run.backgroundColor !== 'rgba(0, 0, 0, 0)' && run.backgroundColor !== s.backgroundColor) ||
                    (run.backgroundImage !== 'none' && run.backgroundImage !== s.backgroundImage))
                    return 'mixed first-line or first-letter paint';
            }
            if (opaque) continue;
            // A child may restore visibility. The hidden ancestor's own box
            // isn't painted, but effects on its subtree still matter above.
            if (s.visibility === 'hidden' && el !== document.body && el !== document.documentElement) continue;
            if (s.visibility !== 'visible') return 'unresolved background visibility';
            const layer = colour(s.backgroundColor);
            if (!layer || s.backgroundImage !== 'none' || s.backgroundClip !== 'border-box')
                return 'non-flat or unsupported background';
            if (layer.length === 9 && layer.endsWith('00')) continue;
            if (!covers(el.getBoundingClientRect(), rect)) return 'background outside its box';
            background.unshift(layer);
            opaque = layer.length === 7 || layer.endsWith('ff');
        }
        if (!opaque) return 'no explicit opaque background';
        return {foreground, background, text_px, weight};
    }

    let visited = 0;
    for (let node = walker.currentNode; node; node = walker.nextNode()) {
        if (++visited > 5000 || samples.length + targets.length >= 256) {
            unknown('static observation limit reached');
            break;
        }
        if (node.nodeType === Node.TEXT_NODE) {
            const el = node.parentElement;
            if (el.closest(`${fields},${media},script,style,template,:disabled:not(fieldset)`) || !/\S/.test(node.data))
                continue;
            if (!visible(el) && getComputedStyle(el).display !== 'contents') continue;
            range.selectNodeContents(node);
            const rect = Array.prototype.find.call(range.getClientRects(), onscreen);
            if (!rect) continue;
            // Count only sampled fragments, never read the whole control or
            // its accessible name. A word split across spans isn't a set of icons.
            const control = el.closest(controls);
            const lexical = control && /[\p{L}\p{N}]/u.test(node.data);
            if (lexical) labelParts.set(control, (labelParts.get(control) || 0) + 1);
            const single = lexical && /^[^\p{L}\p{N}]*\p{L}[^\p{L}\p{N}]*$/u.test(node.data);
            samples.push({el, rect, control, lexical, single, index: Array.prototype.indexOf.call(el.childNodes, node)});
            continue;
        }
        if (node.matches('script:not([type]),script[type=""],script[type=module i],script[type*="script" i]'))
            unknown('page scripts were not run');
        if (node.matches('link[rel~=stylesheet i]:not([disabled])') && !node.sheet)
            unknown('stylesheet unavailable');
        if (!visible(node)) continue;
        const r = node.getBoundingClientRect();
        if (!onscreen(r)) continue;
        boxes.push({el: node, rect: r});
        if (node.matches(`${media},${fields}`) || node.shadowRoot) unknown('media, embedded or field paint', node);
        for (const pseudo of ['::before', '::after']) {
            if (!['none', 'normal'].includes(getComputedStyle(node, pseudo).content)) {
                generated.add(node);
                unknown('generated paint', node);
            }
        }
        // Native :disabled accounts for the first legend of a disabled
        // fieldset. ARIA alone doesn't establish that a control is inoperable.
        if (!node.matches(controls) || node.matches(':disabled') || node.closest('[inert]')) continue;
        const hit = node.getClientRects().length === 1 && covers(screen, r) && node.contains(centre(r));
        const target = {where: where(node), x: r.x, y: r.y, w: r.width, h: r.height, hit};
        if (hit) target.purposeIssue = purposeIssue(node);
        targets.push(target);
    }
    for (const {el, rect, index, control, lexical, single} of samples) {
        // A pointer-transparent overlay is invisible to elementFromPoint. Don't
        // infer an ancestor colour through an overlapping, unrelated box.
        if (centre(rect) !== el || boxes.some(b => intersects(b.rect, rect) && !b.el.contains(el))) {
            unknown('covered or clipped text sample', el);
            continue;
        }
        const pair = paint(el, rect);
        if (typeof pair === 'string') {
            unknown(pair, el);
            continue;
        }
        if (control?.closest('[aria-disabled=true i]')) pair.review = 'aria-disabled';
        else if (control && (!lexical || single && labelParts.get(control) === 1)) pair.review = 'symbol';
        runs.push({id: `${where(el)} [childNodes[${index}]]`, x: rect.x, y: rect.y,
                   w: rect.width, h: rect.height, ...pair});
    }
    if (document.fonts.status !== 'loaded' || Array.from(document.fonts).some(font => font.status === 'error'))
        unknown('fonts not settled or unavailable');
    return {runs, targets, missing};
}
