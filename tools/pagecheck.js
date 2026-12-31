// Measure one screen of a page. Return geometry, paint and codes for what couldn't be read, never text,
// form values, URLs, IDs or class names, unless asked for `names`. findings.js joins the screens and judges them. The command line
// runs this in an isolated world, the web page on its inert preview. Load colour.js first.
//   floor     the smallest side of a control, in CSS px: probe a square of that side around a smaller one
//   captions  measure how button labels are centred
//   advance   only scroll to the next screen, and return whether there was one
//   reflow    only return what a narrow viewport cuts off
//   spacing   only return text clipped under WCAG 1.4.12 text-spacing overrides
//   zoom      only return text clipped or overflowing at 200% font size
//   pixels    also return candidate text boxes whose paint couldn't be resolved statically
//   live      scripts enabled; the live capture records unavailable dependencies
//   missingImages  failed or pending live picture requests, never returned in the sample
//   availableImages  successfully loaded static raster URLs for this visit, never returned in the sample
//   sizedImages  static picture URLs with verified intrinsic geometry, not available paint
//   idCounts  original document IDs when the inert preview omits elements
//   names     only say what the author would look for in the source to find each of these places
//   contrastOnly  isolated live probe: measure just one control's text; keep node witnesses in the browser
function samplePage(win, {floor, captions = true, advance = false, reflow = false, spacing = false, zoom = false, pixels = false, live = false, missingImages, availableImages = [], sizedImages = [], idCounts, names, contrastOnly} = {}) {
    const {Document, Element, HTMLElement, HTMLInputElement, Node, NodeFilter} = win;
    const {innerWidth, innerHeight, scrollX, scrollY} = win;
    const getComputedStyle = win.getComputedStyle.bind(win);

    // A field named "children" replaces that property of its form, and a form named "body" that of the
    // document. Take whatever a page could replace from the prototype.
    function own(type, name) {
        const {get, value} = Object.getOwnPropertyDescriptor(type.prototype, name);
        return Function.prototype.call.bind(get || value);
    }
    const [parentOf, nodesOf, textOf, contains] = ['parentElement', 'childNodes', 'textContent', 'contains'].map(name => own(Node, name));
    const [childrenOf, shadowOf, tagOf, attributeNames, attribute, setAttribute, removeAttribute, matches, closest, boxOf, fragmentsOf, shown,
           leftEdge, topEdge, scrolledLeft, scrolledTop, scrollHeight, clientHeight, scrollInside, scrollIntoView] =
        ['children', 'shadowRoot', 'localName', 'getAttributeNames', 'getAttribute', 'setAttribute', 'removeAttribute', 'matches', 'closest', 'getBoundingClientRect',
         'getClientRects', 'checkVisibility', 'clientLeft', 'clientTop', 'scrollLeft', 'scrollTop', 'scrollHeight', 'clientHeight',
         'scrollTo', 'scrollIntoView'].map(name => own(Element, name));
    const [offsetParent, offsetWidth, tabIndex, styleOf, shownText] =
        ['offsetParent', 'offsetWidth', 'tabIndex', 'style', 'innerText'].map(name => own(HTMLElement, name));
    const page = name => own(Document, name).bind(null, win.document);
    const [elementsFromPoint, elementFromPoint, elementById, treeWalker] =
        ['elementsFromPoint', 'elementFromPoint', 'getElementById', 'createTreeWalker'].map(page);
    const [root, body, fonts] = ['documentElement', 'body', 'fonts'].map(name => page(name)());
    const scroller = page('scrollingElement')() || root;

    // Set while something that scrolls by itself is gone through, after the page.
    let panels = samplePage.panels.get(win);
    const runs = [], targets = [], missing = [], unread = [], unseen = [], concealed = [], overlaps = [], pixelCandidates = [], controlBoxes = [];
    const searchInsets = {};
    const range = page('createRange')(), boxes = [], samples = [], generated = new WeakSet();
    const labelParts = new WeakMap(), buttons = new WeakMap();
    const controls = 'a[href],button,input,select,textarea,summary,[role=button],[role=link],[role=checkbox],' +
                     '[role=switch],[role=radio],[role=tab],[role=menuitem],[role=slider]';
    const fields = 'input,textarea,select,[contenteditable]';
    const media = 'iframe,frame,object,embed,img,video,canvas,svg,math,input[type=image i]';
    const toggle = 'input:is([type=checkbox i],[type=radio i])';
    const wordless = `head,script,style,template,datalist,audio,progress,meter,${media},${fields}`;
    const purposeTokens = {
        email: ['email', 'username'],
        tel: ['tel', 'tel-country-code', 'tel-national', 'tel-area-code', 'tel-local',
              'tel-local-prefix', 'tel-local-suffix', 'tel-extension'],
        password: ['current-password', 'new-password', 'one-time-code']
    };
    // Work each element out once, and nothing for a missing one.
    function once(read) {
        const known = new WeakMap();
        return el => {
            if (el && !known.has(el)) known.set(el, read(el));
            return el && known.get(el);
        };
    }
    // Plain numbers: each text is compared with every painted box, and reading a DOMRect is slow.
    const plain = ({x, y, width, height}) => ({x, y, width, height, left: x, top: y, right: x + width, bottom: y + height});
    const shrink = ({x, y, width, height}, by) => plain({x: x + by, y: y + by, width: width - 2 * by, height: height - 2 * by});
    const intersects = (a, b) => a.left < b.right && a.right > b.left && a.top < b.bottom && a.bottom > b.top;
    function common(a, b) {
        const x = Math.max(a.left, b.left), y = Math.max(a.top, b.top);
        return plain({x, y, width: Math.min(a.right, b.right) - x, height: Math.min(a.bottom, b.bottom) - y});
    }
    const covers = (a, b) => a.left <= b.left && a.right >= b.right && a.top <= b.top && a.bottom >= b.bottom;
    const screen = plain({x: 0, y: 0, width: innerWidth, height: innerHeight});
    const onscreen = r => r.width > 0 && r.height > 0 && intersects(r, screen);
    const placed = r => ({x: r.x + scrollX, y: r.y + scrollY, w: r.width, h: r.height});
    const {colour} = colourReader(), clear = css => colour(css)?.[3] === 0;
    const positioned = s => s.position === 'absolute' || s.position === 'fixed';
    const wordy = text => /[\p{L}\p{N}]/u.test(text);
    const sides = ['Top', 'Right', 'Bottom', 'Left'];
    const stops = el => (el instanceof HTMLElement ? tabIndex(el) : el.tabIndex) >= 0;

    // Everything Chrome finds at one point in the visible part of a box, from the top down.
    function stackAt(rect, share = .5) {
        const left = Math.max(rect.left, 0), right = Math.min(rect.right, innerWidth);
        const top = Math.max(rect.top, 0), bottom = Math.min(rect.bottom, innerHeight);
        return elementsFromPoint(left + (right - left) * share, (top + bottom) / 2);
    }
    // The same for a piece of text. Chrome doesn't find what the pointer passes through, so stop that for a moment.
    function stackOver(el, rect) {
        const before = new Map();
        for (let up = el; up && getComputedStyle(up).pointerEvents === 'none'; up = parentOf(up)) {
            before.set(up, attribute(up, 'style'));
            styleOf(up).setProperty('pointer-events', 'auto', 'important');
        }
        const stack = stackAt(rect);
        for (const [up, style] of before) {
            if (style === null) removeAttribute(up, 'style');
            else setAttribute(up, 'style', style);
        }
        return stack;
    }

    // Opacity doesn't reach through `display: contents`, but checkVisibility() says it does.
    const faded = once(el => {
        const s = getComputedStyle(el);
        // Sampling the transparent frame of a repeating fade must not hide a flashing warning.
        // Its paint is still unmeasured, just as in the preview without keyframes.
        if (s.opacity === '0' && s.display !== 'contents') {
            const cycles = s.animationName !== 'none' && Element.prototype.getAnimations.call(el).some(animation =>
                animation.playState === 'running' && animation.effect.getTiming().iterations === Infinity &&
                animation.effect.getKeyframes().some(frame => parseFloat(frame.opacity) > 0));
            if (!cycles) return true;
        }
        return faded(parentOf(el));
    });
    function visible(el) {
        const options = {checkVisibilityCSS: true, contentVisibilityAuto: true};
        return shown(el, {...options, checkOpacity: true}) || shown(el, options) && !faded(el);
    }

    // What clips a box is the box it is placed in, which isn't always its parent.
    const holder = once(el => positioned(getComputedStyle(el)) && el instanceof HTMLElement ? offsetParent(el) : parentOf(el));
    // The part of the page in which the contents of a box can show. The page itself hides nothing that can be scrolled to.
    const everywhere = plain({x: -1e6, y: -1e6, width: 2e6, height: 2e6});
    const frame = once(el => {
        if (el === root || el === body) return everywhere;
        const s = getComputedStyle(el), outer = frame(holder(el)) || everywhere;
        if (s.display === 'inline') return outer;
        const [x, y] = [s.overflowX, s.overflowY].map(flow => /hidden|auto|scroll/.test(flow) ? boxOf(el) :
            flow === 'clip' ? shrink(boxOf(el), -parseFloat(/[\d.]+(?=px)/.exec(s.overflowClipMargin)?.[0] || 0)) : everywhere);
        return common(outer, plain({x: x.x, y: y.y, width: x.width, height: y.height}));
    });
    // Clipped to nothing until focused, as a skip link or a note for screen readers is. `clip` works only on
    // positioned boxes, and `overflow: clip` can leave a margin.
    const clipped = once(el => {
        const s = getComputedStyle(el), r = boxOf(el);
        const closed = (side, flow) => side <= 1 && (flow === 'hidden' || flow === 'clip' && s.overflowClipMargin === '0px');
        return s.display !== 'inline' && (closed(r.width, s.overflowX) || closed(r.height, s.overflowY)) ||
            /^inset\((?:50|100)%\)$/.test(s.clipPath) || positioned(s) && /^rect\((?:[01]px,? ?){4}\)$/.test(s.clip) ||
            clipped(holder(el));
    });
    // Believe that only if Chrome finds nothing of it on the screen either.
    function hidden(el, rect) {
        return clipped(el) && !(onscreen(rect) &&
            [.5, .1, .3, .7, .9].some(share => stackAt(rect, share).some(hit => contains(el, hit))));
    }
    // The shadows that can be seen, and how far each reaches from the edge it belongs to.
    function shadows(s) {
        if (s.boxShadow === 'none') return [];
        return s.boxShadow.split(/,(?![^(]*\))/).filter(shadow => !clear(shadow.replace(/ -?[\d.]+px.*/, '').trim())).map(shadow => {
            const [x, y, blur, spread] = shadow.match(/-?[\d.]+(?=px)/g).map(Number);
            return {inner: shadow.includes('inset'), reach: Math.max(Math.abs(x), Math.abs(y)) + blur + spread};
        });
    }
    const edge = (s, side) => clear(s[`border${side}Color`]) ? 0 : parseFloat(s[`border${side}Width`]);
    const painted = s => solid(s) || s.backgroundImage !== 'none' || sides.some(side => edge(s, side));
    // Paint that covers the whole box, unlike a plain frame or a picture that takes only a part of it.
    function solid(s) {
        return !clear(s.backgroundColor) || shadows(s).length > 0 || s.borderImageSource !== 'none' ||
            s.filter !== 'none' || s.backdropFilter !== 'none' || (s.outlineStyle !== 'none' && parseFloat(s.outlineWidth) > 0);
    }
    function parts(s, box, picture) {
        if (solid(s)) return [box];
        const {x, y, width, height, right, bottom} = box, [top, end, low, start] = sides.map(side => edge(s, side));
        return [picture, top && plain({x, y, width, height: top}), end && plain({x: right - end, y, width: end, height}),
                low && plain({x, y: bottom - low, width, height: low}), start && plain({x, y, width: start, height})].filter(Boolean);
    }

    // Every rule that can apply, with the selectors of nested rules written out in full.
    function* rules(list, parent = ':root') {
        for (const rule of list) {
            if (rule.disabled || rule.media && !win.matchMedia(rule.media.mediaText).matches) continue;
            const selector = rule.selectorText?.replaceAll('&', `:is(${parent})`) ?? parent;
            yield {rule, selector};
            let inner = [];
            try {
                inner = rule.cssRules || rule.styleSheet?.cssRules || [];
            } catch {
                // A stylesheet that failed to load doesn't let anyone read its rules.
            }
            yield* rules(inner, selector);
        }
    }
    let styled, counters, focusing;
    const FOCUS = /(?<!\\):focus(?:-visible|-within)?(?![\w-])/g;
    function readRules() {
        const drawn = /^(?:background-(?:color|image|position|size|clip|origin|attachment)|border-(?!collapse|spacing))/;
        const draws = style => Array.prototype.some.call(style, name => drawn.test(name) && style.getPropertyValue(name) !== 'revert');
        const reveals = /^(?:position|inset|top|right|bottom|left|clip|transform|translate|scale|opacity|visibility|display|(?:min-|max-)?(?:width|height|inline|block)|margin|overflow)/;
        const selectors = [];
        counters = new Set();
        focusing = [];
        for (const {rule, selector} of rules([...page('styleSheets')(), ...page('adoptedStyleSheets')()])) {
            if (rule.style && draws(rule.style)) selectors.push(selector);
            if (rule.style?.length && selector.search(FOCUS) >= 0)
                focusing.push({selector, reveals: Array.prototype.some.call(rule.style, name => reveals.test(name))});
            if (rule.constructor.name === 'CSSCounterStyleRule') counters.add(rule.name);
        }
        const list = `:is(${selectors.join()})`;
        styled = button => draws(button.style) || matches(button, list);
    }
    // Chrome draws a button itself until the page sets its background, border or corners, even to the values
    // they already had. Its computed `appearance` stays `auto` either way, so look for a rule that sets one.
    function native(el, s) {
        if (el.localName !== 'button' || s.appearance === 'none') return false;
        if (!styled) readRules();
        return !styled(el);
    }
    // Whether a style brings something that is out of sight into view once it has focus, as with a skip link, or marks
    // something beside it, as with a switch drawn over its own checkbox.
    function shownOnFocus(el) {
        if (!focusing) readRules();
        const split = /^(.*?)(?<!\\):focus(-visible|-within)?(?![\w-])([^\s>+~]*)(.*)$/s;
        const fits = (find, selector) => {
            try {
                return !!find(el, selector);
            } catch {
                // Such as a pseudo-class that can't follow ::part().
                return false;
            }
        };
        return focusing.some(({selector, reveals}) => {
            if (reveals && fits(matches, selector.replace(FOCUS, ':where(*)')) !== fits(matches, selector.replace(FOCUS, ':not(*)'))) return true;
            return selector.split(/,(?![^(]*\))/).some(one => {
                const [, before, kind, more, rest] = split.exec(one.trim()) || [];
                // Inside brackets, the first test has settled it.
                if (before === undefined || before.split('(').length !== before.split(')').length || !rest && kind !== '-within') return false;
                return fits(kind === '-within' ? (at, focused) => closest(parentOf(at), focused) : matches, `${before}:where(*)${more.replace(FOCUS, '')}`);
            });
        });
    }
    // A label stands in for its tick box or radio button, and for a button that chooses a file.
    function lost(el) {
        const labels = matches(el, `${toggle},input[type=file i]`) ? Array.from(el.labels || []) : [];
        return !labels.some(label => {
            const box = plain(boxOf(label));
            return box.width > 1 && box.height > 1 && visible(label) && !hidden(label, box);
        }) && !shownOnFocus(el);
    }
    const still = s => s.transform === 'none' && s.translate === 'none' && !transformed(s);
    // Moving something changes none of its colours. Turning, stretching or animating it can.
    const distorted = s => !/^(?:none|matrix\(1, 0, 0, 1, .*)$/.test(s.transform) || s.scale !== 'none' || s.rotate !== 'none' ||
        s.zoom !== '1';
    const transformed = s => distorted(s) || s.animationName !== 'none';
    // What ::before and ::after add. Plain words in the normal flow take a place of their own. Anything painted or moved
    // can lie behind or over other text, so say where it is: a box, or null if that isn't certain.
    function extras(el) {
        const found = [];
        for (const name of ['::before', '::after']) {
            const s = getComputedStyle(el, name);
            if (s.content === 'none' || s.content === 'normal' || s.display === 'none') continue;
            // An idle, transparent overlay paints nothing. Don't mistake a frame of a fade for one.
            if (s.opacity === '0' && s.display !== 'contents' && s.animationName === 'none' &&
                !Element.prototype.getAnimations.call(el).some(a => a.pending || a.playState === 'running')) continue;
            // One without words or paint only enlarges a hit area or clears a float.
            const words = !/^"\s*"$/.test(s.content), paint = painted(s);
            if (!words && !paint) continue;
            const loose = paint || s.position !== 'static' || !still(s) || s.textShadow !== 'none' ||
                sides.some(side => parseFloat(s[`margin${side}`]) < 0);
            const place = loose ? placeOf(el, s) : null;
            found.push({name, ink: !paint, loose, rects: place && (paint && still(s) ? parts(s, place, s.backgroundImage !== 'none' && place) : [place])});
        }
        return found;
    }
    // Only for one placed absolutely in a box that Chrome can name and that isn't stretched itself.
    function placeOf(el, s) {
        const [a, b, c, d, e, f] = s.transform === 'none' ? [1, 0, 0, 1, 0, 0] : (/^matrix\((.*)\)$/.exec(s.transform)?.[1] || '').split(', ').map(Number);
        if (s.position !== 'absolute' || f === undefined || s.translate !== 'none' || s.scale !== 'none' || s.rotate !== 'none' ||
            s.zoom !== '1' || s.animationName !== 'none' || shadows(s).length || s.filter !== 'none' || !(el instanceof HTMLElement)) return null;
        const base = getComputedStyle(el).position === 'static' ? offsetParent(el) : el;
        if (!base) return null;
        const its = getComputedStyle(base), box = boxOf(base), px = name => parseFloat(s[name]) || 0;
        if (its.position === 'static' || its.display === 'inline' || Math.abs(box.width - offsetWidth(base)) > 1 ||
            scrolledLeft(base) || scrolledTop(base)) return null;
        const own = s.boxSizing === 'border-box' ? [] : ['padding', 'border'];
        const edges = (...pair) => own.flatMap(kind => pair.map(side => px(`${kind}${side}${kind === 'border' ? 'Width' : ''}`))).reduce((sum, n) => sum + n, 0);
        const x = box.x + leftEdge(base) + px('left') + px('marginLeft'), y = box.y + topEdge(base) + px('top') + px('marginTop');
        const width = px('width') + edges('Left', 'Right'), height = px('height') + edges('Top', 'Bottom');
        // The box around its four corners, wherever a transform takes them.
        const [ox, oy] = s.transformOrigin.split(' ').map(parseFloat);
        const corners = [[0, 0], [width, 0], [0, height], [width, height]].map(([u, v]) =>
            [a * (u - ox) + c * (v - oy) + e + ox, b * (u - ox) + d * (v - oy) + f + oy]);
        const [us, vs] = [0, 1].map(axis => corners.map(corner => corner[axis]));
        return plain({x: x + Math.min(...us), y: y + Math.min(...vs), width: Math.max(...us) - Math.min(...us), height: Math.max(...vs) - Math.min(...vs)});
    }
    // A list marker can hold words, which aren't in any text node. Plain bullets can't, and plain numbers
    // look like the text beside them unless they have a colour of their own.
    function wordyMarker(el, s) {
        if (!s.display.includes('list-item')) return false;
        const type = s.listStyleType, {content, color} = getComputedStyle(el, '::marker');
        if (content === 'none' || content === '""') return false;
        if (content !== 'normal') return true;
        if (/^(?:none|disc|circle|square|disclosure-(?:open|closed))$/.test(type)) return false;
        if (color !== s.color || !/^(?:decimal(?:-leading-zero)?|(?:lower|upper)-(?:alpha|latin|roman))$/.test(type)) return true;
        if (!styled) readRules();
        return counters.has(type);
    }

    const words = text => text.toLowerCase().match(/[\p{L}\p{N}]+/gu) || [];
    function textIn(el, accept) {
        const walk = treeWalker(el, NodeFilter.SHOW_TEXT), found = [];
        for (let seen = 0, node; seen < 100 && (node = walk.nextNode()); seen++)
            if (accept(parentOf(node), node)) found.push(node.data);
        return found.join(' ');
    }
    // Compare wording inside the page; report only whether it matched. A one-letter
    // word is more likely a key hint or an icon, so the name may leave it out.
    function nameIssue(el) {
        const ids = (attribute(el, 'aria-labelledby') || '').split(/\s+/).filter(Boolean);
        const parts = ids.map(id => elementById(id)).filter(Boolean);
        const name = parts.length ? parts.map(textOf).join(' ') : attribute(el, 'aria-label') || '';
        if (!name.trim()) return false;
        const label = textIn(el, (e, node) => {
            range.selectNodeContents(node);
            return visible(e) && !hidden(e, range.getBoundingClientRect());
        });
        const long = (text, least) => words(text).filter(word => word.length >= least).join(' ');
        return long(label, 2) !== '' && ![1, 2].some(least => long(name, least).includes(long(label, least)));
    }
    // WCAG 2.5.8 excepts a link in a sentence, where the words beside it set the height of the line. Words on one of its own
    // lines settle that. Three elsewhere in its block only suggest it, and a separator between menu links does neither.
    function inSentence(el) {
        if (!matches(el, 'a[href]:not([role]),[role=link i]') || getComputedStyle(el).display !== 'inline') return false;
        const blockOf = up => {
            while (parentOf(up) && getComputedStyle(up).display === 'inline') up = parentOf(up);
            return up;
        };
        const block = blockOf(el), lines = Array.from(fragmentsOf(el), plain);
        let beside = false;
        const around = textIn(block, (e, node) => {
            if (closest(e, controls) || !wordy(node.data)) return false;
            range.selectNodeContents(node);
            // Only a full stop may be left of the text on that line, so look for a piece wider than it is high.
            beside ||= visible(e) && blockOf(e) === block && Array.from(range.getClientRects(), plain).some(r => r.width > r.height &&
                !hidden(e, r) && lines.some(line => r.top < line.top + line.height / 2 && r.bottom > line.top + line.height / 2));
            return true;
        });
        if (beside && textIn(el, (e, node) => visible(e) && wordy(node.data))) return 'sure';
        return (beside || words(around).length >= 3) && 'maybe';
    }
    // A link has a box for each of its lines, only as high as the text. What it holds, such as a picture, takes clicks too,
    // and so does the label of a tick box or a radio button. Return the box with the longest short side.
    function largest(el, fragments) {
        const short = box => Math.min(box.width, box.height), larger = (a, b) => short(b) > short(a) ? b : a;
        const best = fragments.reduce(larger);
        if (short(best) >= floor) return best;
        const held = Array.prototype.slice.call(el.querySelectorAll('*'), 0, 50);
        if (matches(el, toggle)) held.push(...el.labels || []);
        return held.filter(child => visible(child) && getComputedStyle(child).pointerEvents !== 'none')
            .flatMap(child => Array.from(fragmentsOf(child), plain)).reduce(larger, best);
    }
    // Whether a click on `top` works this control. A link inside a label goes its own way.
    function reaches(top, el) {
        return !!top && (contains(el, top) || closest(top, 'label')?.control === el && !contains(closest(top, 'label'), closest(top, controls)));
    }
    // Enlarged hit areas (padding on a pseudo-element, an associated label) aren't
    // in the box. Probe a centred square, at most 4 px between points.
    function hitSquare(el, r, side) {
        const cx = r.x + r.width / 2, cy = r.y + r.height / 2;
        const steps = Math.ceil((side - 1) / 4), at = i => -side / 2 + .5 + i * (side - 1) / steps;
        for (let i = 0; i <= steps; i++) for (let j = 0; j <= steps; j++) {
            const top = elementFromPoint(cx + at(i), cy + at(j));
            if (!reaches(top, el)) return false;
        }
        return true;
    }

    // An overlaid submit button may occupy space reserved for it, not the search text.
    // Only infer the arrangement: hit samples cannot establish focus or activation.
    function searchInset(field, button) {
        const {el: input, rect} = field, {el: submit, rect: inset} = button;
        if (!field.hit || !button.hit || Math.min(rect.height, inset.width, inset.height) < floor ||
            !matches(input, 'input:enabled:not([readonly])') ||
            !matches(submit, 'button:enabled,input:enabled') || !input.form || input.form !== submit.form ||
            parentOf(input) !== parentOf(submit) || !covers(rect, inset)) return;
        // The inert Audit preview replaces submit buttons with inert buttons.
        const type = idCounts && tagOf(submit) === 'button' ? attribute(submit, 'dv-button-type') : submit.type;
        if (type !== 'submit' || input.type !== 'search' && !(input.type === 'text' && matches(input.form, '[role=search i]'))) return;
        const style = getComputedStyle(input), action = getComputedStyle(submit);
        const unavailable = '[aria-disabled=true i],[aria-hidden=true i]';
        if (action.position !== 'absolute' || style.writingMode !== 'horizontal-tb' || transformed(action) ||
            closest(input, unavailable) || closest(submit, unavailable)) return;
        for (let up = input; up; up = parentOf(up)) if (transformed(getComputedStyle(up))) return;
        const left = rect.left + parseFloat(style.borderLeftWidth) + parseFloat(style.paddingLeft);
        const right = rect.right - parseFloat(style.borderRightWidth) - parseFloat(style.paddingRight);
        const height = rect.height - parseFloat(style.borderTopWidth) - parseFloat(style.borderBottomWidth) -
            parseFloat(style.paddingTop) - parseFloat(style.paddingBottom);
        const padding = parseFloat(style.paddingInlineEnd), font = parseFloat(style.fontSize);
        const occupied = style.direction === 'rtl' ? inset.right - rect.left : rect.right - inset.left;
        if (!(padding >= occupied && right - left >= floor && height >= font && font > 0 && style.textIndent === '0px')) return;
        const y = rect.top + rect.height / 2;
        if (elementFromPoint(left + 1, y) !== input || elementFromPoint(right - 1, y) !== input) return;
        return {padding_px: padding, occupied_px: occupied};
    }
    const collide = (a, b) => Math.min(a.right, b.right) - Math.max(a.left, b.left) >= 2 &&
        Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top) >= 2;

    const order = list => new Map(Array.from(list, (node, i) => [node, i]));
    const places = once(el => order(childrenOf(el))), nodes = once(el => order(nodesOf(el)));
    const where = once(el => parentOf(el) ? `${where(parentOf(el))} > :nth-child(${places(parentOf(el)).get(el) + 1})` : 'html');
    const textId = (el, node) => `${where(el)} [childNodes[${nodes(el).get(node)}]]`;

    // What a narrow viewport cuts off or pushes out of reach, and the outermost elements that make the page scroll
    // sideways. Return paths of text and of controls without any.
    function cutOff() {
        const cut = [], gone = [], wide = new Set(), {clientWidth, scrollWidth} = scroller;
        const flow = once(el => getComputedStyle(el).overflowX);
        // The page takes its overflow from the root, or else from the body. If it hides that, nobody can scroll to it.
        const outer = body && flow(root) === 'visible' ? body : root, locked = /hidden|clip/.test(flow(outer));
        const overflow = locked ? 0 : scrollWidth - clientWidth, rtl = getComputedStyle(body || root).direction === 'rtl';
        const past = r => r.width > 0 && r.height > 0 && (rtl ? r.left < -1 : r.right > clientWidth + 1);
        // Something further out sticks out as well, or cuts this off.
        const within = el => {
            while (el && el !== body && el !== root && !past(boxOf(el)) && flow(el) === 'visible') el = parentOf(el);
            return el === body || el === root;
        };
        function look(el, lines, id) {
            for (let box = el; box; box = holder(box)) {
                if (/auto|scroll/.test(flow(box))) return;
                if (!/hidden|clip/.test(flow(box))) continue;
                const {left, right, width, height} = box === outer ? {...screen, right: clientWidth} : boxOf(box);
                // A box this small hides its text at every width, on purpose.
                if (width <= 1 || height <= 1) return;
                if (lines.every(l => l.left >= right || l.right <= left)) return gone.push(id);
                if (lines.some(l => l.right > right + 1 || l.left < left - 1)) return cut.push(id);
            }
        }
        const walker = treeWalker(root, NodeFilter.SHOW_ELEMENT | NodeFilter.SHOW_TEXT);
        for (let node = walker.currentNode; node; node = walker.nextNode()) {
            const text = node.nodeType === Node.TEXT_NODE, el = text ? parentOf(node) : node;
            if (text ? !/\S/.test(node.data) || closest(el, 'head,script,style,template') : el === root || el === body) continue;
            if (!visible(el)) continue;
            if (text) range.selectNodeContents(node);
            const lines = text ? Array.from(range.getClientRects(), plain) : [plain(boxOf(el))];
            if (overflow > 0 && lines.some(past) && within(text ? el : parentOf(el))) wide.add(where(el));
            if (text && lines.length) look(el, lines, textId(el, node));
            else if (!text && matches(el, controls) && !/\S/.test(textOf(el))) look(parentOf(el), lines, where(el));
        }
        return {overflow, wide: [...wide], cut, gone};
    }
    // Faults in the markup, by Lighthouse's name for each. Leave out what nobody meets: hidden, inert, or shown only without
    // scripts. Where a name could come from anything at all, don't say that there is none.
    function markup() {
        const known = new Set(`alert alertdialog application article banner blockquote button caption cell checkbox code columnheader combobox
            comment complementary contentinfo definition deletion dialog directory document emphasis feed figure form generic graphics-document
            graphics-object graphics-symbol grid gridcell group heading image img insertion link list listbox listitem log main mark marquee math
            menu menubar menuitem menuitemcheckbox menuitemradio meter navigation none note option paragraph presentation progressbar radio
            radiogroup region row rowgroup rowheader scrollbar search searchbox sectionfooter sectionheader separator slider spinbutton status
            strong subscript suggestion superscript switch tab table tablist tabpanel term text textbox time timer toolbar tooltip tree treegrid
            treeitem`.split(/\s+/));
        // Browsers also accept the common misspelling "labeledby".
        const states = new Set(`activedescendant atomic autocomplete braillelabel brailleroledescription busy checked colcount colindex colindextext
            colspan controls current describedby description details disabled dropeffect errormessage expanded flowto grabbed haspopup hidden
            invalid keyshortcuts label labeledby labelledby level live modal multiline multiselectable orientation owns placeholder posinset
            pressed readonly relevant required roledescription rowcount rowindex rowindextext rowspan selected setsize sort valuemax valuemin
            valuenow valuetext`.split(/\s+/));
        const needs = {checkbox: 'aria-checked', combobox: 'aria-expanded', heading: 'aria-level', menuitemcheckbox: 'aria-checked',
            menuitemradio: 'aria-checked', meter: 'aria-valuenow', radio: 'aria-checked', scrollbar: 'aria-valuenow', slider: 'aria-valuenow',
            switch: 'aria-checked'};
        const found = [], boxed = new Set(), all = page('querySelectorAll'), blank = text => !/\S/.test(text || '');
        const note = (code, el, more) => {
            const loc = el ? where(el) : 'document';
            let box;
            if (el && el.nodeType === Node.ELEMENT_NODE && !boxed.has(loc)) {
                boxed.add(loc);
                const r = boxOf(el);
                if (r.width > 0 && r.height > 0) {
                    const p = placed(r);
                    box = {x: Number(p.x.toFixed(1)), y: Number(p.y.toFixed(1)), w: Number(p.w.toFixed(1)), h: Number(p.h.toFixed(1))};
                }
            }
            found.push({code, where: loc, ...(box && {box}), ...more});
        };
        const says = (el, ...names) => names.some(name => !blank(attribute(el, name)));
        const tokens = (el, name) => (attribute(el, name) || '').split(/\s+/).filter(Boolean);
        const pointed = el => tokens(el, 'aria-labelledby').some(id => elementById(id));
        const met = once(el => visible(el) && !closest(el, '[aria-hidden=true i],[inert],noscript'));
        const roles = el => tokens(el, 'role').map(name => name.toLowerCase());
        const role = once(el => roles(el).find(name => known.has(name) || name.startsWith('doc-')) || '');
        const plainly = el => role(el) === 'none' || role(el) === 'presentation';
        const custom = el => tagOf(el).includes('-');
        // Private characters, as icon fonts use, say nothing.
        const drawn = (el, nothing) => ['::before', '::after'].some(name => !nothing.test(getComputedStyle(el, name).content));
        const unsaid = /^(?:none|normal|["\s\p{Co}]*)$/u, undrawn = /^(?:none|normal|"\s*")$/;
        function speaks(el) {
            const walk = treeWalker(el, NodeFilter.SHOW_ELEMENT | NodeFilter.SHOW_TEXT);
            for (let node = el; node;) {
                const text = node.nodeType === Node.TEXT_NODE, silent = !text && node !== el && matches(node, '[aria-hidden=true i],script,style,template,select,textarea');
                if (text ? !blank(node.data) : !silent && (says(node, 'aria-label', 'title', 'alt') || pointed(node) || shadowOf(node) || drawn(node, unsaid)))
                    return true;
                if (!silent) node = walk.nextNode();
                else while (!(node = walk.nextSibling()) && walk.parentNode());
            }
            return false;
        }
        const labelled = el => says(el, 'aria-label', 'title') || pointed(el) || Array.from(el.labels || []).some(speaks);

        for (const el of all('a[href],button,summary,input,select,textarea,[role]')) {
            const tag = tagOf(el), type = tag === 'input' ? el.type : tag;
            let code, content = false, unsure = false;
            if (type === 'hidden') continue;
            if (type === 'image') code = !says(el, 'alt') && 'input-image-alt';
            else if (tag === 'input' && /^(?:button|submit|reset)$/.test(type))
                code = (type === 'button' || attribute(el, 'value') !== null) && !says(el, 'value') && 'input-button-name';
            else if (/^(?:input|select|textarea)$/.test(tag)) {
                code = says(el, 'placeholder') ? 'placeholder-only' : tag === 'select' ? 'select-name' : 'label';
                // The button beside a search field can stand in for its label.
                unsure = code === 'placeholder-only' && (type === 'search' || role(el) === 'searchbox' || !!closest(el, 'search,[role=search i]'));
            } else if (tag === 'button' || tag === 'summary') [code, content] = ['button-name', true];
            else if (/^(?:button|menuitem|menuitemcheckbox|menuitemradio|tab|treeitem)$/.test(role(el)) || role(el) === 'link' && !matches(el, 'a[href]'))
                [code, content] = ['aria-command-name', true];
            else if (/^(?:checkbox|radio|switch)$/.test(role(el))) [code, content] = ['aria-toggle-field-name', true];
            else if (/^(?:combobox|listbox|searchbox|slider|spinbutton|textbox)$/.test(role(el))) code = !el.querySelector('input,select,textarea') && 'aria-input-field-name';
            else if (matches(el, 'a[href]')) [code, content] = ['link-name', true];
            if (code && met(el) && !labelled(el) && !(content && speaks(el))) note(code, el, unsure && {unsure});
        }
        const nativeRoles = 'input[type=checkbox i],input[type=radio i],input[type=range i],meter,option,select,h1,h2,h3,h4,h5,h6';
        for (const el of all('[role]')) {
            if (!role(el)) {
                if (roles(el).length && roles(el).every(name => /^[a-z-]+$/.test(name)) && met(el)) note('aria-roles', el);
            } else if (needs[role(el)] && attribute(el, needs[role(el)]) === null && !matches(el, nativeRoles) && met(el)) note('aria-required-attr', el);
        }
        for (const el of all('*'))
            if (attributeNames(el).some(name => name.startsWith('aria-') && !states.has(name.slice(5))) && met(el)) note('aria-valid-attr', el);
        for (const el of all('a[href],button,input,select,textarea,summary,[tabindex],[contenteditable]'))
            if (closest(el, '[aria-hidden=true i]') && stops(el) && !matches(el, ':disabled') && !closest(el, '[inert],noscript') && visible(el)) note('aria-hidden-focus', el);

        for (const el of all('img,object,video,svg[role],[role=img i],[role=image i]')) {
            const tag = tagOf(el), thin = ['width', 'height'].some(side => parseFloat(attribute(el, side)) <= 1);
            if (plainly(el) || !met(el)) continue;
            // Without sound, there is nothing to caption.
            if (tag === 'video') {
                if (attribute(el, 'muted') === null && !Array.prototype.some.call(childrenOf(el), child =>
                    matches(child, 'track:not([kind]),track[kind=captions i],track[kind=subtitles i]'))) note('video-caption', el);
            } else if (labelled(el)) continue;
            // A dot that counts visitors or keeps things apart isn't a picture, and a caption can speak for one.
            else if (tag === 'img') {
                if (attribute(el, 'alt') === null && !thin && !closest(el, 'figure')?.querySelector('figcaption')) note('image-alt', el);
            } else if ((tag !== 'svg' || /^(?:img|image|graphics-)/.test(role(el))) && !speaks(el))
                note(tag === 'svg' ? 'svg-img-alt' : tag === 'object' ? 'object-alt' : 'image-alt', el);
        }

        // Screen readers look through plain wrappers, so what is inside one counts as inside the list around it.
        const wrapper = el => matches(el, 'div:not([role]),span:not([role])');
        for (const el of all('li,dt,dd')) {
            const item = tagOf(el) === 'li';
            let home = parentOf(el);
            while (home && wrapper(home)) home = parentOf(home);
            if (home && !attribute(el, 'role') && !matches(home, item ? 'ul,ol,menu,[role=list i]' : 'dl') && !custom(home) && met(el))
                note(item ? 'listitem' : 'dlitem', el);
        }
        for (const el of all('ul,ol,dl')) {
            const fits = tagOf(el) === 'dl' ? 'dt,dd' : 'li,[role=listitem i]';
            if ((!role(el) || role(el) === 'list') && met(el) && Array.prototype.some.call(nodesOf(el), node =>
                node.nodeType === Node.TEXT_NODE ? !blank(node.data)
                    : node.nodeType === Node.ELEMENT_NODE && !matches(node, fits) && !custom(node) && !(wrapper(node) && node.querySelector(fits)) &&
                        met(node) && speaks(node)))
                note(tagOf(el) === 'dl' ? 'definition-list' : 'list', el);
        }
        for (const el of all('iframe,frame')) {
            const {width, height} = getComputedStyle(el), dot = parseFloat(width) <= 1 && parseFloat(height) <= 1;
            if (!dot && !/^\s*-/.test(attribute(el, 'tabindex')) && !plainly(el) && met(el) && !labelled(el)) note('frame-title', el);
        }
        const cells = once(table => new Set(Array.from(table.querySelectorAll('td[id],th[id]'), cell => attribute(cell, 'id'))));
        for (const el of all('td[headers],th[headers]'))
            if (tokens(el, 'headers').some(id => id === attribute(el, 'id') || !cells(closest(el, 'table'))?.has(id)) && met(el)) note('td-headers-attr', el);
        let last = 0;
        for (const el of all('h1,h2,h3,h4,h5,h6,[role=heading i]')) {
            if (role(el) && role(el) !== 'heading' || !met(el) || !speaks(el)) continue;
            const level = +attribute(el, 'aria-level') || +/^h([1-6])$/.exec(tagOf(el))?.[1] || 2;
            if (last && level > last + 1) note('heading-order', el);
            last = level;
        }
        if (!last && body && words(shownText(body)).length >= 100) note('no-heading');

        const unescaped = text => {
            try {
                return decodeURIComponent(text);
            } catch {
                return text;
            }
        };
        // With a base address, even #part leads to another page.
        const local = !page('querySelector')('base[href]'), named = new Set(Array.from(all('a[name]'), el => attribute(el, 'name')));
        let opening = true;
        for (const el of all('a[href]')) {
            const to = /^(?:about:srcdoc)?#(.+)$/s.exec(attribute(el, 'href').trim())?.[1].replace(/:~:.*$/s, '');
            opening &&= to !== undefined;
            if (!met(el) || role(el) && role(el) !== 'link') continue;
            const text = textIn(el, up => !closest(up, '[aria-hidden=true i]')).trim();
            if (to && local && !/^[/!]|^top$/i.test(to) && ![to, unescaped(to)].some(id => elementById(id) || named.has(id))) {
                // The first links on a page that only show on focus, or say so, are there to skip the menus.
                const r = boxOf(el), away = r.right + scrollX <= 0 || r.bottom + scrollY <= 0;
                note(opening && (/\bskip\b|\bjump to\b/i.test(text) || clipped(el) || away) ? 'skip-link' : 'broken-fragment', el);
            }
            if (/^(?:https?:\/\/|www\.)\S+$/i.test(text) || /^(?:(?:click |press |tap )?here|(?:read |see |view |learn )?more)$/.test(words(text).join(' '))) {
                if (!says(el, 'aria-label', 'title', 'aria-labelledby', 'aria-describedby') && !el.querySelector('[alt]:not([alt=""]),[aria-label],[title]')) note('link-text', el);
            }
            // The words around a link are those that its box, or a plain wrapper of it, stands between.
            const said = up => words(Array.prototype.map.call(nodesOf(up), node => node.nodeType === Node.TEXT_NODE ? node.data : ' ').join('')).length;
            const wraps = [el];
            let beside = parentOf(el);
            while (beside && !said(beside) && getComputedStyle(beside).display === 'inline') wraps.push(beside), beside = parentOf(beside);
            if (!beside || said(beside) < 3 || getComputedStyle(el).display !== 'inline') continue;
            const around = getComputedStyle(beside), {color} = getComputedStyle(el), ink = hex(color), other = hex(around.color);
            const cue = part => {
                const s = getComputedStyle(part);
                return s.textDecorationLine !== 'none' || painted(s) || drawn(part, undrawn) || matches(part, media) || contains(el, part) && s.color !== color ||
                    ['fontFamily', 'fontSize', 'fontStyle', 'fontWeight', 'fontVariantCaps', 'textTransform', 'textShadow', 'opacity'].some(k => s[k] !== around[k]);
            };
            if (ink !== other && ink?.length === 7 && other?.length === 7 && ![...wraps, ...el.querySelectorAll('*')].some(cue))
                note('link-in-text-block', el, {foreground: ink, background: [other]});
        }

        const keys = new Set();
        for (const el of all('[accesskey]')) if (met(el)) for (const key of new Set(tokens(el, 'accesskey').map(key => key.toLowerCase()))) {
            if (keys.has(key)) note('accesskeys', el);
            keys.add(key);
        }
        for (const el of all('[tabindex]')) if (parseInt(attribute(el, 'tabindex'), 10) > 0 && met(el)) note('tabindex', el);
        for (const el of all('input,textarea')) {
            const guard = closest(el, '[onpaste],[dv-onpaste]'), does = guard && (attribute(guard, 'onpaste') ?? attribute(guard, 'dv-onpaste'));
            if (!blank(does) && /^\s*(?:event\.preventDefault\(\)\s*;?)?\s*(?:return\s+false\s*;?)?\s*$/.test(does) && matches(el, ':read-write') && met(el)) note('paste-preventing-inputs', el);
        }
        // Up to 20 hours. A page that moves on at once is a redirect, not a time limit.
        if (Array.from(all('meta[http-equiv=refresh i],meta[name=dv-refresh]')).some(el => {
            const wait = parseFloat(attribute(el, 'content'));
            return wait > 0 && wait <= 72000 && !closest(el, 'noscript');
        })) note('meta-refresh');
        // Hollow/facade controls: look or act clickable without a button/link role or keyboard focus.
        for (const el of all('*')) {
            if (!met(el) || matches(el, 'html,body,svg,svg *,math,math *') || matches(el, controls) ||
                closest(el, `${controls},label,summary`) || role(el) || stops(el)) continue;
            const hasClick = attribute(el, 'onclick') !== null || attribute(el, 'dv-onclick') !== null;
            const ptr = getComputedStyle(el).cursor === 'pointer' && (!parentOf(el) || getComputedStyle(parentOf(el)).cursor !== 'pointer');
            if (hasClick || ptr && speaks(el)) note('clickable-non-control', el);
        }
        // Helpers for colour-polarity, forced-colors and value-hierarchy probes.
        const srgbLum = rgb => {
            const [r, g, b] = rgb.slice(0, 3).map(ch => {
                const c = ch / 255;
                return c <= .04045 ? c / 12.92 : ((c + .055) / 1.055) ** 2.4;
            });
            return .2126 * r + .7152 * g + .0722 * b;
        };
        const lumRatio = (a, b) => {
            const la = srgbLum(a), lb = srgbLum(b);
            return (Math.max(la, lb) + .05) / (Math.min(la, lb) + .05);
        };
        const opaqueBg = el => {
            for (let up = parentOf(el); up; up = parentOf(up)) {
                const rgba = colour(getComputedStyle(up).backgroundColor);
                if (rgba && rgba[3] === 1) return rgba;
            }
            return [255, 255, 255, 1];
        };
        const forcedSelectors = [];
        const walkForced = (list, active = false) => {
            for (const rule of list) {
                if (rule.disabled) continue;
                const isForced = active || !!(rule.media && /forced-colors\s*:\s*active/i.test(rule.media.mediaText));
                if (isForced && rule.selectorText) forcedSelectors.push(rule.selectorText);
                try {
                    if (rule.cssRules) walkForced(rule.cssRules, isForced);
                    else if (rule.styleSheet?.cssRules) walkForced(rule.styleSheet.cssRules, isForced);
                } catch {
                    // Stylesheet unavailable.
                }
            }
        };
        walkForced([...page('styleSheets')(), ...page('adoptedStyleSheets')()]);
        const forcedList = forcedSelectors.length ? `:is(${forcedSelectors.join()})` : '';
        const matchesForced = el => {
            if (!forcedList) return false;
            try { return matches(el, forcedList); } catch { return false; }
        };
        // color-forced-colors: solid filled controls without border, outline or forced-colors fallback.
        for (const el of all('button,[role=button],input:not([type=hidden i]):not([type=checkbox i]):not([type=radio i]),select,textarea')) {
            if (!met(el) || matches(el, ':disabled') || closest(el, '[inert]')) continue;
            const s = getComputedStyle(el);
            if (native(el, s) || clear(s.backgroundColor)) continue;
            const bg = colour(s.backgroundColor), parentBg = opaqueBg(el);
            if (!bg || bg[3] < 1 || hex(s.backgroundColor) === hex(`rgb(${parentBg[0]},${parentBg[1]},${parentBg[2]})`)) continue;
            const hasBorder = sides.some(side => edge(s, side) > 0);
            const hasOutline = s.outlineStyle !== 'none' && parseFloat(s.outlineWidth) > 0;
            if (!hasBorder && !hasOutline && !matchesForced(el)) note('forced-colors-boundary', el);
        }
        // shape-media-proportion: stretched img (object-fit: fill) or svg (preserveAspectRatio="none").
        for (const el of all('img,svg')) {
            if (!met(el)) continue;
            const r = boxOf(el);
            if (r.width < 16 || r.height < 16) continue;
            let iw = 0, ih = 0;
            if (tagOf(el) === 'img') {
                if (getComputedStyle(el).objectFit !== 'fill') continue;
                if (el.naturalWidth > 0 && el.naturalHeight > 0) {
                    [iw, ih] = [el.naturalWidth, el.naturalHeight];
                } else {
                    iw = parseFloat(attribute(el, 'width'));
                    ih = parseFloat(attribute(el, 'height'));
                }
            } else {
                if (!(attribute(el, 'preserveAspectRatio') || '').trim().startsWith('none')) continue;
                const vb = (attribute(el, 'viewBox') || '').trim().split(/[\s,]+/).map(Number);
                if (vb.length === 4 && vb[2] > 0 && vb[3] > 0) [iw, ih] = [vb[2], vb[3]];
            }
            if (iw > 0 && ih > 0) {
                const rendered = r.width / r.height, intrinsic = iw / ih;
                const distortion = Math.max(rendered / intrinsic, intrinsic / rendered);
                if (distortion > 1.05) note('media-aspect-distorted', el, {distortion: Number(distortion.toFixed(2))});
            }
        }
        // color-value-hierarchy: adjacent differently hued solid controls with nearly equal greyscale luminance.
        const filledByParent = new Map();
        for (const el of all('button,[role=button],a[href]')) {
            if (!met(el) || matches(el, ':disabled') || closest(el, '[inert]')) continue;
            const s = getComputedStyle(el);
            if (native(el, s)) continue;
            const bgHex = hex(s.backgroundColor), bg = colour(s.backgroundColor);
            if (!bgHex || bgHex.length !== 7 || !bg || bg[3] < 1) continue;
            const parentBg = opaqueBg(el);
            if (bgHex === hex(`rgb(${parentBg[0]},${parentBg[1]},${parentBg[2]})`)) continue;
            const r = plain(boxOf(el));
            if (r.width < 12 || r.height < 12) continue;
            const chroma = Math.max(bg[0], bg[1], bg[2]) - Math.min(bg[0], bg[1], bg[2]);
            const hasBorder = sides.some(side => edge(s, side) > 0);
            const p = parentOf(el);
            if (!filledByParent.has(p)) filledByParent.set(p, []);
            filledByParent.get(p).push({el, r, bg, bgHex, chroma, weight: s.fontWeight, hasBorder});
        }
        for (const group of filledByParent.values()) {
            for (let i = 0; i + 1 < group.length; i++) {
                const a = group[i], b = group[i + 1];
                if (a.bgHex === b.bgHex || (a.chroma < 40 && b.chroma < 40)) continue;
                if (Math.abs(a.r.height - b.r.height) > 4 || a.weight !== b.weight || a.hasBorder !== b.hasBorder) continue;
                const dx = Math.max(0, a.r.left - b.r.right, b.r.left - a.r.right);
                const dy = Math.max(0, a.r.top - b.r.bottom, b.r.top - a.r.bottom);
                if (Math.max(dx, dy) > 32) continue;
                if (lumRatio(a.bg, b.bg) < 1.15) note('value-hierarchy-flat', b.el);
            }
        }
        // Scan stylesheets once for orientation-lock, reduced-motion, hover-only-content,
        // forced-colors text-clip, P3 fallbacks, and safe-area-inset.
        let hasReducedMotion = false;
        let hasPauseControl = false;
        let hasSafeAreaInset = false;
        let cueBadBg = false;
        const p3Rules = [];
        for (const el of all('button,[role=button],a[href],summary,input[type=button i]')) {
            if (!met(el)) continue;
            const label = ((el.textContent || '') + ' ' + (attribute(el, 'aria-label') || '') + ' ' + (attribute(el, 'title') || '')).trim();
            if (/\b(?:pause|stop|freeze|mute\s+animation)\b/i.test(label)) {
                hasPauseControl = true;
                break;
            }
        }
        const orientationHideSelectors = [];
        const hoverNoPointerSelectors = [];
        const hoverInteractiveSelectors = [];
        const walkExtraRules = (list, mediaText = '', inSupports = false) => {
            for (const rule of list) {
                if (rule.disabled) continue;
                const ownMedia = rule.media?.mediaText || '';
                const combined = ownMedia ? (mediaText ? `${mediaText} ${ownMedia}` : ownMedia) : mediaText;
                const condText = rule.conditionText || '';
                const nowSupports = inSupports || (rule.constructor && rule.constructor.name === 'CSSSupportsRule' && /display-p3|color\(/i.test(condText));
                const rawText = rule.cssText || '';
                if (/safe-area-inset-/i.test(rawText)) hasSafeAreaInset = true;
                if (/prefers-reduced-motion\s*:\s*reduce/i.test(combined)) hasReducedMotion = true;
                if (rule.selectorText && rule.style) {
                    if (/::cue\b/i.test(rule.selectorText)) {
                        const rawBg = (rule.style.getPropertyValue('background-color') || '').trim().toLowerCase();
                        const rawBgShort = (rule.style.getPropertyValue('background') || '').trim().toLowerCase();
                        if (rawBg || rawBgShort === 'none' || rawBgShort === 'transparent') {
                            const bgParsed = rawBg ? colour(rawBg) : [0, 0, 0, 0];
                            if (bgParsed && bgParsed[3] < 0.7) cueBadBg = true;
                        }
                    }
                    if (/orientation\s*:/i.test(combined) &&
                        (rule.style.display === 'none' || rule.style.visibility === 'hidden')) {
                        orientationHideSelectors.push(rule.selectorText);
                    }
                    if (/:hover\b/i.test(rule.selectorText) && rule.style.pointerEvents === 'none') {
                        hoverNoPointerSelectors.push(rule.selectorText.replace(/:hover\b/gi, ''));
                    }
                    if (/:hover\b/i.test(rule.selectorText) &&
                        (rule.style.transform && rule.style.transform !== 'none' ||
                         rule.style.boxShadow && rule.style.boxShadow !== 'none' ||
                         rule.style.backgroundColor && !clear(rule.style.backgroundColor))) {
                        for (const part of rule.selectorText.split(/,(?![^(]*\))/)) {
                            if (/:hover\b/i.test(part)) hoverInteractiveSelectors.push(part.replace(/:hover\b/gi, '').trim());
                        }
                    }
                    if (!nowSupports && /color\s*\(\s*display-p3/i.test(rawText)) {
                        const decls = rawText.replace(/^[^{]*\{|\}[^}]*$/g, '').split(';').map(x => x.trim()).filter(Boolean);
                        const p3Props = new Set();
                        const srgbProps = new Set();
                        for (const decl of decls) {
                            const idx = decl.indexOf(':');
                            if (idx <= 0) continue;
                            const prop = decl.slice(0, idx).trim().toLowerCase();
                            const val = decl.slice(idx + 1).trim();
                            if (/color\s*\(\s*display-p3/i.test(val)) p3Props.add(prop);
                            else if (/(?:#[0-9a-f]{3,8}\b|rgba?\(|hsla?\(|oklch\(|lab\(|lch\(|color-mix\()/i.test(val)) srgbProps.add(prop);
                        }
                        for (const prop of p3Props) {
                            if (!srgbProps.has(prop)) {
                                p3Rules.push(rule.selectorText);
                                break;
                            }
                        }
                    }
                }
                try {
                    if (rule.cssRules) walkExtraRules(rule.cssRules, combined, nowSupports);
                    else if (rule.styleSheet?.cssRules) walkExtraRules(rule.styleSheet.cssRules, combined, nowSupports);
                } catch {
                    // Stylesheet unavailable.
                }
            }
        };
        walkExtraRules([...page('styleSheets')(), ...page('adoptedStyleSheets')()]);
        const rtlCharRe = /[\u0590-\u08FF]/;
        const ltrTokenRe = /(?:https?:\/\/\S+|[A-Za-z0-9]+(?:[\/._-][A-Za-z0-9]+)+)/;
        const unsafeAmtRe = /(?:(?<![\d.])\.\d+|(?<!\d)\d+\.0+)\s*(?:mg|mcg|µg|ug|mL|ml|IU|mmol|mEq|units?)\b|(?<!\d)\d+(?:\.\d+)?(?:mg|mcg|µg|ug|mL|ml|IU|mmol|mEq)\b/;
        const orphanMarkRe = /^[\u0300-\u036F\u200D]|\u200D$/;
        const regIndRe = /[\u{1F1E6}-\u{1F1FF}]+/gu;
        const errorTargets = new Set(all('[role=alert i],.error,.field-error,.form-error'));
        for (const el of all('[aria-errormessage]')) {
            for (const id of tokens(el, 'aria-errormessage')) {
                const target = elementById(id);
                if (target) errorTargets.add(target);
            }
        }
        const cursiveScriptRe = /[\u0600-\u077F\u0900-\u0D7F]/;
        const mathAlphaRe = /[\u{1D400}-\u{1D7FF}]/u;
        const cjkOrRtlRe = /[\u0590-\u08FF\u3040-\u30FF\u4E00-\u9FFF\uAC00-\uD7AF]/;
        const hasForcedClipFallback = forcedSelectors.some(sel => /background-clip|text-fill-color/i.test(sel)) ||
            [...page('styleSheets')(), ...page('adoptedStyleSheets')()].some(sh => {
                try {
                    return Array.from(sh.cssRules || []).some(r =>
                        r.media && /forced-colors\s*:\s*active/i.test(r.media.mediaText || '') &&
                        /background-clip|text-fill-color|-webkit-text-fill-color/i.test(r.cssText || ''));
                } catch { return false; }
            });
        // Single CSS-first pass for scrollable regions, silent truncation, reading order, cramped line boxes, motion, clipboard, error wrap, bidi, and new art-history rules.
        let flaggedAnim = hasPauseControl || hasReducedMotion;
        let flashHits = 0;
        let topStickyHeight = 0;
        for (const el of all('*')) {
            if (!met(el) || matches(el, 'html,body,svg,svg *')) continue;
            const s = getComputedStyle(el);
            const ox = s.overflowX, oy = s.overflowY;
            const clipX = ox === 'hidden' || ox === 'clip';
            const clipY = oy === 'hidden' || oy === 'clip';
            // state-scrollable-region-keyboard: overflowing scrollable container with no keyboard stop.
            if (ox === 'auto' || ox === 'scroll' || oy === 'auto' || oy === 'scroll') {
                if (!matches(el, 'textarea,select,input')) {
                    const scrollsX = (ox === 'auto' || ox === 'scroll') && el.scrollWidth > el.clientWidth + 2;
                    const scrollsY = (oy === 'auto' || oy === 'scroll') && el.scrollHeight > el.clientHeight + 2;
                    if ((scrollsX || scrollsY) && !stops(el)) {
                        const hasStop = Array.from(el.querySelectorAll(controls)).some(c =>
                            visible(c) && stops(c) && !matches(c, ':disabled') && !closest(c, '[inert]'));
                        if (!hasStop) note('scrollable-region-focusable', el);
                    }
                }
            }
            // space-silent-truncation: ellipsis / line-clamp cutting off text with no title or expansion cue.
            const ellip = clipX && s.textOverflow === 'ellipsis';
            const clampLines = clipY ? parseInt(s.webkitLineClamp, 10) : 0;
            if ((ellip || clampLines > 0) && !matches(el, 'input,select,textarea') &&
                !el.getAttribute('title') && !closest(el, '[aria-expanded]')) {
                const r = boxOf(el);
                if (r.width > 1 && r.height > 1) {
                    const ellipClip = ellip && el.scrollWidth > el.clientWidth + 2;
                    const clampClip = clampLines > 0 && el.scrollHeight > el.clientHeight + 2;
                    if ((ellipClip || clampClip) && speaks(el)) note('silent-truncation', el);
                }
            }
            // space-reading-order: flex reversal or non-monotonic explicit CSS order across text-bearing siblings.
            if (/^(?:inline-)?(?:flex|grid)$/.test(s.display)) {
                const reversed = s.flexDirection === 'row-reverse' || s.flexDirection === 'column-reverse';
                const rawKids = childrenOf(el);
                if (rawKids.length >= 2) {
                    const hasNonZeroOrder = !reversed && Array.prototype.some.call(rawKids, c => (parseInt(getComputedStyle(c).order, 10) || 0) !== 0);
                    if (reversed || hasNonZeroOrder) {
                        const kids = Array.from(rawKids).filter(c => {
                            if (!met(c) || !speaks(c)) return false;
                            const kr = boxOf(c);
                            return kr.width > 1 && kr.height > 1;
                        });
                        if (kids.length >= 2) {
                            const orders = kids.map(c => parseInt(getComputedStyle(c).order, 10) || 0);
                            const reordered = orders.some(o => o !== 0) && orders.some((o, i) => i > 0 && o < orders[i - 1]);
                            if (reversed || reordered) note('reading-order-diverged', el);
                        }
                    }
                }
            }
            // type-box-height: clipped element setting line-height below its font-size.
            if (clipY) {
                const fs = parseFloat(s.fontSize), lh = parseFloat(s.lineHeight);
                if (fs > 0 && lh > 0 && lh < fs * 0.95) {
                    const r = boxOf(el);
                    if (r.width > 1 && r.height > 1 && speaks(el)) note('cramped-line-box', el);
                }
            }
            // time-pause: infinite CSS animation without pause control or reduced-motion fallback.
            if (!flaggedAnim && s.animationName !== 'none' && s.animationIterationCount === 'infinite' && parseFloat(s.animationDuration) > 0) {
                note('unpausable-motion', el);
                flaggedAnim = true;
            }
            // time-flashing: infinite CSS animation cycling faster than 3 Hz (<= 0.333 s).
            if (flashHits < 10 && s.animationName !== 'none' && s.animationIterationCount === 'infinite') {
                const dur = parseFloat(s.animationDuration);
                if (dur > 0 && dur <= 0.333) {
                    const r = boxOf(el);
                    if (r.width >= 16 && r.height >= 16) {
                        note('rapid-flashing', el);
                        flashHits++;
                    }
                }
            }
            // state-clipboard: user-select: none on copyable data, code, prose, or error text.
            if ((s.userSelect === 'none' || s.webkitUserSelect === 'none') &&
                matches(el, 'code,pre,kbd,samp,p,td,dd,[role=alert i],[role=status i]') &&
                !closest(el, 'button,a[href],nav,[role=button i],[role=tab i],[role=menuitem i]') &&
                speaks(el) && shownText(el).trim().length >= 4) {
                note('copy-blocked', el);
            }
            // type-error-wrap: error or alert text disabling wrapping and clipping horizontally.
            if (errorTargets.has(el) &&
                (s.whiteSpace === 'nowrap' || s.whiteSpace === 'pre') &&
                clipX && el.scrollWidth > el.clientWidth + 2 && speaks(el)) {
                note('error-text-clipped', el);
            }
            let directTxt = null;
            const getDirectText = () => {
                if (directTxt === null) {
                    directTxt = '';
                    for (const node of nodesOf(el)) {
                        if (node.nodeType === Node.TEXT_NODE) directTxt += node.nodeValue;
                    }
                }
                return directTxt;
            };
            // type-bidirectional: RTL text embedding unisolated Latin identifier, path, or URL.
            if (s.direction === 'rtl' && !matches(el, 'bdi,bdo,code,pre,script,style')) {
                const txt = getDirectText();
                if (rtlCharRe.test(txt) && ltrTokenRe.test(txt)) {
                    note('unisolated-bidi', el);
                }
            }
            // type-critical-amounts: leading decimal (.5), trailing .0 (5.0), or missing space before unit.
            if (matches(el, 'p,td,th,dd,li,span,strong,b,code,output,[role=status i],[role=alert i]') &&
                !matches(el, 'script,style,pre')) {
                const txt = getDirectText();
                if (txt && unsafeAmtRe.test(txt)) note('unsafe-amount-format', el);
            }
            // type-grapheme-integrity: U+FFFD, orphaned combining mark/ZWJ, or split regional-indicator flag.
            if (!matches(el, 'script,style')) {
                const txt = getDirectText();
                if (txt) {
                    let broken = txt.includes('\uFFFD') || orphanMarkRe.test(txt);
                    if (!broken) {
                        for (const m of txt.matchAll(regIndRe)) {
                            if ([...m[0]].length % 2 === 1) { broken = true; break; }
                        }
                    }
                    if (broken) note('broken-grapheme', el);
                }
            }
            // type-scripts: non-zero letter-spacing on cursive joining scripts (Arabic/Syriac/Indic).
            if (!matches(el, 'script,style')) {
                const ls = parseFloat(s.letterSpacing);
                if (!Number.isNaN(ls) && Math.abs(ls) > 0.2) {
                    const txt = getDirectText();
                    if (txt && cursiveScriptRe.test(txt)) note('cursive-letter-spacing', el);
                }
            }
            // state-semantic-structure: Unicode Mathematical Alphanumeric Symbols outside <math>.
            if (!closest(el, 'math') && !matches(el, 'script,style')) {
                const txt = getDirectText();
                if (txt && mathAlphaRe.test(txt)) note('fake-unicode-styling', el);
            }
            // color-forced-colors: background-clip: text with transparent fill and no forced-colors fallback.
            const bgClip = s.webkitBackgroundClip || s.backgroundClip || '';
            const fillCol = colour(s.webkitTextFillColor || s.color);
            if (bgClip.includes('text') && fillCol && fillCol[3] === 0 && speaks(el) && !hasForcedClipFallback) {
                note('forced-colors-text-clip', el);
            }
            // color-contrast: text-bearing element using mix-blend-mode: difference | exclusion.
            if ((s.mixBlendMode === 'difference' || s.mixBlendMode === 'exclusion') && speaks(el) && getDirectText().trim()) {
                note('blend-mode-contrast-risk', el);
            }
            // color-pattern-glare: large box (>=200x200) with repeating gradient period <=24px.
            if (s.backgroundImage && /repeating-(?:linear|conic)-gradient\(/i.test(s.backgroundImage)) {
                const r = boxOf(el);
                if (r.width >= 200 && r.height >= 200) {
                    const stops = [...s.backgroundImage.matchAll(/(-?\d+(?:\.\d+)?)px/g)].map(m => parseFloat(m[1])).filter(v => v >= 0);
                    const maxStop = stops.length ? Math.max(...stops) : 999;
                    if (maxStop > 0 && maxStop <= 24) {
                        const cols = [...s.backgroundImage.matchAll(/rgba?\([^)]+\)/g)].map(m => colour(m[0])).filter(Boolean);
                        let highContrast = false;
                        for (let i = 0; i < cols.length && !highContrast; i++) {
                            for (let j = i + 1; j < cols.length; j++) {
                                if (lumRatio(cols[i], cols[j]) >= 3) { highContrast = true; break; }
                            }
                        }
                        if (highContrast) note('pattern-glare-stripes', el);
                    }
                }
            }
            // color-gamut-fallback: inline style using color(display-p3 ...) without sRGB twin on same property.
            const inlineStyle = attribute(el, 'style') || '';
            if (/color\s*\(\s*display-p3/i.test(inlineStyle)) {
                const decls = inlineStyle.split(';').map(x => x.trim()).filter(Boolean);
                const p3Props = new Set(), srgbProps = new Set();
                for (const d of decls) {
                    const idx = d.indexOf(':');
                    if (idx <= 0) continue;
                    const prop = d.slice(0, idx).trim().toLowerCase(), val = d.slice(idx + 1).trim();
                    if (/color\s*\(\s*display-p3/i.test(val)) p3Props.add(prop);
                    else if (/(?:#[0-9a-f]{3,8}\b|rgba?\(|hsla?\()/i.test(val)) srgbProps.add(prop);
                }
                if ([...p3Props].some(p => !srgbProps.has(p))) note('wide-gamut-no-fallback', el);
            }
            // type-line-breaks: word-break: break-all on Latin prose/labels outside code/pre.
            if (s.wordBreak === 'break-all' && !closest(el, 'code,pre,kbd,samp')) {
                const txt = getDirectText().trim();
                if (txt.length >= 20 && /[A-Za-z]{4,}/.test(txt) && !cjkOrRtlRe.test(txt)) {
                    note('unsafe-word-break', el);
                }
            }
            // Track tallest top-pinned fixed/sticky bar for space-sticky-occlusion.
            if (s.position === 'fixed' || s.position === 'sticky') {
                const r = boxOf(el);
                if (r.top <= 4 && r.height >= 32 && r.width >= win.innerWidth * 0.5 && r.height > topStickyHeight) {
                    topStickyHeight = r.height;
                }
            }
            // state-scroll-fidelity: mandatory scroll-snap with oversized direct child exceeding scrollport.
            if (s.scrollSnapType && /\bmandatory\b/i.test(s.scrollSnapType)) {
                const snapY = /\b(?:y|block|both)\b/i.test(s.scrollSnapType);
                const snapX = /\b(?:x|inline|both)\b/i.test(s.scrollSnapType);
                for (const kid of childrenOf(el)) {
                    if (!met(kid)) continue;
                    const kr = boxOf(kid);
                    if ((snapY && el.clientHeight > 60 && kr.height > el.clientHeight + 8) ||
                        (snapX && el.clientWidth > 60 && kr.width > el.clientWidth + 8)) {
                        note('mandatory-snap-oversized', el);
                        break;
                    }
                }
            }
            // state-live-region-pacing: oversized assertive/atomic live region.
            const liveAttr = (attribute(el, 'aria-live') || '').toLowerCase();
            const roleAttr = (attribute(el, 'role') || '').toLowerCase();
            const isAtomic = (attribute(el, 'aria-atomic') || '').toLowerCase() === 'true';
            if (isAtomic) {
                const kidsCount = childrenOf(el).length;
                const txtLen = (el.textContent || '').trim().length;
                if (((liveAttr === 'assertive' || roleAttr === 'alert') && (txtLen >= 160 || kidsCount >= 3)) ||
                    (liveAttr === 'polite' && kidsCount >= 3)) {
                    note('assertive-or-atomic-live-region', el);
                }
            }
        }
        // type-flush-left: justified long Latin prose without hyphens: auto.
        for (const el of all('p')) {
            if (!met(el) || !speaks(el)) continue;
            const s = getComputedStyle(el);
            if (s.textAlign !== 'justify' || s.direction === 'rtl' || s.hyphens === 'auto') continue;
            const txt = shownText(el).trim();
            if (txt.length < 180 || cjkOrRtlRe.test(txt)) continue;
            const fs = parseFloat(s.fontSize), r = boxOf(el);
            if (fs > 0 && r.height >= fs * 2) note('justified-prose-rivers', el);
        }
        // color-gamut-fallback: stylesheet rules using color(display-p3 ...) without sRGB fallback.
        for (const sel of p3Rules) {
            try {
                for (const el of all(sel)) {
                    if (met(el)) { note('wide-gamut-no-fallback', el); break; }
                }
            } catch { /* ignore non-standard selector */ }
        }
        // space-sticky-occlusion: fixed/sticky top bar paired with #anchor targets lacking scroll-margin/padding-top.
        if (topStickyHeight >= 32) {
            const htmlScrollPad = parseFloat(getComputedStyle(root).scrollPaddingTop) || 0;
            if (htmlScrollPad < topStickyHeight - 2) {
                const seenTargetIds = new Set();
                for (const a of all('a[href*="#"]')) {
                    const m = (attribute(a, 'href') || '').match(/^(?:about:srcdoc)?#(.+)$/);
                    const id = m ? m[1] : '';
                    if (!id || seenTargetIds.has(id)) continue;
                    seenTargetIds.add(id);
                    const tgt = elementById(id);
                    if (!tgt || !met(tgt) || tgt === body || tgt === root) continue;
                    const smt = parseFloat(getComputedStyle(tgt).scrollMarginTop) || 0;
                    if (smt < topStickyHeight - 2) {
                        note('sticky-without-scroll-margin', tgt);
                        break;
                    }
                }
            }
        }
        // space-safe-area: viewport-fit=cover without any safe-area-inset-* CSS rule.
        if (Array.from(all('meta[name=viewport i]')).some(m => /viewport-fit\s*=\s*cover/i.test(attribute(m, 'content') || '')) && !hasSafeAreaInset) {
            note('viewport-cover-no-safe-area', root);
        }
        // space-hit-box-congruence: transparent borderless control whose single painted child differs by >12px.
        for (const el of all('button,[role=button],a[href]')) {
            if (!met(el) || matches(el, ':disabled') || closest(el, '[inert]')) continue;
            const s = getComputedStyle(el);
            if (s.display === 'inline') continue;
            const hasBorder = sides.some(side => edge(s, side) > 0);
            if (!clear(s.backgroundColor) || hasBorder || s.boxShadow !== 'none') continue;
            const kids = Array.from(childrenOf(el)).filter(met);
            if (kids.length !== 1) continue;
            const kid = kids[0];
            if (tagOf(kid) === 'svg' && !kid.children.length && !attribute(kid, 'width') && !attribute(kid, 'height')) continue;
            if ((getComputedStyle(kid).backgroundColor && clear(getComputedStyle(kid).backgroundColor)) && tagOf(kid) !== 'svg' && tagOf(kid) !== 'img') continue;
            const er = boxOf(el), kr = boxOf(kid);
            if (kr.width >= 8 && kr.height >= 8 && (Math.abs(er.width - kr.width) > 12 || Math.abs(er.height - kr.height) > 12)) {
                note('hit-box-incongruent', el);
            }
        }
        // type-math-notation: flattened sup/sub or raw caret inside MathML.
        for (const el of all('sup,sub')) {
            if (!met(el) || !speaks(el)) continue;
            const s = getComputedStyle(el), p = parentOf(el);
            if (!p) continue;
            const ps = getComputedStyle(p);
            if (s.verticalAlign === 'baseline' && parseFloat(s.fontSize) >= parseFloat(ps.fontSize) * 0.95) {
                note('ambiguous-math-markup', el);
            }
        }
        for (const el of all('math mi,math mn,math mtext')) {
            if (met(el) && /\^/.test(el.textContent || '')) note('ambiguous-math-markup', el);
        }
        // state-disabled-reason: disabled button using title tooltip without aria-describedby.
        for (const el of all('button:disabled,[role=button i][aria-disabled=true i]')) {
            if (!met(el)) continue;
            const ttl = (attribute(el, 'title') || '').trim();
            if (ttl && !(attribute(el, 'aria-describedby') || '').trim()) note('disabled-without-reason', el);
        }
        // type-line-height: cramped leading on multi-line prose.
        for (const el of all('p,li,blockquote')) {
            if (!met(el) || !speaks(el)) continue;
            const s = getComputedStyle(el), fs = parseFloat(s.fontSize), lh = parseFloat(s.lineHeight), r = boxOf(el);
            if (fs > 0 && lh > 0 && r.height >= fs * 2 && shownText(el).trim().length >= 100 && lh / fs < 1.25)
                note('tight-line-height', el);
        }
        // type-measure: overly wide multi-line paragraphs (> ~95 characters).
        for (const el of all('p')) {
            if (!met(el) || !speaks(el)) continue;
            const s = getComputedStyle(el), fs = parseFloat(s.fontSize), r = boxOf(el);
            if (fs > 0 && r.height >= fs * 2 && shownText(el).trim().length >= 200 && r.width / (fs * 0.52) > 95)
                note('wide-prose-measure', el);
        }
        // type-tabular-numerals: numeric table columns without tabular-nums or monospace digits.
        const numRe = /^[\s$€£¥+-]*\d[\d,.\s%]*$/;
        for (const tbl of all('table')) {
            if (!met(tbl)) continue;
            const rows = Array.from(tbl.querySelectorAll('tbody tr')).filter(met);
            if (rows.length < 3) continue;
            const cols = new Map();
            for (const row of rows) {
                Array.from(row.children).forEach((cell, idx) => {
                    if (!met(cell)) return;
                    if (!cols.has(idx)) cols.set(idx, []);
                    cols.get(idx).push(cell);
                });
            }
            let flagged = false;
            for (const cells of cols.values()) {
                const nums = cells.filter(c => numRe.test((c.textContent || '').trim()));
                if (nums.length < 3) continue;
                const aligned = nums.some(c => {
                    const cs = getComputedStyle(c);
                    return (cs.fontVariantNumeric || '').includes('tabular-nums') || /mono/i.test(cs.fontFamily || '');
                });
                if (!aligned) { flagged = true; break; }
            }
            if (flagged) note('non-tabular-table-numbers', tbl);
        }
        // state-scroll-containment: scrollable modal dialog leaving overscroll-behavior at auto.
        for (const el of all('dialog[open],[role=dialog i][aria-modal=true i]')) {
            if (!met(el)) continue;
            if (el.scrollHeight > el.clientHeight + 2 && getComputedStyle(el).overscrollBehaviorY === 'auto')
                note('missing-overscroll-containment', el);
        }
        // space-device-orientation: stylesheet hides body or main in an orientation media query.
        if (orientationHideSelectors.length) {
            for (const sel of orientationHideSelectors) {
                try {
                    if (matches(body, sel) || Array.from(all('main')).some(m => matches(m, sel))) {
                        note('orientation-lock', root);
                        break;
                    }
                } catch {
                    // Ignore non-standard selector.
                }
            }
        }
        // state-hover-content: hover popup/descendant disabling pointer events.
        if (hoverNoPointerSelectors.length) {
            for (const sel of hoverNoPointerSelectors) {
                try {
                    const clean = sel.trim();
                    if (!clean) continue;
                    for (const el of all(clean)) {
                        if (met(el)) {
                            note('hover-only-content', el);
                            break;
                        }
                    }
                } catch {
                    // Ignore non-standard selector.
                }
            }
        }
        // time-pause: marquee/blink and un-controlled looping autoplay video / autoplay audio (even when muted).
        for (const el of all('marquee,blink')) {
            if (met(el)) note('unpausable-motion', el);
        }
        for (const el of all('video[autoplay][loop]')) {
            if (met(el) && attribute(el, 'controls') === null) note('unpausable-motion', el);
        }
        for (const el of all('audio[autoplay]')) {
            // Note: Chromium UA CSS gives <audio> without controls display: none, so check only author hiding.
            if (attribute(el, 'controls') === null && !closest(el, '[hidden],[inert]') && el.style.display !== 'none') {
                note('unpausable-motion', el);
            }
        }
        // depth-figure-ground: borderless, shadowless opaque surface panel with barely separable tint vs opaque parent.
        for (const el of all('dialog[open],[role=dialog i],[role=menu i],[role=listbox i],[role=tooltip i],aside,article')) {
            if (!met(el)) continue;
            const s = getComputedStyle(el);
            const hasBorder = sides.some(side => edge(s, side) > 0);
            const hasOutline = s.outlineStyle !== 'none' && parseFloat(s.outlineWidth) > 0;
            if (hasBorder || hasOutline || s.boxShadow !== 'none') continue;
            const bg = colour(s.backgroundColor);
            if (!bg || bg[3] < 1) continue;
            let parentBg = null;
            for (let up = parentOf(el); up; up = parentOf(up)) {
                const pBg = colour(getComputedStyle(up).backgroundColor);
                if (pBg && pBg[3] === 1) { parentBg = pBg; break; }
            }
            if (!parentBg) continue;
            const ratio = lumRatio(bg, parentBg);
            if (ratio > 1.001 && ratio < 1.12) note('weak-figure-ground', el);
        }
        // space-anchored-overlay: open non-modal popover/menu/listbox/tooltip clipped by overflow ancestor or off-viewport.
        const overlaySet = new Set(all('[popover]:popover-open,[role=tooltip i],[role=menu i],[role=listbox i]'));
        for (const ctrl of all('[aria-expanded=true i][aria-controls]')) {
            if (!met(ctrl)) continue;
            for (const tid of tokens(ctrl, 'aria-controls')) {
                const tgt = elementById(tid);
                if (tgt && tagOf(tgt) !== 'dialog') overlaySet.add(tgt);
            }
        }
        for (const el of overlaySet) {
            if (tagOf(el) === 'dialog' || !met(el) || !speaks(el)) continue;
            const s = getComputedStyle(el);
            const rAttr = (attribute(el, 'role') || '').toLowerCase();
            let isPopOpen = false;
            try { isPopOpen = matches(el, ':popover-open'); } catch { isPopOpen = false; }
            const floating = isPopOpen || s.position === 'absolute' || s.position === 'fixed';
            if ((rAttr === 'menu' || rAttr === 'listbox') && !floating) continue;
            if (!isPopOpen && rAttr !== 'tooltip' && s.position !== 'absolute' && s.position !== 'fixed') continue;
            const r = boxOf(el);
            if (r.width < 10 || r.height < 10) continue;
            let clippedOverlay = (r.right > win.innerWidth + 2 || r.left < -2 || r.bottom > win.innerHeight + 2 || r.top < -2);
            if (!clippedOverlay && !isPopOpen) {
                for (let up = holder(el); up && up !== root && up !== body; up = holder(up)) {
                    const us = getComputedStyle(up);
                    const cx = us.overflowX === 'hidden' || us.overflowX === 'clip';
                    const cy = us.overflowY === 'hidden' || us.overflowY === 'clip';
                    if (!cx && !cy) continue;
                    const ur = boxOf(up);
                    if ((cx && (r.right > ur.right + 2 || r.left < ur.left - 2)) ||
                        (cy && (r.bottom > ur.bottom + 2 || r.top < ur.top - 2))) {
                        clippedOverlay = true;
                        break;
                    }
                }
            }
            if (clippedOverlay) note('clipped-anchored-overlay', el);
        }
        // color-simultaneous-contrast: unbordered adjacent >=9-cell colour-encoded heatmap with >=3 fills and no readouts.
        for (const container of all('table,*')) {
            if (!met(container) || matches(container, 'html,body,svg,svg *,math,math *')) continue;
            const cs = getComputedStyle(container);
            const isTable = tagOf(container) === 'table';
            const isGrid = !isTable && (cs.display === 'grid' || cs.display === 'inline-grid');
            if (!isTable && !isGrid) continue;
            let noGutter = false;
            if (isGrid) {
                noGutter = (parseFloat(cs.columnGap) || 0) < 1 && (parseFloat(cs.rowGap) || 0) < 1;
            } else if (cs.borderCollapse === 'collapse') {
                noGutter = true;
            } else {
                const sp = (cs.borderSpacing || '0').split(/\s+/).map(v => parseFloat(v) || 0);
                noGutter = (sp[0] || 0) < 1 && (sp[1] ?? sp[0] ?? 0) < 1;
            }
            if (!noGutter) continue;
            const rawCells = isTable ? Array.from(container.querySelectorAll('td')) : Array.from(childrenOf(container));
            const cells = rawCells.filter(c => {
                if (!met(c)) return false;
                const cr = boxOf(c);
                return cr.width >= 8 && cr.height >= 8;
            });
            if (cells.length < 9) continue;
            let borderless = 0, noReadout = 0;
            const fills = new Set();
            for (const c of cells) {
                const s = getComputedStyle(c);
                if (sides.every(side => edge(s, side) < 0.5)) borderless++;
                const bg = colour(s.backgroundColor);
                if (bg && bg[3] === 1) fills.add(`${bg[0]},${bg[1]},${bg[2]}`);
                const lbl = `${attribute(c, 'title') || ''} ${attribute(c, 'aria-label') || ''}`;
                if (!/\d/.test(shownText(c)) && !/\d/.test(lbl)) noReadout++;
            }
            if (borderless >= cells.length * 0.75 && fills.size >= 3 && noReadout >= cells.length * 0.75) {
                note('unbordered-heatmap-contrast', container);
            }
        }
        // state-announcements: visible error/status/toast messages without live-region semantics.
        const hasLiveRegion = el => {
            for (let up = el; up && up !== root; up = parentOf(up)) {
                if (tagOf(up) === 'output') return true;
                const r = (attribute(up, 'role') || '').toLowerCase();
                if (r === 'alert' || r === 'status' || r === 'log') return true;
                const lv = (attribute(up, 'aria-live') || '').toLowerCase();
                if (lv === 'polite' || lv === 'assertive') return true;
            }
            return false;
        };
        const seenUnannounced = new Set();
        const checkUnannounced = el => {
            if (!el || seenUnannounced.has(el) || !met(el) || !speaks(el)) return;
            if (shownText(el).trim().length < 3 || hasLiveRegion(el)) return;
            seenUnannounced.add(el);
            note('unannounced-status-message', el);
        };
        for (const el of all('[aria-invalid=true i][aria-errormessage]')) {
            for (const tid of tokens(el, 'aria-errormessage')) checkUnannounced(elementById(tid));
        }
        for (const el of all('.field-error,.form-error,.error-message,.toast,.snackbar')) {
            checkUnannounced(el);
        }
        for (const el of all('.error')) {
            if (closest(el, 'form') || parentOf(el)?.querySelector('input,select,textarea')) checkUnannounced(el);
        }
        // state-pointer-cancellation: inline down-event handler without up/click handler.
        const downTrivialRe = /^(?:return\s+false|(?:event|e)\.(?:preventDefault|stopPropagation)\(\))*$/;
        for (const el of all('button,a[href],input[type=button i],input[type=submit i],input[type=reset i],[role=button i],[role=link i],[role=menuitem i],[role=tab i]')) {
            if (!met(el) || matches(el, ':disabled,[draggable=true i],canvas,[role=slider i],[role=scrollbar i],[role=separator i]') || closest(el, '[inert]')) continue;
            if (['onmouseup', 'dv-onmouseup', 'onpointerup', 'dv-onpointerup', 'ontouchend', 'dv-ontouchend', 'onclick', 'dv-onclick'].some(a => attribute(el, a) !== null)) continue;
            const down = attribute(el, 'onmousedown') ?? attribute(el, 'dv-onmousedown') ??
                attribute(el, 'onpointerdown') ?? attribute(el, 'dv-onpointerdown') ??
                attribute(el, 'ontouchstart') ?? attribute(el, 'dv-ontouchstart');
            if (down === null || blank(down)) continue;
            const compact = down.replace(/\/\*[\s\S]*?\*\/|\/\/.*$/gm, '').replace(/[\s;]+/g, '');
            if (compact && !downTrivialRe.test(compact)) note('down-event-activation', el);
        }
        // state-drag-alternative: draggable item with no single-pointer alternative control in its row or list.
        const altControlSel = 'button,select,input:not([type=hidden i]),[role=button i],[role=menuitem i],[role=combobox i]';
        for (const el of all('[draggable=true i]')) {
            if (!met(el) || matches(el, ':disabled') || closest(el, '[inert]')) continue;
            if (matches(el, 'a,img') && attribute(el, 'ondragstart') === null && attribute(el, 'dv-ondragstart') === null && attribute(el, 'aria-grabbed') === null) continue;
            const row = closest(el, 'li,tr,article,[role=listitem i],[role=option i],[role=row i]');
            const group = closest(el, 'ul,ol,tbody,[role=list i],[role=listbox i],[role=grid i]');
            const scopeEl = (row && row !== body && row !== root) ? row : (group && group !== body && group !== root ? group : null);
            const fallbackParent = parentOf(el);
            const containers = [];
            if (scopeEl) containers.push(scopeEl);
            if (group && group !== body && group !== root && group !== scopeEl) containers.push(group);
            if (!containers.length && fallbackParent && fallbackParent !== body && fallbackParent !== root) containers.push(fallbackParent);
            const hasAlt = containers.some(box => Array.from(box.querySelectorAll(altControlSel)).some(ctrl =>
                ctrl !== el && met(ctrl) && !matches(ctrl, ':disabled') && !closest(ctrl, '[inert]')));
            if (!hasAlt) note('drag-without-alternative', el);
        }
        // time-caption-fidelity: translucent ::cue style or caption overlay failing #000/#FFF contrast or overlapping controls.
        const videos = Array.from(all('video')).filter(met);
        if (cueBadBg) {
            for (const v of videos) {
                if (v.querySelector('track[kind=captions i],track[kind=subtitles i]')) {
                    note('unreadable-caption-overlay', v);
                }
            }
        }
        const compositeOver = (bg, frame) => {
            if (!bg) return frame;
            const a = bg[3];
            return [
                bg[0] * a + frame[0] * (1 - a),
                bg[1] * a + frame[1] * (1 - a),
                bg[2] * a + frame[2] * (1 - a),
                1,
            ];
        };
        for (const cap of all('[role=caption i],[data-captions],[data-subtitles],.captions,.subtitles,.caption-overlay,.subtitle-overlay')) {
            if (!met(cap) || !speaks(cap)) continue;
            const cr = boxOf(cap);
            if (cr.width < 8 || cr.height < 8) continue;
            const capWrap = parentOf(cap);
            const hostVideo = videos.find(v => {
                const vr = boxOf(v);
                const overlaps = Math.min(cr.right, vr.right) - Math.max(cr.left, vr.left) >= 2 &&
                    Math.min(cr.bottom, vr.bottom) - Math.max(cr.top, vr.top) >= 2;
                return overlaps || (capWrap && capWrap !== body && capWrap !== root && contains(capWrap, v));
            });
            if (!hostVideo) continue;
            const cs = getComputedStyle(cap);
            const fg = colour(cs.color);
            const bg = colour(cs.backgroundColor);
            let badCap = false;
            if (fg) {
                const crBlack = lumRatio(fg, compositeOver(bg, [0, 0, 0, 1]));
                const crWhite = lumRatio(fg, compositeOver(bg, [255, 255, 255, 1]));
                if (Math.min(crBlack, crWhite) < 4.5) badCap = true;
            }
            if (!badCap && capWrap && capWrap !== body && capWrap !== root) {
                for (const ctrl of capWrap.querySelectorAll('button,[role=toolbar i],.controls,.player-controls,.video-controls')) {
                    if (ctrl === cap || contains(cap, ctrl) || contains(ctrl, cap) || !met(ctrl)) continue;
                    const tr = boxOf(ctrl);
                    if (Math.min(cr.right, tr.right) - Math.max(cr.left, tr.left) >= 2 &&
                        Math.min(cr.bottom, tr.bottom) - Math.max(cr.top, tr.top) >= 2) {
                        badCap = true;
                        break;
                    }
                }
            }
            if (badCap) note('unreadable-caption-overlay', cap);
        }
        // state-redundant-entry: duplicate non-secret confirm/repeat fields or identical non-sectioned autocomplete tokens.
        const secretFieldRe = /pass(?:word|code|phrase)|secret|\bpin\b|\botp\b|token|cvv|cvc|security/i;
        const confirmFieldRe = /\b(?:confirm|re-?enter|re-?type|repeat|verify)\b/i;
        const reuseControlRe = /\b(?:same\s+as|copy\s+from|use\s+existing|use\s+same)\b/i;
        const datumPatterns = [
            ['email', /\be-?mail\b/i],
            ['phone', /\b(?:phone|telephone|mobile|tel)\b/i],
            ['address', /\baddress\b/i],
            ['account', /\baccount(?:\s+(?:number|no|num|id))?\b/i],
            ['iban', /\biban\b/i],
            ['routing', /\brouting\b/i],
        ];
        const dupAutoTokens = new Set(['email', 'tel', 'username', 'street-address', 'postal-code']);
        const fieldDesc = el => {
            const parts = [];
            for (const lbl of (el.labels || [])) parts.push(textOf(lbl) || '');
            for (const attr of ['aria-label', 'placeholder', 'name', 'id']) {
                const v = attribute(el, attr);
                if (v) parts.push(v);
            }
            return parts.join(' ').replace(/[_-]+/g, ' ');
        };
        for (const form of all('form')) {
            if (!met(form)) continue;
            const formText = textOf(form) || '';
            const hasReuse = reuseControlRe.test(formText);
            const inputs = Array.from(form.querySelectorAll('input,textarea')).filter(el => {
                if (!met(el) || matches(el, ':disabled,[readonly]') || closest(el, '[inert]')) return false;
                if (tagOf(el) === 'input') {
                    const tp = (attribute(el, 'type') || 'text').toLowerCase();
                    if (!['text', 'email', 'tel', ''].includes(tp)) return false;
                }
                return true;
            });
            const seenDatums = new Set();
            const seenAuto = new Map();
            for (const el of inputs) {
                const desc = fieldDesc(el);
                if (secretFieldRe.test(desc)) continue;
                const val = (el.value || '').trim();
                const isConfirm = confirmFieldRe.test(desc);
                const matchedDatums = datumPatterns.filter(([, re]) => re.test(desc)).map(([k]) => k);
                if (isConfirm && !val && matchedDatums.some(k => seenDatums.has(k))) {
                    note('redundant-form-entry', el);
                } else if (!isConfirm) {
                    for (const k of matchedDatums) seenDatums.add(k);
                }
                const ac = (attribute(el, 'autocomplete') || '').trim().toLowerCase();
                if (!hasReuse && dupAutoTokens.has(ac)) {
                    if (seenAuto.has(ac)) note('redundant-form-entry', el);
                    else seenAuto.set(ac, el);
                }
            }
        }
        // --- AI-slop / LLM-generated UI high-precision markup detectors ---
        const isHiddenSubtree = el => !el || !!closest(el, '[hidden]');
        // A hidden target still counts. getElementById alone cannot distinguish one match from many.
        const used = idCounts || samplePage.countIds(all('[id]'));
        const idRefs = ['aria-labelledby', 'aria-describedby', 'aria-errormessage', 'aria-controls', 'aria-owns', 'aria-activedescendant'];
        for (const el of all('label[for],' + idRefs.map(name => `[${name}]`).join(','))) {
            if (isHiddenSubtree(el) || !met(el)) continue;
            // Unlike an ARIA token list, label[for] is one exact ID.
            const labelId = tagOf(el) === 'label' && attribute(el, 'for');
            let dangling = labelId && !used.has(labelId), ambiguous = labelId && used.get(labelId) > 1, unmounted = false;
            for (const name of idRefs) {
                if (!attribute(el, name)) continue;
                for (const id of tokens(el, name)) {
                    const count = used.get(id);
                    if (count > 1) ambiguous = true;
                    else if (!count) {
                        if (name === 'aria-controls' && matches(el, '[aria-expanded=false i]')) unmounted = true;
                        else dangling = true;
                    }
                }
            }
            if (ambiguous) note('ambiguous-aria-ref', el);
            if (dangling) note('dangling-aria-ref', el);
            if (unmounted) note('unmounted-aria-panel', el);
        }
        // A script may fill template tokens. A separate hard-coded stub in the same element still counts.
        const templateRe = /\{\{\s*[a-zA-Z_][\w.-]*\s*\}\}/;
        const stubRe = /\blorem\s+ipsum\s+dolor\b|\[(?:insert|your\s+(?:company|product|name|text|title|metric)|placeholder|todo|tbd)\b[^\]]*\]|\[object\s+Object\]|\b(?:TODO|FIXME)\s*:/i;
        const leakLeafRe = /^(?:undefined|NaN|null|\$NaN|NaN%|NaN\s*(?:ms|s|px|%))$/;
        const stubs = new Map();
        const stubWalk = treeWalker(body || root, NodeFilter.SHOW_TEXT);
        for (let tnode = stubWalk.nextNode(); tnode; tnode = stubWalk.nextNode()) {
            const val = tnode.nodeValue;
            if (!val) continue;
            const el = parentOf(tnode);
            if (!el || stubs.get(el) === false || isHiddenSubtree(el) || closest(el, 'html > head,script,style,template,code,pre,kbd,samp,input,textarea,svg,math,.sample')) continue;
            const explicit = stubRe.test(val) || (childrenOf(el).length === 0 && leakLeafRe.test(val.trim()) && leakLeafRe.test(textOf(el).trim()));
            if ((!explicit && !templateRe.test(val)) || !met(el)) continue;
            range.selectNodeContents(tnode);
            const rect = range.getBoundingClientRect();
            if (rect.width && rect.height && !hidden(el, rect)) stubs.set(el, !explicit);
        }
        for (const [el, templateOnly] of stubs) note('placeholder-stub-text', el, templateOnly ? {templateOnly} : undefined);
        // 2b. state-placeholder-content: dummy placeholder image/link hosts.
        const placeholderHostRe = /^https?:\/\/(?:via\.placeholder\.com|placehold\.co|placehold\.it|dummyimage\.com|(?:www\.)?placeholder\.com|loremflickr\.com|picsum\.photos)\b/i;
        for (const el of all('img,a[href]')) {
            if (isHiddenSubtree(el) || !met(el) || closest(el, 'code,pre,.sample')) continue;
            const urlVal = (attribute(el, tagOf(el) === 'img' ? 'src' : 'href') || '').trim();
            if (attribute(el, 'dv-placeholder-url') === '1' || placeholderHostRe.test(urlVal)) {
                note('placeholder-asset-url', el);
            }
        }
        // 3. shape-false-affordance: pulsing decorative dots or passive pills styled like active buttons.
        const buttonLookSet = new Set();
        for (const btn of all('button,[role=button i],input[type=submit i],input[type=button i]')) {
            if (isHiddenSubtree(btn) || !met(btn)) continue;
            const bs = getComputedStyle(btn), br = colour(bs.backgroundColor);
            if (!br || br[3] < 0.85) continue;
            const rad = parseFloat(bs.borderTopLeftRadius) || 0;
            buttonLookSet.add(`${hex(bs.backgroundColor)}|${Math.round(rad)}`);
        }
        const hoverPillSet = new Set();
        for (const sel of new Set(hoverInteractiveSelectors)) {
            if (!sel || /^a\b|^button\b|\[role=|\*/i.test(sel)) continue;
            try {
                for (const el of all(sel)) hoverPillSet.add(el);
            } catch { /* ignore unsupported selector */ }
        }
        const pruneSel = `script,style,template,code,pre,kbd,samp,.sample,svg,math,[hidden],[aria-hidden=true i],[inert],noscript,${controls}`;
        const pillTagRe = /^(?:span|div|small|em|strong|i|b)$/;
        const walkAffordance = el => {
            if (!el || el.nodeType !== Node.ELEMENT_NODE) return;
            if (el.hidden || matches(el, pruneSel) || role(el) || stops(el)) return;
            const kids = childrenOf(el);
            if (kids.length <= 2 && pillTagRe.test(tagOf(el)) && met(el)) {
                const s = getComputedStyle(el);
                // (a) Continuous infinite pulse/ping/blink animation on a tiny non-live decorative dot.
                if (s.animationName !== 'none' && s.animationIterationCount === 'infinite' &&
                    !closest(el, '[role=status i],[role=alert i],[aria-live],progress,meter')) {
                    const r = boxOf(el);
                    if (r.width > 0 && r.height > 0 && r.width <= 18 && r.height <= 18 && Math.abs(r.width - r.height) <= 4) {
                        note('decorative-control-mimic', el);
                        return;
                    }
                }
                // (b) Passive pill/badge mimicking a button fill+radius or hover-interactive styling.
                const rad = parseFloat(s.borderTopLeftRadius) || 0;
                const pad = (parseFloat(s.paddingLeft) || 0) + (parseFloat(s.paddingRight) || 0);
                if (rad >= 8 && pad >= 12 && !clear(s.backgroundColor)) {
                    const bg = colour(s.backgroundColor);
                    if (bg && bg[3] >= 0.85) {
                        const r = boxOf(el);
                        if (r.height >= 20 && r.height <= 48 && r.width > 0 && r.width <= 260 && speaks(el)) {
                            const parentBg = opaqueBg(el);
                            const diffFromParent = hex(s.backgroundColor) !== hex(`rgb(${parentBg[0]},${parentBg[1]},${parentBg[2]})`);
                            const matchesBtn = buttonLookSet.has(`${hex(s.backgroundColor)}|${Math.round(rad)}`);
                            if (diffFromParent && (matchesBtn || hoverPillSet.has(el))) {
                                note('decorative-control-mimic', el);
                            }
                        }
                    }
                }
            }
            for (const kid of kids) walkAffordance(kid);
        };
        if (body) walkAffordance(body);
        // 4. shape-text-alternatives: tautological alt/aria-label or raw filename on visible images.
        const tautAltRe = /^(?:image|img|photo|picture|icon|graphic|logo|banner|placeholder|thumbnail|avatar|untitled|hero\s+image)$|\.(?:png|jpe?g|gif|svg|webp|avif)$/i;
        for (const el of all('img,[role=img i]')) {
            if (isHiddenSubtree(el) || !met(el) || plainly(el)) continue;
            const raw = (tagOf(el) === 'img' ? attribute(el, 'alt') : attribute(el, 'aria-label')) || '';
            const trimmed = raw.trim().toLowerCase();
            if (trimmed && tautAltRe.test(trimmed)) note('tautological-alt', el);
        }
        // 5. state-accessible-names: purely generic aria-label on visible interactive controls.
        const genericAriaRe = /^(?:button|link|icon|click|click\s+here|clickable|tab|menu\s+item|input|action)$/;
        for (const el of all('a[href],button,[role=button i],[role=link i],[role=tab i],[role=menuitem i]')) {
            if (isHiddenSubtree(el) || !met(el)) continue;
            const lbl = (attribute(el, 'aria-label') || '').trim().toLowerCase();
            if (lbl && genericAriaRe.test(lbl)) note('generic-aria-label', el);
        }
        // 6. state-dead-controls: the inert preview keeps only the effect class of a JavaScript URL.
        const clickHandler = el => attribute(el, idCounts ? 'dv-onclick' : 'onclick');
        function scriptHref(el) {
            if (idCounts) {
                const code = attribute(el, 'dv-dead-href');
                return code === 'javascript-action' ? 'unknown' : code === 'javascript' ? 'inert' : null;
            }
            const href = attribute(el, 'href').trim();
            return /^javascript\s*:/i.test(href) ? samplePage.scriptEffect(href) : null;
        }
        for (const el of all('a[href]')) {
            if (isHiddenSubtree(el) || !met(el) || matches(el, ':disabled') || closest(el, '[inert]') || (role(el) && role(el) !== 'link')) continue;
            const script = scriptHref(el), handler = clickHandler(el);
            if (script) {
                const click = handler === null ? null : samplePage.scriptEffect(handler);
                // Known stubs with no remaining action are reported by the click check below.
                if (click === 'cancelled' || click === 'inert' && script !== 'unknown') continue;
                const unsure = script === 'unknown' || click === 'unknown';
                note('dead-control', el, unsure && {unsure});
            } else if (handler === null && (attribute(el, 'dv-dead-href') === 'hash' || attribute(el, 'href').trim() === '#')) {
                note('empty-hash-control', el);
            }
        }
        // 7. state-keyboard: standalone ARIA interactive roles lacking keyboard focus (tabindex >= 0).
        for (const el of all('[role=button i],[role=link i],[role=checkbox i],[role=switch i],[role=slider i],[role=spinbutton i]')) {
            if (isHiddenSubtree(el) || !met(el) || matches(el, 'a[href],button,input,select,textarea,summary') ||
                matches(el, ':disabled') || (attribute(el, 'aria-disabled') || '').toLowerCase() === 'true' ||
                closest(el, '[inert],[aria-activedescendant]')) continue;
            if (!stops(el)) note('unfocusable-aria-control', el);
        }
        // 8. state-semantic-structure: interactive controls nested inside other interactive controls.
        const nestedChildSel = 'a[href],button,input:not([type=hidden i]),select,textarea,[role=button i],[role=link i],[role=checkbox i],[role=switch i]';
        const nestedHostSel = 'a[href],button,[role=button i],[role=link i]';
        for (const el of all(nestedChildSel)) {
            if (isHiddenSubtree(el) || !met(el) || closest(el, '[inert],.sample')) continue;
            const anc = parentOf(el) && closest(parentOf(el), nestedHostSel);
            if (anc && !isHiddenSubtree(anc) && met(anc)) note('nested-interactive', el);
        }
        // 9. state-aria-reference-integrity: ARIA expanded/error state contradicting controlled DOM visibility.
        const uniqueTarget = id => used.get(id) === 1 ? elementById(id) : null;
        for (const el of all('[aria-expanded][aria-controls]')) {
            if (isHiddenSubtree(el) || !met(el) || closest(el, '.sample')) continue;
            const exp = (attribute(el, 'aria-expanded') || '').trim().toLowerCase();
            if (exp !== 'true' && exp !== 'false') continue;
            const panels = tokens(el, 'aria-controls').map(uniqueTarget);
            if (!panels.length || panels.includes(null)) continue;
            if (exp === 'false' && panels.some(p => !isHiddenSubtree(p) && met(p))) note('aria-state-mismatch', el);
            else if (exp === 'true' && panels.every(p => isHiddenSubtree(p) || !met(p))) note('aria-state-mismatch', el);
        }
        for (const el of all('[aria-invalid=true i][aria-errormessage]')) {
            if (isHiddenSubtree(el) || !met(el) || closest(el, '.sample')) continue;
            const errs = tokens(el, 'aria-errormessage').map(uniqueTarget);
            if (errs.length && !errs.includes(null) && errs.every(p => isHiddenSubtree(p) || !met(p) ||
                blank(p instanceof HTMLElement ? shownText(p) : textOf(p)))) note('aria-state-mismatch', el);
        }
        // An inline logger does not cancel navigation, submission or a declarative action.
        function nativeAction(el) {
            if (matches(el, 'a[href]')) {
                const script = scriptHref(el);
                return script ? script === 'unknown' : attribute(el, 'dv-dead-href') !== 'hash' && attribute(el, 'href').trim() !== '#';
            }
            if (!matches(el, 'button,input')) return matches(el, 'summary,label,select,textarea');
            const type = attribute(el, 'dv-button-type') || el.type;
            if (el.form && /^(?:submit|reset|image)$/.test(type)) return true;
            if (tagOf(el) === 'input' && !/^(?:button|submit|reset|image)$/.test(type)) return true;
            const popover = attribute(el, 'popovertarget') ?? attribute(el, 'dv-popovertarget');
            const target = popover && elementById(popover);
            if (target && attribute(target, 'popover') !== null) return true;
            const commandFor = attribute(el, 'commandfor') ?? attribute(el, 'dv-commandfor');
            return commandFor && elementById(commandFor) && says(el, 'command', 'dv-command');
        }
        for (const el of all(idCounts ? '[dv-onclick]' : '[onclick]')) {
            if (isHiddenSubtree(el) || !met(el) || matches(el, ':disabled,[aria-disabled=true i]') || closest(el, '.sample')) continue;
            if (!matches(el, 'button,[role=button i],[role=link i],a[href],input:is([type=button i],[type=submit i],[type=reset i],[type=image i])')) {
                if (!matches(el, 'div,span') || closest(el, `${controls},label`) || el.querySelector(controls)) continue;
            }
            const click = samplePage.scriptEffect(clickHandler(el));
            if (click === 'cancelled' || click === 'inert' && !nativeAction(el)) note('stub-click-handler', el);
        }
        return found;
    }
    function clippedTextIds() {
        const clipCache = new Map();
        const clipInfo = box => {
            if (clipCache.has(box)) return clipCache.get(box);
            const s = getComputedStyle(box);
            const fx = s.overflowX, fy = s.overflowY;
            const cx = /hidden|clip/.test(fx) && !/auto|scroll/.test(fx);
            const cy = /hidden|clip/.test(fy) && !/auto|scroll/.test(fy);
            const info = (cx || cy) ? {cx, cy, r: boxOf(box)} : null;
            clipCache.set(box, info);
            return info;
        };
        const clippedIds = new Set();
        const walker = treeWalker(root, NodeFilter.SHOW_TEXT);
        for (let node = walker.currentNode; node; node = walker.nextNode()) {
            if (!/\S/.test(node.data)) continue;
            const el = parentOf(node);
            if (!el || closest(el, 'head,script,style,template') || !visible(el)) continue;
            let clippers = null;
            for (let box = el; box; box = holder(box)) {
                const info = clipInfo(box);
                if (!info) continue;
                if (info.r.width <= 1 || info.r.height <= 1) break;
                if (!clippers) clippers = [];
                clippers.push(info);
            }
            if (!clippers) continue;
            range.selectNodeContents(node);
            const lines = Array.from(range.getClientRects(), plain);
            if (!lines.length) continue;
            for (const {cx, cy, r} of clippers) {
                if (lines.some(l => cx && (l.right > r.right + 1 || l.left < r.left - 1) ||
                                    cy && (l.bottom > r.bottom + 1 || l.top < r.top - 1))) {
                    clippedIds.add(textId(el, node));
                    break;
                }
            }
        }
        return clippedIds;
    }
    // Check whether WCAG 1.4.12 text-spacing overrides clip any text that was not already clipped.
    function spacingClipped() {
        const before = clippedTextIds();
        const sheet = page('createElement')('style');
        setAttribute(sheet, 'data-dv-spacing', '1');
        sheet.textContent = '* { line-height: 1.5 !important; letter-spacing: 0.12em !important; word-spacing: 0.16em !important; } p { margin-bottom: 2em !important; }';
        own(Node, 'appendChild')(page('head')() || root, sheet);
        let after;
        try {
            after = clippedTextIds();
        } finally {
            own(Element, 'remove')(sheet);
        }
        return {cut: [...after].filter(id => !before.has(id))};
    }
    // Check whether doubling font sizes to 200% clips text or introduces horizontal overflow.
    function zoomClipped() {
        const before = clippedTextIds();
        const beforeOverflow = scroller.scrollWidth - scroller.clientWidth;
        const saved = [];
        const walker = treeWalker(root, NodeFilter.SHOW_ELEMENT);
        for (let el = walker.currentNode; el && saved.length < 4096; el = walker.nextNode()) {
            if (!(el instanceof HTMLElement) || closest(el, 'head,script,style,template,svg,math') || !visible(el)) continue;
            const hasDirectText = Array.prototype.some.call(nodesOf(el), n => n.nodeType === Node.TEXT_NODE && /\S/.test(n.data));
            if (!hasDirectText && !matches(el, fields)) continue;
            const size = parseFloat(getComputedStyle(el).fontSize);
            if (!(size > 0)) continue;
            saved.push({el, orig: attribute(el, 'style'), size});
        }
        let after, afterOverflow;
        try {
            for (const {el, size} of saved) styleOf(el).setProperty('font-size', `${size * 2}px`, 'important');
            after = clippedTextIds();
            afterOverflow = scroller.scrollWidth - scroller.clientWidth;
        } finally {
            for (const {el, orig} of saved) {
                if (orig === null) removeAttribute(el, 'style');
                else setAttribute(el, 'style', orig);
            }
        }
        return {
            cut: [...after].filter(id => !before.has(id)),
            overflow: afterOverflow > beforeOverflow + 1 ? Math.round(afterOverflow) : 0
        };
    }
    // Overlap screens so that a control on one edge is whole on the next. A locked
    // page can't be scrolled by its reader, so don't scroll it here.
    function nextScreen() {
        const locked = /hidden|clip/.test(getComputedStyle(scroller).overflowY);
        if (!locked && !panels) {
            scroller.style.scrollSnapType = 'none';
            win.scrollTo({top: scrollY + innerHeight - 100, behavior: 'instant'});
            if (win.scrollY > scrollY) return true;
        }
        return nextPanel(locked ? 1 : Math.ceil((scrollY + innerHeight) / (innerHeight - 100)));
    }
    // After the page, go on through what scrolls by itself, such as a list in a dialog, for up to 12 screens. Then put it back.
    function nextPanel(screens) {
        const scrolls = el => /auto|scroll/.test(getComputedStyle(el).overflowY) && clientHeight(el) >= 60 &&
            scrollHeight(el) > clientHeight(el) + 1 && !matches(el, fields) && visible(el);
        if (!panels) samplePage.panels.set(win, panels = {
            left: Math.min(12, 39 - screens), moved: new Map(),
            list: Array.from(page('querySelectorAll')('*')).filter(el => el !== root && el !== body && scrolls(el))
        });
        while (panels.left > 0 && panels.list.length) {
            const [el] = panels.list, at = scrolledTop(el);
            if (!panels.moved.has(el)) {
                panels.moved.set(el, at);
                if (!onscreen(boxOf(el))) scrollIntoView(el, {block: 'center', behavior: 'instant'});
            }
            scrollInside(el, {top: at + clientHeight(el) * .85, behavior: 'instant'});
            if (scrolledTop(el) > at) {
                panels.left--;
                return true;
            }
            panels.list.shift();
        }
        for (const [el, top] of panels.moved) scrollInside(el, {top, behavior: 'instant'});
        samplePage.panels.delete(win);
        return false;
    }
    // The tag, the ID or first class, and how the text begins. Without either, what it is in. Never what someone typed.
    function nameOf(place) {
        const [path, child] = place.split(' [childNodes[');
        // Invert where() by depth, rather than searching the whole page for every finding.
        const [base, ...steps] = path.split(' > :nth-child(');
        if (base !== 'html' || !steps.length) return path;
        let el = root;
        for (const step of steps) {
            el = childrenOf(el)[Number(step.slice(0, -1)) - 1];
            if (!el) return path;
        }
        // Never cut through a word or a number, or through an emoji or a flag if there is only one long word.
        const begin = (line, granularity) => {
            let kept = '';
            for (const {segment} of new Intl.Segmenter(undefined, {granularity}).segment(line)) {
                if (kept.length + segment.length > 39) break;
                kept += segment;
            }
            return kept.trimEnd();
        };
        const brief = text => {
            const line = (text || '').replace(/\s+/g, ' ').trim();
            return line.length > 40 ? `${begin(line, 'word') || begin(line, 'grapheme')}…` : line;
        };
        const mark = of => {
            const id = brief(attribute(of, 'id')), kind = brief((attribute(of, 'class') || '').trim().split(/\s/)[0]);
            return id ? `#${id}` : kind && `.${kind}`;
        };
        const tag = of => tagOf(of) + mark(of), label = matches(el, fields) && el.labels?.[0];
        const said = of => ['aria-label', 'alt', 'placeholder', 'title'].map(name => brief(attribute(of, name))).find(Boolean);
        const words = brief(child ? textOf(nodesOf(el)[parseInt(child, 10)]) : textIn(el, up => !closest(up, wordless))) ||
            brief(matches(el, 'input[type=submit i],input[type=button i],input[type=reset i]') ? attribute(el, 'value') : label && textOf(label)) ||
            said(el) || matches(el, controls) && Array.from(el.querySelectorAll('[aria-label],[alt],[title],svg title'),
                inner => said(inner) || tagOf(inner) === 'title' && brief(textOf(inner))).find(Boolean);
        if (words) return `${tag(el)} “${words}”`;
        let up = el;
        while (up && !mark(up)) up = parentOf(up);
        return up && up !== el ? `${tag(el)} in ${tag(up)}` : tag(el);
    }
    if (advance) return nextScreen();
    if (reflow) return cutOff();
    if (spacing) return spacingClipped();
    if (zoom) return zoomClipped();
    if (names) return names.map(nameOf);

    const gap = (code, el) => missing.push([el ? where(el) : 'document', code]);
    function purposeIssue(input) {
        if (!(input instanceof HTMLInputElement) || input.readOnly || !Object.hasOwn(purposeTokens, input.type) ||
            (input.type === 'email' && input.multiple)) return;
        // Chrome's IDL getter parses the ordered section, address and contact
        // qualifiers. Never export the tokens (section names can be private).
        const hints = input.autocomplete.toLowerCase().split(' ');
        if (hints.at(-1) === 'webauthn') hints.pop();
        const field = hints.at(-1);
        if (!field || field === 'on' || field === 'off') return 'missing';
        if (!purposeTokens[input.type].includes(field)) return 'mismatch';
    }
    function hex(css) {
        const read = colour(css);
        return read && '#' + (read[3] < 1 ? [...read.slice(0, 3), 255 * read[3]] : read.slice(0, 3))
            .map(n => Math.round(n).toString(16).padStart(2, '0')).join('');
    }

    // Computed CSS resolves variables and escapes. A URL may be nested in a layer or a quoted image-set entry.
    const fileImage = s => /\burl\(|(?:\bimage(?:-set)?\(|,)\s*["']/i.test(s.backgroundImage);
    // A Range gives the font box, not ink. Keep just one plain text fragment
    // through any wrappers, not the first line, icon or heading of a larger control.
    // A native button's paint can be unknown while its geometry is still usable.
    function sampleCaption(node, control, rect, target, top) {
        if (labelParts.get(control) !== 1 || /[\p{S}\p{Co}]/u.test(node.data)) return;
        if (!contains(control, top)) {
            // A severely clipped run can have its centre outside the button.
            const box = boxOf(control);
            if (!intersects(box, rect) || covers(box, rect)) return;
            const x = (Math.max(box.left, rect.left) + Math.min(box.right, rect.right)) / 2;
            const y = (Math.max(box.top, rect.top) + Math.min(box.bottom, rect.bottom)) / 2;
            if (!contains(control, elementFromPoint(x, y))) return;
        }
        let inside = true, size;
        for (let child = node, el = parentOf(node); el; child = el, el = parentOf(el)) {
            const s = getComputedStyle(el);
            if (!still(s) || s.offsetPath !== 'none' || s.clip !== 'auto' || s.clipPath !== 'none' ||
                s.maskImage !== 'none') return;
            if (!inside) continue;
            if (s.writingMode !== 'horizontal-tb' || fileImage(s) || extras(el).length ||
                matches(el, '[aria-hidden=true i],[role=img]') ||
                Array.prototype.some.call(nodesOf(el), n => n !== child &&
                    (n.nodeType === Node.ELEMENT_NODE || n.nodeType === Node.TEXT_NODE && /\S/.test(n.data)))) return;
            if (child === node) {
                if (clear(s.webkitTextFillColor) || samplePage.iconFont(s)) return;
                size = parseFloat(s.fontSize);
                if (!(size > 0)) return;
            }
            inside = el !== control;
        }
        target.label_bounds = placed(rect);
        target.text_px = size;
    }

    // The root's background, or else the body's, covers the whole canvas however small its own box is.
    const contained = el => { const s = getComputedStyle(el); return s.contain !== 'none' || s.containerType !== 'normal'; };
    const base = getComputedStyle(root), canvas = !clear(base.backgroundColor) || base.backgroundImage !== 'none' ? root
        : [root, body].some(contained) ? null : body;
    // Where a background picture lies. One that is shown once, such as an icon beside a link, can take less than the box.
    function pictureOf(el, s, box) {
        if (s.backgroundImage === 'none') return null;
        if (el === canvas) return everywhere;
        if (s.backgroundRepeat !== 'no-repeat' || s.backgroundOrigin !== 'padding-box' || s.backgroundAttachment !== 'scroll' ||
            fragmentsOf(el).length > 1) return box;
        const sizes = s.backgroundSize.split(' ');
        // Start and length along one side, or the whole side if that isn't certain.
        function along(position, size, from, room) {
            const [, share, sign, shift] = /^(?:calc\()?(?:(-?[\d.]+)%)?(?: ([+-]) )?(?:(-?[\d.]+)px)?\)?$/.exec(position) || [];
            const [, amount, unit] = /^([\d.]+)(px|%)$/.exec(size) || [];
            if (amount === undefined || share === undefined && shift === undefined) return [from, room];
            const length = unit === '%' ? room * amount / 100 : +amount;
            return [from + (room - length) * (share || 0) / 100 + (sign === '-' ? -1 : 1) * (shift || 0), length];
        }
        const border = side => parseFloat(s[`border${side}Width`]);
        const [x, width] = along(s.backgroundPositionX, sizes[0], box.x + border('Left'), box.width - border('Left') - border('Right'));
        const [y, height] = along(s.backgroundPositionY, sizes[1], box.y + border('Top'), box.height - border('Top') - border('Bottom'));
        return width && height ? plain({x, y, width, height}) : null;
    }
    // What one element puts behind its text, or the reason that can't be told.
    const runFields = ['color', 'fontSize', 'fontWeight', 'textShadow', 'webkitTextFillColor', 'webkitTextStrokeWidth'];
    // animation-name persists after the effect ends. Only the static capture
    // witnesses completion; a replay or a second effect invalidates that witness.
    function settledEntrance(el, name) {
        const a = samplePage.entrances?.get(el);
        return a && a.animationName === name && !a.pending && a.playState === 'finished' &&
            Element.prototype.getAnimations.call(el).every(current => current === a);
    }
    const complexEffect = (s, el) => s.backdropFilter !== 'none' || s.maskImage !== 'none' || s.mixBlendMode !== 'normal' ||
        positioned(s) && s.clip !== 'auto' || s.clipPath !== 'none' || distorted(s) ||
        s.animationName !== 'none' && !settledEntrance(el, s.animationName);
    const surface = once(el => {
        if (generated.has(el)) return {reason: 'generated'};
        const s = getComputedStyle(el);
        // Without a box of its own, an element paints nothing and its effects reach nothing.
        if (s.display === 'contents') return {visibility: 'visible', layer: '#00000000'};
        if (s.opacity !== '1' || s.filter !== 'none' || complexEffect(s, el)) return {reason: 'effect'};
        if (native(el, s)) return {reason: 'native'};
        for (const pseudo of ['::first-line', '::first-letter']) {
            const run = getComputedStyle(el, pseudo);
            if (runFields.some(k => run[k] !== s[k]) ||
                (run.backgroundColor !== 'rgba(0, 0, 0, 0)' && run.backgroundColor !== s.backgroundColor) ||
                (run.backgroundImage !== 'none' && run.backgroundImage !== s.backgroundImage)) return {reason: 'lines'};
        }
        const box = plain(boxOf(el)), border = Math.max(...sides.map(k => parseFloat(s[`border${k}Width`])));
        const flat = s.backgroundClip === 'border-box' || s.backgroundClip === 'padding-box' ||
            s.backgroundClip === 'content-box' && s.backgroundImage === 'none' && clear(s.backgroundColor);
        // Inner shadows start inside the border.
        const reach = Math.max(0, ...shadows(s).filter(({inner}) => inner).map(({reach}) => reach + border));
        return {visibility: s.visibility, layer: flat ? hex(s.backgroundColor) : null, picture: pictureOf(el, s, box),
                box: el === canvas ? null : s.backgroundClip === 'border-box' ? box : shrink(box, border),
                calm: reach && (fragmentsOf(el).length > 1 ? plain({x: 0, y: 0, width: 0, height: 0}) : shrink(box, reach))};
    });
    // A compositing effect can be sampled separately, but mustn't hide a different obstacle above it.
    const ancestorReason = once(el => {
        const {reason} = surface(el);
        return reason && reason !== 'effect' ? reason : ancestorReason(parentOf(el)) || reason;
    });
    // The box that an element out of the normal flow is placed in, or null for one that keeps its place.
    const anchor = once(el => {
        const s = getComputedStyle(el);
        if (s.position === 'fixed' || s.position === 'sticky') return root;
        if (s.position === 'absolute') {
            const base = el instanceof HTMLElement && offsetParent(el);
            return base && getComputedStyle(base).position !== 'static' ? base : root;
        }
        return s.position === 'relative' && (parseFloat(s.top) || parseFloat(s.left)) || !still(s) ? parentOf(el) : null;
    });
    // In the normal flow, boxes keep clear of each other's margins. Text outside those of its own box can lie on a neighbour.
    const room = once(el => {
        const s = getComputedStyle(el), {x, y, width, height} = boxOf(el);
        if (s.display === 'contents') return everywhere;
        const [top, right, bottom, left] = sides.map(side => parseFloat(s[`margin${side}`]) || 0);
        return plain({x: x - left, y: y - top, width: width + left + right, height: height + top + bottom});
    });
    // How far a box pulls the next one over itself.
    const pull = once(el => {
        const s = getComputedStyle(el), beside = /flex|grid/.test(getComputedStyle(parentOf(el)).display);
        return Math.max(...(beside ? sides.slice(1) : ['Bottom']).map(side => -parseFloat(s[`margin${side}`]) || 0));
    });
    // Grid items lie on each other only if both were given a row and a column. Areas with different names keep apart.
    function sharesCell(a, b) {
        const [one, two] = [a, b].map(el => {
            const s = getComputedStyle(el);
            return [s.gridRowStart, s.gridRowEnd, s.gridColumnStart, s.gridColumnEnd];
        });
        const given = lines => [0, 2].every(i => !/^(?:auto|span)/.test(lines[i]) || !/^(?:auto|span)/.test(lines[i + 1]));
        const area = lines => isNaN(lines[0]) && lines.every(line => line === lines[0]);
        if (!given(one) || !given(two) || area(one) && area(two) && one[0] !== two[0]) return false;
        const line = text => text > 0 ? +text : NaN;
        const along = (lines, i) => [line(lines[i]), lines[i + 1] === 'auto' ? line(lines[i]) + 1
            : line(lines[i + 1]) || line(lines[i]) + line(lines[i + 1].replace('span ', ''))];
        return ![0, 2].some(i => along(one, i)[1] <= along(two, i)[0] || along(two, i)[1] <= along(one, i)[0]);
    }
    const opaqueLayer = layer => layer.length === 7 || layer.endsWith('ff');
    const photos = 'img,video,input[type=image i]';
    // Static pictures are empty unless their exact requests supplied verified bytes. An inert
    // replacement with the original aspect ratio can establish geometry only, never colour.
    const available = availableImages?.length ? new Set(availableImages) : null;
    const sized = sizedImages?.length ? new Set(sizedImages) : null;
    const unavailable = missingImages?.length ? new Set(missingImages) : null;
    function supplied(url) {
        const fragment = url.indexOf('#');
        if (fragment >= 0) url = url.slice(0, fragment);
        return live ? !unavailable?.has(url) : available?.has(url);
    }
    const decoded = el => tagOf(el) === 'img' && el.complete && el.naturalWidth > 0 && el.naturalHeight > 0;
    const loadedPhoto = once(el => decoded(el) && supplied(el.currentSrc));
    function missingFile(style) {
        if (!fileImage(style)) return false;
        if (live ? !unavailable : !available) return !live;
        // Computed CSS quotes URLs, including image-set entries. Every layer must be accounted for.
        let found = false;
        for (const [, value] of style.backgroundImage.matchAll(/(?:\b(?:url|image(?:-set)?)\(|,)\s*"((?:[^"\\]|\\.)*)"/gi)) {
            if (!supplied(value.replace(/\\(["\\])/g, '$1'))) return true;
            found = true;
        }
        return !found;
    }

    const sizing = el => Element.prototype.computedStyleMap?.call(el);
    const definite = value => value?.unit === 'px' || value?.unit === 'percent';
    const stableLimit = (style, size) => {
        const min = style.get(`min-${size}`), max = style.get(`max-${size}`);
        return (min?.value === 'auto' || definite(min)) && (max?.value === 'none' || definite(max));
    };
    const fixedSize = once(el => {
        const style = sizing(el);
        return style?.get('width')?.unit === 'px' && style.get('height')?.unit === 'px' &&
            stableLimit(style, 'width') && stableLimit(style, 'height') &&
            /^(?:block|inline-block|flow-root|(?:inline-)?(?:flex|grid))$/.test(getComputedStyle(el).display);
    });
    // Computed colour adjustments can be chained. Exactly zero blur, unlike
    // even a small positive radius, cannot spread an absent pixel.
    const pointFilter = /^(?:none|(?:(?:(?:brightness|contrast|grayscale|invert|opacity|saturate|sepia)\([\d.]+\)|hue-rotate\(-?[\d.]+deg\)|blur\(0px\)) ?)+)$/;
    const filtered = once(el => !pointFilter.test(getComputedStyle(el).filter) || filtered(parentOf(el)));
    // The cross size of a stretched item in a single flex line comes from the row,
    // not the file. Auto cross margins or a wrapping row lose that guarantee.
    function stretchedHeight(parent, s, style) {
        const row = getComputedStyle(parent);
        return row.display.includes('flex') && row.flexDirection.startsWith('row') && row.flexWrap === 'nowrap' &&
            row.writingMode === 'horizontal-tb' && style.get('height').value === 'auto' &&
            /^(?:normal|stretch)$/.test(s.alignSelf === 'auto' ? row.alignItems : s.alignSelf) &&
            style.get('margin-top').value !== 'auto' && style.get('margin-bottom').value !== 'auto' &&
            still(s) && clips(s, 'Y') && s.offsetPath === 'none' && !shadows(s).length &&
            still(row) && childrenOf(parent).length === 1 && !/\S/.test(textOf(parent));
    }
    const clips = (s, axis) => /^(?:hidden|auto|scroll)$/.test(s[`overflow${axis}`]) ||
        s[`overflow${axis}`] === 'clip' && !parseFloat(/[\d.]+(?=px)/.exec(s.overflowClipMargin)?.[0]);
    // A descendant placed outside its containing block escapes the clip.
    const heldInside = once(el => {
        for (const child of pictured.get(el).keys())
            if (holder(child) !== el || !heldInside(child)) return false;
        return true;
    });
    // A missing width can extend across a bar without extending down the page. Require
    // fixed-height pictures, unbroken rows, and a single in-flow item in ordinary wrappers.
    function staysInRows(el, band) {
        const s = getComputedStyle(el), held = pictured.get(el);
        if (!still(s) || s.offsetPath !== 'none' || s.writingMode !== 'horizontal-tb' || s.filter !== 'none' ||
            s.position === 'sticky' || s.cssFloat !== 'none' || shadows(s).length) return false;
        if (!held.size) {
            const style = sizing(el);
            return clips(s, 'Y') && style?.get('height')?.unit === 'px' && stableLimit(style, 'height');
        }
        const flex = s.display.includes('flex');
        if (flex && s.flexWrap !== 'nowrap' || !flex && !/^(?:block|inline|inline-block|flow-root)$/.test(s.display)) return false;
        let items = 0;
        for (const node of nodesOf(el)) {
            if (node.nodeType === Node.TEXT_NODE && /\S/.test(node.data)) return false;
            if (node.nodeType !== Node.ELEMENT_NODE) continue;
            const item = getComputedStyle(node);
            if (item.display === 'none' || positioned(item)) continue;
            if (!flex && ++items > 1) return false;
            if (flex && s.flexDirection.startsWith('column') && sizing(node)?.get('height')?.unit !== 'px') return false;
        }
        for (const child of held.keys()) {
            const box = boxOf(child);
            if (box.top < band.top || box.bottom > band.bottom || !staysInRows(child, band)) return false;
        }
        return true;
    }
    const rectOf = once(el => plain(boxOf(el)));
    // A fixed, sized panel can be translated past the end of the viewport without
    // clipping its contents. Only start-aligned normal flow can grow away from us.
    const beyondEnd = once(el => {
        if (!(el instanceof HTMLElement)) return false;
        const box = rectOf(el);
        if (box.left < innerWidth && box.right > 0) return false;
        const s = getComputedStyle(el), rtl = s.direction === 'rtl';
        if ((rtl ? box.right > 0 : box.left < innerWidth) || s.writingMode !== 'horizontal-tb' ||
            s.offsetPath !== 'none' || s.filter !== 'none' || shadows(s).length || scrolledLeft(el) ||
            s.borderImageSource !== 'none' || s.outlineStyle !== 'none' || matches(el, photos) && !clips(s, 'X')) return false;
        if (s.position === 'fixed') {
            const style = sizing(el), base = offsetParent(el);
            return !transformed(s) && s.translate === 'none' && definite(style?.get('width')) && definite(style.get('height')) &&
                stableLimit(style, 'width') && stableLimit(style, 'height') && (definite(style.get('left')) || definite(style.get('right'))) &&
                !Element.prototype.getAnimations.call(el).length && (!base || beyondEnd(base));
        }
        const parent = parentOf(el);
        if (!parent || s.position !== 'static' || !still(s) || s.cssFloat !== 'none' ||
            parseFloat(s.marginInlineStart) < 0 || !/^(?:block|list-item|inline)$/.test(s.display)) return false;
        const outer = getComputedStyle(parent);
        return /^(?:block|list-item)$/.test(outer.display) && outer.direction === s.direction && outer.textIndent === '0px' &&
            (outer.textAlign === 'start' || outer.textAlign === (rtl ? 'right' : 'left')) &&
            (s.display !== 'inline' || matches(el, photos) && childrenOf(parent).length === 1) && beyondEnd(parent);
    });
    // A closed viewport panel can't grow the page. Opacity applies to its
    // whole subtree, except for descendants promoted into the top layer.
    const closedPanel = once(el => {
        if (!(el instanceof HTMLElement)) return false;
        const s = getComputedStyle(el);
        if (s.visibility !== 'hidden' || matches(el, ':is(:modal,:popover-open,:fullscreen)')) return false;
        if (s.position !== 'fixed') return closedPanel(parentOf(el));
        return !offsetParent(el) && s.display !== 'contents' && s.opacity === '0' && still(s) &&
            !complexEffect(s, el) && !scrolledLeft(el) && !scrolledTop(el) &&
            !Element.prototype.getAnimations.call(el, {subtree: true}).length &&
            !Element.prototype.querySelector.call(el, ':is(:modal,:popover-open,:fullscreen)');
    });
    const fixedReach = once(el => {
        const s = getComputedStyle(el);
        if (s.position !== 'fixed' || !(el instanceof HTMLElement) || offsetParent(el) || !still(s) ||
            s.offsetPath !== 'none' || s.filter !== 'none' || !heldInside(el)) return null;
        const style = sizing(el);
        // Even two fixed insets don't fix an auto-sized replaced element's size.
        const bounded = (axis, size, start, end) => clips(s, axis) && definite(style?.get(size)) &&
            stableLimit(style, size) && (definite(style.get(start)) || definite(style.get(end)));
        const box = boxOf(el), x = bounded('X', 'width', 'left', 'right');
        const y = bounded('Y', 'height', 'top', 'bottom') || definite(style?.get('top')) &&
            (definite(style.get('height')) || s.display.includes('flex') && s.flexDirection.startsWith('column')) &&
            staysInRows(el, box);
        if (!x && !y) return null;
        return {left: x ? box.left : -Infinity, right: x ? box.right : Infinity,
                top: y ? box.top : -Infinity, bottom: y ? box.bottom : Infinity};
    });
    // A cross-axis translation cannot move a picture into its neighbour's column in one
    // flex row. Check the specified movement: translateX(100%) on a placeholder resolves to 0.
    const nextSibling = own(Element, 'nextElementSibling');
    function besideInRow(el, child, from, rect) {
        if (!from || !matches(child, photos) || nextSibling(child) !== from && nextSibling(from) !== child ||
            !covers(boxOf(from), rect)) return false;
        const row = getComputedStyle(el), s = getComputedStyle(child), text = getComputedStyle(from);
        if (!row.display.includes('flex') || row.flexWrap !== 'nowrap' || !row.flexDirection.startsWith('row') ||
            row.writingMode !== 'horizontal-tb' || s.order !== text.order || s.position !== 'static' ||
            text.minWidth !== 'auto' || text.maxWidth !== 'none' || sizing(from)?.get('width')?.value !== 'auto' ||
            !clips(s, 'X') || solid(s) || filtered(child) || s.offsetPath !== 'none' || s.translate !== 'none' || transformed(s) ||
            [s, text].some(item => parseFloat(item.marginLeft) < 0 || parseFloat(item.marginRight) < 0)) return false;
        const moves = sizing(child)?.get('transform');
        if (!moves?.length || typeof win.CSSTranslate !== 'function') return false;
        for (const move of moves) if (!(move instanceof win.CSSTranslate) || !move.is2D || move.x.value !== 0) return false;
        return true;
    }
    const inFlow = once(el => {
        const s = getComputedStyle(el);
        return !anchor(el) && s.offsetPath === 'none' && s.writingMode === 'horizontal-tb' &&
            !(parseFloat(s.marginTop) < 0 || parseFloat(s.marginBottom) < 0);
    });
    // A clearing block grows with its pictures only if none can escape a shorter wrapper.
    const growsWithPictures = once(el => {
        if (!inFlow(el)) return false;
        const s = getComputedStyle(el), held = pictured.get(el);
        if (!held.size) return clips(s, 'Y');
        if (!/^(?:block|inline|flow-root)$/.test(s.display) || sizing(el)?.get('height')?.value !== 'auto' ||
            s.maxHeight !== 'none' || s.contain !== 'none' || s.containerType !== 'normal' ||
            s.columnCount !== 'auto' || s.columnWidth !== 'auto' || s.aspectRatio !== 'auto') return false;
        for (const child of held.keys()) if (!growsWithPictures(child)) return false;
        return true;
    });
    const clearsPictures = once(el => {
        const s = getComputedStyle(el);
        if (s.cssFloat !== 'none' || !growsWithPictures(el)) return false;
        if (s.display === 'flow-root' || /^(?:hidden|auto|scroll)$/.test(s.overflowY)) return true;
        const after = getComputedStyle(el, '::after');
        return s.display === 'block' && after.clear === 'both' && /^(?:block|table)$/.test(after.display) &&
            after.content !== 'none' && after.content !== 'normal' && after.position === 'static' &&
            after.cssFloat === 'none' && !(parseFloat(after.marginBottom) < 0);
    });
    // A float can hang below its own parent without crossing back over an earlier,
    // cleared block. In particular its parent may have no height at all.
    function floatedBelow(leaf, from, child, rect) {
        if (!/^(?:block|flow-root)$/.test(getComputedStyle(parentOf(from)).display) ||
            !(Node.prototype.compareDocumentPosition.call(child, from) & Node.DOCUMENT_POSITION_FOLLOWING) ||
            !clearsPictures(child) || !inFlow(from)) return false;
        const box = boxOf(from);
        if (rect.top < box.top || rect.left < box.left || rect.right > box.right || rect.bottom <= box.bottom ||
            boxOf(child).bottom > box.top) return false;
        let floated = false;
        for (let at = leaf; at !== from; at = parentOf(at)) {
            if (!inFlow(at)) return false;
            if (getComputedStyle(at).cssFloat !== 'none' && covers(boxOf(at), rect)) floated = true;
        }
        return floated;
    }
    // A collapsed picture can cover a text run even when a style or gradient is the
    // first reason its paint was unreadable. Apply the same geometry to pixel reads.
    function onPicture(leaf, rect) {
        let place = null, opaque = null;
        for (let el = leaf, from = null; el; from = el, el = parentOf(el)) {
            if (from && place !== root) place = anchor(from) || place;
            const held = pictured.get(el);
            if (held?.size) {
                const grid = from && getComputedStyle(el).display.includes('grid');
                const outside = from && !covers(room(from), middle(rect));
                for (const [child, reach] of held) {
                    if (child === from) continue;
                    const shared = grid && sharesCell(child, from);
                    if (opaque && reach !== Infinity && !shared) continue;
                    if (!place && !shared && reach <= rect.height / 4 &&
                        (!outside || !reach && floatedBelow(leaf, from, child, rect))) continue;
                    if (reach === Infinity) {
                        const clip = fixedReach(child);
                        if (clip && !intersects(clip, rect) || !place && !outside && besideInRow(el, child, from, rect)) continue;
                    }
                    return true;
                }
            }
            if (el === place) place = null;
            if (!opaque) {
                const {visibility, layer, box} = surface(el);
                if (visibility === 'visible' && layer && opaqueLayer(layer) && (!box || covers(box, rect))) opaque = el;
            }
        }
        return false;
    }
    // A shadow, effect or translucent gradient can obscure the reason for
    // missing paint, so look through to the first opaque backing.
    function omittedPicture(leaf, rect) {
        if (pictured.size && onPicture(leaf, rect)) return true;
        for (let el = leaf; el; el = parentOf(el)) {
            const {reason, visibility, layer, picture, box} = surface(el);
            if (visibility === 'hidden' && el !== body && el !== root) continue;
            if (reason === 'generated' || (reason || picture && intersects(picture, rect)) && missingFile(getComputedStyle(el))) return true;
            if (layer && opaqueLayer(layer) && (!box || covers(box, rect))) break;
        }
        return boxes.some(b => !b.ink && intersects(b.rect, rect) && (b.extra
            ? missingFile(getComputedStyle(b.el, '::before')) || missingFile(getComputedStyle(b.el, '::after'))
            : !contains(b.el, leaf) && (matches(b.el, photos) && !loadedPhoto(b.el) || missingFile(getComputedStyle(b.el)))));
    }
    function paint(leaf, rect) {
        const reason = ancestorReason(leaf);
        if (reason) return {reason};
        if (pictured.size && onPicture(leaf, rect)) return {reason: 'media'};
        const background = [];
        for (let el = leaf; el; el = parentOf(el)) {
            const {visibility, layer, picture, box, calm} = surface(el);
            // An inner shadow lies on its own box. Only its middle is free of it, unless something opaque lies in front.
            if (calm && !covers(calm, rect)) return {reason: 'effect'};
            // A child may restore visibility. The hidden ancestor's own box
            // isn't painted, but effects on its subtree still matter above.
            if (visibility === 'hidden' && el !== body && el !== root) continue;
            if (visibility !== 'visible') return {reason: 'visibility'};
            if (!layer || picture && intersects(picture, rect)) return {reason: 'background'};
            if (layer.length === 9 && layer.endsWith('00')) continue;
            if (box && !covers(box, rect)) return {reason: 'box'};
            background.unshift(layer);
            if (opaqueLayer(layer)) return {background, backing: el};
        }
        return {reason: 'surface'};
    }

    // Lines of text can touch. They get in each other's way only where the middle of one meets the middle of another.
    const middle = r => plain({x: r.x, y: r.y + r.height / 4, width: r.width, height: r.height / 2});
    const meets = (box, rect) => box.ink ? intersects(middle(box.rect), middle(rect)) : intersects(box.rect, rect);
    // A painted box can lie under the text's own opaque backing, as a page does
    // under a fixed bar. Trust that only where Chrome's hit stack shows the order;
    // the root and body paint on the canvas, below boxes the stack puts under them.
    function beneath(box, rect, backing) {
        if (!backing || backing === body || backing === root) return false;
        const stack = stackAt(common(box.rect, rect)), upper = stack.indexOf(backing);
        return upper >= 0 && stack.indexOf(box.el) > upper;
    }

    const contrastUse = samplePage.contrastUse(win.document, parentOf, matches, attribute);

    // Keep intersecting paint from outside the control, including ink and pointer-transparent overlays.
    let interest;
    if (contrastOnly) {
        range.selectNodeContents(contrastOnly.control);
        interest = common(plain(range.getBoundingClientRect()), screen);
    }
    function note(el, rect, region, kind) {
        if (interest && !intersects(rect, interest)) return;
        const seen = common(common(rect, region || everywhere), screen);
        if (seen.width > 0 && seen.height > 0) boxes.push({el, rect: seen, ...kind});
    }
    // An inline drawing paints only its shapes, so the lines of a diagram leave most of the text beside them alone. Return a
    // box for each shape, and short ones along a line, or one for the whole drawing if that isn't certain.
    function shapesOf(svg, r) {
        const all = Array.from(svg.querySelectorAll('*')), s = getComputedStyle(svg), found = [];
        if (Math.min(r.width, r.height) < 48 || all.length > 1000 || painted(s)) return [r];
        for (const shape of all) {
            const its = getComputedStyle(shape), box = plain(boxOf(shape));
            if (its.filter !== 'none' || its.maskImage !== 'none' || /^(?:foreignObject|animate|animateTransform|animateMotion|set)$/.test(tagOf(shape))) return [r];
            if (!matches(shape, 'path,line,polyline,polygon,rect,circle,ellipse,text,image,use') || !visible(shape) ||
                closest(shape, 'defs,symbol,clipPath,mask,pattern,marker')) continue;
            const none = /^(?:none|rgba\(0, 0, 0, 0\))$/, wide = none.test(its.stroke) ? 0 : parseFloat(its.strokeWidth) || 0;
            const hollow = none.test(its.fill) && !matches(shape, 'image,use');
            if (hollow && !wide) continue;
            const open = hollow && matches(shape, 'path,line,polyline') && shape.getScreenCTM?.();
            const length = open ? shape.getTotalLength() : 0, scale = open ? Math.sqrt(Math.abs(open.a * open.d - open.b * open.c)) : 1;
            const reach = wide * scale / 2 + 1, steps = Math.min(400, Math.ceil(length * scale / 8));
            if (!steps) {
                if (box.width || box.height) found.push(shrink(box, -reach));
                continue;
            }
            // An arrowhead can stick out as far as its line is wide, several times over.
            const marked = [its.markerStart, its.markerMid, its.markerEnd].some(marker => marker !== 'none') ? 10 * reach : reach;
            let last = shape.getPointAtLength(0).matrixTransform(open);
            for (let step = 1; step <= steps; step++) {
                const next = shape.getPointAtLength(length * step / steps).matrixTransform(open);
                const x = Math.min(last.x, next.x), y = Math.min(last.y, next.y);
                found.push(shrink({x, y, width: Math.max(last.x, next.x) - x, height: Math.max(last.y, next.y) - y}, -marked));
                last = next;
            }
            if (found.length > 4000) return [r];
        }
        return s.overflow === 'visible' ? found : found.map(part => common(part, r)).filter(part => part.width > 0 && part.height > 0);
    }
    // If it isn't certain where ::before or ::after of an element lies, nothing in the element is.
    function add(el, rect) {
        const added = extras(el);
        for (const {name, loose, ink, rects} of added) {
            if (rects) for (const rect of rects) note(el, rect, null, {ink, extra: name});
            else if (loose) {
                generated.add(el);
                note(el, rect);
            }
        }
        return added;
    }

    // Ignore only collapsible end spaces, never non-breaking spaces or preformatted layout.
    function linesOf(node, el) {
        range.selectNodeContents(node);
        const text = node.data;
        if (/^[ \t\r\n]|[ \t\r\n]$/.test(text) && getComputedStyle(el).whiteSpaceCollapse === 'collapse') {
            let start = 0, end = text.length;
            while (start < end && /[ \t\r\n]/.test(text[start])) start++;
            while (end > start && /[ \t\r\n]/.test(text[end - 1])) end--;
            range.setStart(node, start);
            range.setEnd(node, end);
        }
        return Array.from(range.getClientRects(), plain);
    }

    // The first screen accounts for the whole page. Later ones look only at what has come into view, or nearly.
    const first = !contrastOnly && !scrollY && !panels, near = r => r.right >= -innerWidth && r.left <= 2 * innerWidth && r.bottom >= -innerHeight && r.top <= 2 * innerHeight;
    // Pictures often aren't loaded here. One that takes its size from its file then has no height, but in use it can lie
    // behind text that looks clear of it now. For each box around such a picture: the child that holds it, and how far
    // that child reaches over its neighbours.
    const pictured = new Map();
    // Blink's FEDropShadow::MapEffect translates the source and uses
    // FEGaussianBlur::MapEffect's outset of 1.5 kernel widths. For positive
    // integral sigma the kernel max(2, round(3 * sqrt(2π) * sigma / 4)) is
    // at most 2 * sigma. Use only at 1:1 scale and round source edges out.
    function noteShadow(picture, s) {
        const drop = /^drop-shadow\(rgba?\([^)]+\) (-?\d+)px (-?\d+)px ([1-9]\d*)px\)$/.exec(s.filter);
        if (!drop || win.devicePixelRatio !== 1 || !clips(s, 'X') || !clips(s, 'Y') ||
            s.outlineStyle !== 'none' || s.borderImageSource !== 'none' || shadows(s).length) return false;
        for (let el = picture; el; el = parentOf(el)) {
            const style = el === picture ? s : getComputedStyle(el);
            if (el !== picture && style.filter !== 'none' || !still(style) || complexEffect(style, el) ||
                style.offsetPath !== 'none' || style.perspective !== 'none' || style.transformStyle !== 'flat') return false;
        }
        const box = rectOf(picture), pad = 3 * Number(drop[3]);
        const left = Math.floor(box.left), top = Math.floor(box.top);
        // This is omitted paint, not a reconstructed colour. The walker
        // records the original image separately.
        note(picture, plain({x: left + Number(drop[1]) - pad, y: top + Number(drop[2]) - pad,
            width: Math.ceil(box.right) - left + 2 * pad, height: Math.ceil(box.bottom) - top + 2 * pad}));
        return true;
    }
    function trackPicture(picture, place) {
        pictured.set(picture, new Map());
        for (let child = picture, el = parentOf(child); el; child = el, el = parentOf(el)) {
            if (place !== root) place = anchor(child) || place;
            const held = pictured.get(el) || pictured.set(el, new Map()).get(el);
            if (!place && held.has(child)) break;
            held.set(child, place ? Infinity : Math.max(pull(child), held.get(child) || 0));
            if (el === place) place = null;
        }
    }
    for (const picture of page('querySelectorAll')(photos)) {
        if (loadedPhoto(picture) || picture.videoWidth || !fragmentsOf(picture).length) continue;
        const style = sizing(picture), width = style?.get('width'), height = style?.get('height');
        const s = getComputedStyle(picture);
        const verified = sized && decoded(picture) && sized.has(picture.currentSrc) && (definite(width) || definite(height));
        if (filtered(picture) && !closedPanel(picture)) {
            if (first) gap('media', picture);
            if (!verified || !noteShadow(picture, s)) trackPicture(picture, root);
            continue;
        }
        const parent = parentOf(picture), framed = !positioned(s) && fixedSize(parent);
        if (width?.unit && (height?.unit === 'px' || height?.unit && (positioned(s) || framed) ||
            framed && stretchedHeight(parent, s, style)) && stableLimit(style, 'width') && stableLimit(style, 'height')) continue;
        if (verified) continue;
        // A zero placeholder is not a zero constraint. Require an actual clipped, fixed zero
        // axis on an out-of-flow box; the other axis may still be auto.
        if (positioned(s) && !painted(s) &&
            (width?.unit === 'px' && !width.value && stableLimit(style, 'width') && clips(s, 'X') && !boxOf(picture).width ||
             height?.unit === 'px' && !height.value && stableLimit(style, 'height') && clips(s, 'Y') && !boxOf(picture).height)) continue;
        if (first) gap('media', picture);
        // An invisible in-flow image can still expand a painted wrapper. Require
        // separation from normal flow and retain the control's size uncertainty.
        if (s.visibility === 'hidden' && s.animationName === 'none' && (positioned(s) || closedPanel(parent)) ||
            beyondEnd(picture)) {
            for (let el = picture; el && !pictured.has(el); el = parentOf(el)) pictured.set(el, new Map());
            continue;
        }
        // A fixed-size wrapper cannot grow the surrounding scrollport. The picture
        // can spill out of it, but not through the outer clip. Revisit after scrolling.
        if (framed && !intersects(frame(parent), screen)) continue;
        trackPicture(picture, null);
    }
    // A missing range alone doesn't distinguish a closed menu from deferred layout.
    // Keep the computed display through the ancestor chain only in a stable static state.
    const stableDisplay = once(el => {
        const s = getComputedStyle(el);
        if (s.contentVisibility !== 'visible' || s.visibility !== 'visible' || s.opacity !== '1' ||
            transformed(s) || Element.prototype.getAnimations.call(el).length || s.containerType.includes('scroll-state')) return;
        if (el === root) return s.display;
        const above = stableDisplay(parentOf(el));
        return !above || above === 'none' ? above : s.display;
    });
    function nonrenderedText(el, lines) {
        if (!first || live || lines.some(line => line.width > 0 && line.height > 0)) return;
        const display = stableDisplay(el);
        if (!display) return;
        if (display === 'none' && !lines.length)
            return {reason: 'display-none', display, rects: 0, positive_rects: 0};
        // A link's box and its other children can still have positive area.
        if (lines.length && getComputedStyle(el).fontSize === '0px' && !clipped(el))
            return {reason: 'zero-font-size', text_px: 0, positive_rects: 0};
    }
    const walker = treeWalker(root, NodeFilter.SHOW_ELEMENT | NodeFilter.SHOW_TEXT);
    for (let node = walker.currentNode; node; node = walker.nextNode()) {
        // Past this many on one screen, only count the rest.
        const full = samples.length + targets.length >= 4096;
        if (node.nodeType === Node.TEXT_NODE) {
            if (!/\S/.test(node.data)) continue;
            const el = parentOf(node);
            if (!first && el) {
                const er = rectOf(el);
                if (er.width > 1 && er.height > 1 && (er.top > 2 * innerHeight || er.bottom < -4 * innerHeight)) continue;
            }
            const lines = linesOf(node, el), rect = lines.find(onscreen);
            if (!rect && !first || interest && !lines.some(line => intersects(line, interest)) || closest(el, wordless)) continue;
            // Record every other piece of text that isn't sampled, and why.
            const skip = code => {
                const id = textId(el, node), proof = code === 'hidden' && nonrenderedText(el, lines);
                unread.push(proof ? [id, code, proof] : [id, code]);
            };
            const closed = matches(el, 'details:not([open])');
            if (closed || !visible(el)) {
                const s = getComputedStyle(el);
                if (closed || s.display !== 'contents' || s.visibility !== 'visible' || faded(el)) {
                    // Without scripts, only scrolling could show it later. One screen's record is enough.
                    if (first) skip(closest(el, 'details:not([open])') ? 'folded' : 'hidden');
                    continue;
                }
            }
            for (const line of lines) note(el, line, frame(el), {ink: true, node});
            if (!rect) {
                skip(lines.some(l => l.width > 0 && l.height > 0 && l.right + scrollX > 0 && l.bottom + scrollY > 0)
                    ? 'outside' : 'hidden');
                continue;
            }
            // Use the nearest control, never an arbitrary disabled ancestor. Native :disabled
            // includes fieldset inheritance except for controls in its first legend.
            const control = closest(el, controls);
            if (contrastOnly && control !== contrastOnly.control) continue;
            if (contrastOnly && lines.some(line => line.width > 0 && line.height > 0 &&
                (!covers(screen, line) || !covers(frame(el), line)))) { skip('outside'); continue; }
            const use = contrastUse(el, control);
            if (use === 'disabled') {
                skip(hidden(el, rect) ? 'hidden' : 'disabled');
                continue;
            }
            if (full) { skip('limit'); continue; }
            // Count only sampled fragments, never read the whole control or
            // its accessible name. A word split across spans isn't a set of icons.
            const lexical = wordy(node.data);
            if (control && lexical) labelParts.set(control, (labelParts.get(control) || 0) + 1);
            const single = lexical && samplePage.singleLetter.test(node.data);
            const caption = control && lexical && !single && lines.length === 1 && buttons.get(control);
            samples.push({node, el, rect, lines, control, use, lexical, single, caption});
            continue;
        }
        if (!live && first && tagOf(node) === 'script' && samplePage.scriptType.test((attribute(node, 'type') || '').trim())) gap('scripts');
        if (first && matches(node, 'link[rel~=stylesheet i]:not([disabled])') && !node.sheet) gap('styles');
        const r = rectOf(node);
        if (!first && !near(r)) continue;
        const control = !contrastOnly && matches(node, controls) && !matches(node, ':disabled') && !closest(node, '[inert]');
        const stop = control && stops(node);
        if (!visible(node)) {
            // Keyboard focus still reaches a control that is only transparent.
            if (stop && shown(node, {checkVisibilityCSS: true, contentVisibilityAuto: true}) && lost(node)) concealed.push(where(node));
            continue;
        }
        const away = r.right + scrollX <= 0 || r.bottom + scrollY <= 0;
        // A box of 1 px or less can still show what is placed outside it, so look for its contents.
        const tiny = r.width <= 1 || r.height <= 1;
        if (tiny) range.selectNodeContents(node);
        if (away || (tiny || onscreen(r)) && hidden(node, tiny ? plain(range.getBoundingClientRect()) : r)) {
            if (stop && lost(node)) concealed.push(where(node));
            // What ::before adds can be placed elsewhere.
            if (add(node, r).some(({loose}) => loose)) gap('generated', node);
            continue;
        }
        const added = add(node, r);
        if (!onscreen(r)) {
            if (first && control && !tiny) unseen.push(where(node));
            // Its picture, or a stylesheet that is missing, may give it a size.
            if (first && control && tiny) targets.push({where: where(node), picture: pictured.has(node)});
            if (tiny && added.length) gap('generated', node);
            continue;
        }
        const style = getComputedStyle(node), field = matches(node, fields), embedded = matches(node, media) || shadowOf(node);
        if (tagOf(node) === 'svg') for (const part of shapesOf(node, r)) note(node, part, frame(holder(node)));
        else if (field || embedded) note(node, r, frame(holder(node)));
        else if (painted(style)) for (const rect of Array.from(fragmentsOf(node), plain))
            for (const part of parts(style, rect, pictureOf(node, style, rect))) note(node, part, frame(holder(node)));
        if (contrastOnly) continue;
        if (embedded && (tagOf(node) !== 'img' || shadowOf(node) || !loadedPhoto(node))) gap('media', node);
        else if (field && matches(node, ':is(input,select,textarea):disabled')) unread.push([where(node), 'disabled']);
        else if (field) gap('field', node);
        if (added.length || wordyMarker(node, style)) gap('generated', node);
        // Native :disabled accounts for the first legend of a disabled
        // fieldset. ARIA alone doesn't establish that a control is inoperable.
        if (!control) continue;
        if (full) { unseen.push(where(node)); continue; }
        const fragments = Array.from(fragmentsOf(node), plain), area = largest(node, fragments);
        // A link can sit in the middle of a label.
        const hit = covers(screen, area) && (matches(node, toggle) ? [.5, .1, .3, .7, .9] : [.5])
            .some(share => reaches(elementFromPoint(area.x + area.width * share, area.y + area.height / 2), node));
        const target = {where: where(node), ...placed(area), hit};
        if (!hit && covers(screen, area) && stop) {
            const top = elementFromPoint(area.x + area.width * .5, area.y + area.height / 2);
            for (let up = top; up && up !== root; up = parentOf(up)) {
                const us = getComputedStyle(up);
                if ((us.position === 'fixed' || us.position === 'sticky') && !contains(up, node)) {
                    target.obscured = true;
                    break;
                }
            }
        }
        if (Math.min(area.width, area.height) < floor) {
            target.square = hit && hitSquare(node, area, floor) ? floor : null;
            target.sentence = inSentence(node);
            // It may be larger once its picture is there.
            target.picture = pictured.has(node);
        }
        if (nameIssue(node)) target.nameIssue = true;
        if (hit) target.purposeIssue = purposeIssue(node);
        if (captions && hit && matches(node, 'button,[role=button]')) buttons.set(node, target);
        if (!tiny) {
            let fixed = false;
            for (let up = node; up && up !== root; up = parentOf(up)) {
                const pos = getComputedStyle(up).position;
                if (pos === 'fixed' || pos === 'sticky') { fixed = true; break; }
            }
            if (!fixed) controlBoxes.push({el: node, rect: r, fragments, hit, where: target.where});
        }
        targets.push(target);
    }
    for (let i = 0; i < controlBoxes.length && overlaps.length < 50; i++) {
        const a = controlBoxes[i];
        for (let j = i + 1; j < controlBoxes.length && overlaps.length < 50; j++) {
            const b = controlBoxes[j];
            if (!collide(a.rect, b.rect) || contains(a.el, b.el) || contains(b.el, a.el)) continue;
            if (a.el.control === b.el || b.el.control === a.el) continue;
            const la = a.el.labels, lb = b.el.labels;
            if ((la && Array.prototype.includes.call(la, b.el)) || (lb && Array.prototype.includes.call(lb, a.el))) continue;
            // A wrapped inline link does not occupy the empty ends of its lines.
            if ((a.fragments.length > 1 || b.fragments.length > 1) &&
                !a.fragments.some(x => b.fragments.some(y => collide(x, y)))) continue;
            const inset = searchInset(a, b) || searchInset(b, a);
            if (inset) searchInsets[overlaps.length] = inset;
            overlaps.push([a.where, b.where]);
        }
    }
    // In a natural-height column a later picture in the same block can grow
    // that block downward, but cannot negotiate its specified cross size.
    function sameColumnItem(el, parent, s, held) {
        if (s.display !== 'flex' || s.flexDirection !== 'column' || s.flexWrap !== 'nowrap' ||
            s.writingMode !== 'horizontal-tb' || held.size !== 1 || held.get(el) !== 0 ||
            sizing(parent)?.get('height')?.value !== 'auto' || s.maxHeight !== 'none' || s.aspectRatio !== 'auto' ||
            contained(parent) || !inFlow(parent) || !inFlow(el)) return false;
        for (const [child, reach] of pictured.get(el)) if (reach || !inFlow(child)) return false;
        const item = getComputedStyle(el), style = sizing(el);
        return item.display === 'block' && !positioned(item) && definite(style?.get('width')) && stableLimit(style, 'width') &&
            style.get('height').value === 'auto' && item.maxHeight === 'none' && item.aspectRatio === 'auto' &&
            item.flexBasis === 'auto' && item.flexGrow === '0';
    }
    // Missing siblings can resize a whole label and its scrim together, moving
    // ink across a gradient. Require block order at every actual branch point.
    const sharedSize = once(el => {
        const parent = parentOf(el);
        if (!parent) return false;
        const held = pictured.get(parent);
        if (held?.size) {
            const s = getComputedStyle(parent), width = sizing(parent)?.get('width');
            if (s.cssFloat !== 'none' || positioned(s) || s.columnCount !== 'auto' || s.columnWidth !== 'auto' ||
                width?.value !== 'auto' && !definite(width) || s.display !== 'block' && !sameColumnItem(el, parent, s, held)) return true;
            // trackPicture visits the photos in document order.
            const first = held.keys().next().value;
            if (first !== el && !(Node.prototype.compareDocumentPosition.call(el, first) & Node.DOCUMENT_POSITION_FOLLOWING)) return true;
        }
        return sharedSize(parent);
    });
    const straightFlow = once(el => {
        const s = getComputedStyle(el), style = sizing(el), width = style?.get('width');
        return inFlow(el) && s.cssFloat === 'none' && !(parseFloat(s.marginLeft) < 0 || parseFloat(s.marginRight) < 0) &&
            (width?.value === 'auto' || definite(width)) && stableLimit(style, 'width') && !contained(el) &&
            s.columnCount === 'auto' && s.columnWidth === 'auto' && s.contentVisibility === 'visible' &&
            s.perspective === 'none' && s.transformStyle === 'flat' && s.backgroundImage === 'none' &&
            s.backgroundAttachment === 'scroll' && fragmentsOf(el).length === 1 && !Element.prototype.getAnimations.call(el).length;
    });
    // The clip must belong to a block around the missing file, not to the
    // replaced element itself. No positioned descendant may escape that clip.
    function clippedPicture(el) {
        const outer = getComputedStyle(el);
        if (matches(el, photos) || !/^(?:hidden|clip)$/.test(outer.overflowY) || !clips(outer, 'Y')) return false;
        for (;;) {
            const s = getComputedStyle(el), held = pictured.get(el);
            if (s.display !== 'block' || s.position !== 'static' || !straightFlow(el) || s.filter !== 'none' ||
                s.boxShadow !== 'none' || s.outlineStyle !== 'none' || s.webkitBoxReflect !== 'none') return false;
            if (!held.size) return tagOf(el) === 'img';
            if (childrenOf(el).length !== 1) return false;
            el = held.keys().next().value;
        }
    }
    // A single earlier block may change height, translating a whole card.
    // Prove its width through to the root and its height independently: fixed
    // or a share of a width-sized CSS aspect box, never a file's fallback ratio.
    const belowClippedPicture = once(base => {
        const height = sizing(base)?.get('height');
        if (!definite(height)) return false;
        const ratioBox = height.unit === 'percent' && parentOf(base);
        let earlier = false;
        for (let at = base; at; at = parentOf(at)) {
            if (!straightFlow(at)) return false;
            const s = getComputedStyle(at), style = sizing(at), min = style.get('min-height');
            if (s.maxHeight !== 'none' || min.value !== 'auto' && min.unit !== 'px') return false;
            if (at === base) {
                if (s.position !== 'relative' || !/^(?:block|flex)$/.test(s.display)) return false;
            } else if (style.get('height').value !== 'auto' ||
                !/^(?:block|list-item|grid)$/.test(s.display) && !(earlier && s.display === 'flex')) return false;
            if (at === ratioBox ? !definite(style.get('width')) || !/^\d/.test(s.aspectRatio) : s.aspectRatio !== 'auto') return false;
            const held = pictured.get(at);
            if (!held?.size) continue;
            if (held.size !== 1) return false;
            const [first, reach] = held.entries().next().value;
            if (reach) return false;
            if (earlier) continue;
            if (at === ratioBox || s.display !== 'block' || sharedSize(at) ||
                Node.prototype.compareDocumentPosition.call(first, base) !== Node.DOCUMENT_POSITION_FOLLOWING ||
                !clippedPicture(first)) return false;
            earlier = true;
        }
        return earlier;
    });
    function localScrim(box, el, s, line) {
        const other = box.el;
        if (!(other instanceof HTMLElement)) return false;
        const within = contains(other, el);
        const parent = within ? other : parentOf(other), base = within ? other : offsetParent(other);
        if (!base || !contains(parent, el) || !contains(base, parent) || pictured.has(base)) return false;
        if (within ? !box.extra || s.position !== 'relative'
            : s.position === 'absolute' ? parent !== base : !box.extra || s.position !== 'static') return false;
        const shared = sharedSize(base);
        if (shared && (live || box.extra || !loadedPhoto(other) || !still(s) || s.offsetPath !== 'none' ||
            s.backgroundAttachment !== 'scroll' || s.backgroundImage !== 'none' || s.opacity !== '1' || s.filter.includes('opacity(') ||
            !/^rgb\(/.test(s.backgroundColor) && !/^rgb\(/.test(getComputedStyle(base).backgroundColor) ||
            !covers(box.rect, line) || !covers(rectOf(base), line) || !belowClippedPicture(base))) return false;
        // The hit stack identifies a pseudo-element by its host. Prove that
        // the label's positive context isn't trapped beneath the decoration.
        let raised = false;
        for (let at = el; at !== parent; at = parentOf(at)) {
            if (anchor(at) === root || shared && !straightFlow(at)) return false;
            if (!box.extra) continue;
            const text = getComputedStyle(at);
            if (raised && (text.position !== 'static' || text.zIndex !== 'auto' || text.isolation !== 'auto' ||
                text.willChange !== 'auto' || text.transformStyle !== 'flat' || text.perspective !== 'none' ||
                !still(text) || contained(at))) return false;
            raised ||= text.position === 'relative' && text.display !== 'contents' && Number(text.zIndex) > 0;
        }
        if (!box.extra) return true;
        const paint = getComputedStyle(other, box.extra);
        return raised && (within || s.zIndex === 'auto') && paint.zIndex === 'auto' && paint.content === '""' &&
            still(paint) && !complexEffect(paint) && paint.borderImageSource === 'none' &&
            !fileImage(paint) && (paint.backgroundImage === 'none' || /^(?:linear|radial|conic)-gradient\(/.test(paint.backgroundImage));
    }
    // A separate picture or scrim invalidates the flat ancestor colour. A screenshot
    // can settle it only if the layer is below the ink at their actual intersection.
    function behindInk(box, el, line) {
        const other = box.el;
        if (box.ink || contains(el, other) || shadowOf(other) || matches(other, fields) ||
            matches(other, media) && !(tagOf(other) === 'img' && loadedPhoto(other))) return false;
        const reason = ancestorReason(other), s = getComputedStyle(other);
        // Opacity and pointwise colour adjustments on a layer below the ink
        // are in the screenshot. Never use that to excuse a missing layer.
        if (reason && (reason !== 'effect' || ancestorReason(parentOf(other)) || complexEffect(s, other) ||
            native(other, s) || !pointFilter.test(s.filter))) return false;
        if ((reason || box.extra) && (!localScrim(box, el, s, line) || Element.prototype.getAnimations.call(other).length)) return false;
        if (s.pointerEvents !== 'none') return beneath(box, line, el);
        // Include a pointer-transparent layer in hit testing without changing [style]
        // selectors. Absence from the resulting stack isn't evidence that it's below.
        const sheets = page('adoptedStyleSheets')(), sheet = new win.CSSStyleSheet();
        sheet.replaceSync(`${where(other)} {pointer-events:auto !important}`);
        sheets.push(sheet);
        try { return beneath(box, line, el); }
        finally { sheets.pop(); }
    }
    // One supplied foreground picture can leave a provably separate strip of
    // text above it. A Range alone doesn't prove there's a glyph in that strip.
    function abovePicture(box, node, el, line, layer) {
        const img = box.el, rgb = /^rgb\(\d+, \d+, \d+\)$/;
        if (!(img instanceof win.HTMLImageElement) || !loadedPhoto(img) || shadowOf(img) || ancestorReason(img) ||
            !covers(box.rect, rectOf(img)) || !rgb.test(getComputedStyle(el).color)) return;
        const label = common(line, rectOf(el)), crossing = common(label, box.rect);
        const strip = plain({x: label.x, y: label.y, width: label.width, height: crossing.top - label.top});
        // Use the entire rectangles, not the middle-of-line overlap heuristic.
        if (strip.height <= 0 || crossing.width <= 0 || crossing.height <= 0 ||
            boxes.some(b => b !== box && b.node !== node && intersects(b.rect, line) &&
                (b.extra || b.ink || !contains(b.el, el)))) return;
        for (const item of [img, el]) for (let at = item; at; at = parentOf(at)) {
            const s = getComputedStyle(at);
            if (!still(s) || s.offsetPath !== 'none' || s.perspective !== 'none' || s.transformStyle !== 'flat' ||
                s.visibility !== 'visible' || s.clip !== 'auto' || s.writingMode !== 'horizontal-tb' ||
                s.webkitBoxReflect !== 'none' || s.boxShadow !== 'none' || s.outlineStyle !== 'none' ||
                s.borderImageSource !== 'none' || s.textDecorationLine !== 'none' || s.textEmphasisStyle !== 'none' ||
                s.backgroundImage !== 'none' || s.backgroundBlendMode !== 'normal' || contained(at) ||
                (at === img ? !clips(s, 'X') || !clips(s, 'Y') : s.overflow !== 'visible') ||
                Element.prototype.getAnimations.call(at).length) return;
        }
        const src = img.currentSrc, bg = getComputedStyle(layer.backing).backgroundColor;
        function stable() {
            const now = boxOf(img), stack = stackAt(crossing);
            return img.isConnected && decoded(img) && img.currentSrc === src && fonts.status === 'loaded' &&
                covers(box.rect, now) && covers(now, box.rect) && stack[0] === img && stack.includes(el) &&
                stackAt(strip)[0] === el && getComputedStyle(layer.backing).backgroundColor === bg;
        }
        if (!stable()) return;
        const css = layer.background.length === 1 && rgb.test(bg) ? layer.background : undefined;
        return {fragment: {x: strip.x, y: strip.y, w: strip.width, h: strip.height}, css, stable};
    }
    // Only the isolated static capture can ask Chrome which face drew this
    // exact node. Keep its binding private and check it again after the query.
    const ligatures = samplePage.ligatures;
    if (ligatures) ligatures.probes.clear();
    function besideText(el, rect) {
        for (const direction of ['previousSibling', 'nextSibling']) {
            const next = own(Node, direction);
            let other = next(el);
            while (other?.nodeType === Node.TEXT_NODE && !/\S/.test(other.data)) other = next(other);
            if (other?.nodeType === Node.ELEMENT_NODE && nodesOf(other).length === 1) other = nodesOf(other)[0];
            if (other?.nodeType !== Node.TEXT_NODE || !wordy(other.data)) continue;
            const id = textId(parentOf(other), other);
            if (runs.some(r => r.id === id && !r.review && r.y < rect.bottom + scrollY && r.y + r.h > rect.top + scrollY))
                return true;
        }
        return false;
    }
    function probeIcon(node, el, rect, s) {
        const text = node.data;
        if (text.length < ligatures.min || text.length > ligatures.max || !/^[a-z]+(?:_[a-z]+)*$/.test(text) ||
            nodesOf(el).length !== 1 || !covers(screen, rect) || !covers(frame(el), rect) || extras(el).length ||
            clear(s.color) || s.textTransform !== 'none' || s.webkitTextSecurity !== 'none' || fonts.status !== 'loaded') return;
        const name = family => family.trim().replace(/^(['"])(.*)\1$/, '$2').toLowerCase();
        const family = name(s.fontFamily.split(',')[0]);
        if (!/\b(?:icons?|symbols?|font ?awesome|icomoon)\b/.test(family)) return;
        let face;
        for (const f of fonts) if (name(f.family) === family) {
            if (face || f.status !== 'loaded') return;
            face = f;
        }
        if (!face) return;
        const {font, fontFamily, fontFeatureSettings, fontVariantLigatures, color} = s;
        const hidden = () => !!closest(el, '[aria-hidden=true i]'), aria_hidden = hidden();
        function read(actual) {
            if (actual.toLowerCase() !== family || !node.isConnected || node.data !== text || parentOf(node) !== el ||
                nodesOf(el).length !== 1 || !visible(el) || hidden() !== aria_hidden || !fonts.has(face) ||
                fonts.status !== 'loaded' || face.status !== 'loaded' || s.fontFamily !== fontFamily || s.font !== font ||
                s.fontFeatureSettings !== fontFeatureSettings || s.fontVariantLigatures !== fontVariantLigatures ||
                s.textTransform !== 'none' || s.webkitTextSecurity !== 'none' || s.color !== color || s.webkitTextFillColor !== color)
                return null;
            const now = linesOf(node, el);
            if (now.length !== 1 || !covers(rect, now[0]) || !covers(now[0], rect)) return null;
            return {token_length: text.length, aria_hidden, beside: besideText(el, rect)};
        }
        ligatures.probes.set(runs.length, {node, read});
    }
    const ink = [];
    for (const {node, el, rect, lines, control, use, lexical, single, caption} of samples) {
        const id = textId(el, node);
        if (contrastOnly) contrastOnly.nodes.set(id, {node, el, text: node.data});
        const s = getComputedStyle(el), foreground = hex(s.color), text_px = parseFloat(s.fontSize), weight = Number(s.fontWeight);
        const readable = foreground && text_px > 0 && weight >= 1 && weight <= 1000 && !parseFloat(s.webkitTextStrokeWidth) &&
            s.fontSizeAdjust === 'none' && !s.fontVariationSettings.includes('"wght"');
        const styled = s.textShadow !== 'none' || s.webkitTextFillColor !== s.color;
        let reason, background, partial, needsDiff = styled, blocked = false;
        for (const line of lines) {
            if (!onscreen(line)) continue;
            const stack = stackOver(el, line), index = stack.indexOf(el);
            if (caption) sampleCaption(node, control, line, caption, stack[0]);
            // Even a containing box can be above the text if the text is sent back.
            if (index < 0 || stack.slice(0, index).some(other => contains(other, el) && painted(getComputedStyle(other)))) {
                reason = hidden(el, line) ? 'hidden' : 'covered';
                blocked = true;
                break;
            }
            const layer = readable && !styled ? paint(el, line) : {reason: 'style'};
            if (layer.reason) {
                reason ||= layer.reason;
                if (!pixels || !readable || !(styled || ['background', 'effect', 'surface'].includes(layer.reason))) {
                    blocked = true;
                    break;
                }
                needsDiff ||= layer.reason === 'effect';
            } else background = layer.background;
            // Test every intersecting box even when a gradient or effect already
            // ruled out a flat reading. Never hide a second run of overlapping ink.
            for (const b of boxes) {
                if (b.node === node || !intersects(b.rect, line) || !b.extra && !b.ink && contains(b.el, el) ||
                    !meets(b, line) || !b.extra && beneath(b, line, layer.backing)) continue;
                reason ||= b.extra ? 'generated' : 'overlap';
                if (!pixels || needsDiff || !behindInk(b, el, line)) {
                    // Only a single, otherwise flat, script-free run. Never crop
                    // a live state comparison or ignore a second obstacle.
                    if (pixels && !live && !contrastOnly && !needsDiff && lexical && lines.length === 1 &&
                        layer.background && !b.extra && !b.ink) partial = abovePicture(b, node, el, line, layer);
                    blocked = !partial;
                    break;
                }
            }
            if (blocked || !pixels) break;
        }
        if (reason) {
            unread.push([id, reason]);
            if (blocked) continue;
            const obstacle = ancestorReason(el);
            if (obstacle && obstacle !== 'effect') continue;
            needsDiff ||= obstacle === 'effect';
            for (let up = el; up; up = parentOf(up))
                if (getComputedStyle(up).backgroundClip.includes('text')) { blocked = true; break; }
            if (blocked || lines.some(line => line.width > 0 && line.height > 0 &&
                (!covers(screen, line) || !covers(frame(el), line) || omittedPicture(el, line)))) continue;
        }
        // Text that may be exempt, or that most people never see. A glyph may be a symbol if it comes from an icon font,
        // if its element has no letter or digit, or if it is a control's only letter. Punctuation beside words in the
        // same element belongs to them.
        const doubt = closest(el, 'noscript') ? 'noscript'
            : use === 'aria-disabled' || use === 'inactive' ? use
            : samplePage.iconFont(s) || (lexical ? control && single && labelParts.get(control) === 1
                : !Array.prototype.some.call(nodesOf(el), n => n.nodeType === Node.TEXT_NODE && wordy(n.data))) ? 'symbol'
            : use !== 'active' && closest(el, '[aria-hidden=true i]') ? 'decoration' : null;
        if (reason) {
            if (partial && doubt) continue;
            const fragments = partial ? [partial.fragment] : lines.filter(r => r.width > 0 && r.height > 0)
                .map(r => ({x: r.x, y: r.y, w: r.width, h: r.height}));
            pixelCandidates.push({id, where: where(el), fragments, foreground, text_px, weight, review: doubt, needs_fg_diff: needsDiff,
                ...partial && {partial: true, css_background: partial.css}});
            ink.push({node, el, lines, text: node.data, partial});
        } else {
            if (ligatures && doubt === 'symbol' && lines.length === 1) probeIcon(node, el, rect, s);
            runs.push({id, ...placed(rect), foreground, background, text_px, weight, ...doubt && {review: doubt}});
        }
    }
    let clip;
    if (ink.length) {
        if (contrastOnly) {
            // CDP clips in page coordinates. The mask reader indexes pixels relative to that clip.
            const x = Math.floor(interest.left), y = Math.floor(interest.top);
            clip = {x: scrollX + x, y: scrollY + y, width: Math.ceil(interest.right) - x,
                    height: Math.ceil(interest.bottom) - y, scale: 1};
            for (const candidate of pixelCandidates) for (const rect of candidate.fragments) {
                rect.x -= x;
                rect.y -= y;
            }
        }
        // Retain node identity only in the isolated world, until the screenshots.
        // Change glyph fill, not color: currentColor can paint the backdrop itself.
        const sheets = page('adoptedStyleSheets')(), sheet = new win.CSSStyleSheet();
        sheet.replaceSync(`${[...new Set(pixelCandidates.map(c => c.where))].join()} {transition:none !important}`);
        const style = sheet.cssRules[0].style, dpr = win.devicePixelRatio;
        const paintedFrame = () => new Promise(resolve => win.requestAnimationFrame(() => win.requestAnimationFrame(resolve)));
        const valid = ink.map(() => true);
        function checkFrame(fill, stable = valid) {
            if (innerWidth !== win.innerWidth || innerHeight !== win.innerHeight || scrollX !== win.scrollX ||
                scrollY !== win.scrollY || dpr !== win.devicePixelRatio || contrastOnly && !contrastOnly.stable()) return stable.fill(false);
            for (let i = 0; i < ink.length; i++) {
                if (!stable[i]) continue;
                const {node, el, lines, text} = ink[i], cand = pixelCandidates[i];
                const s = getComputedStyle(el), now = linesOf(node, el);
                stable[i] = node.isConnected && parentOf(node) === el && node.data === text && hex(s.color) === cand.foreground &&
                    parseFloat(s.fontSize) === cand.text_px && Number(s.fontWeight) === cand.weight &&
                    hex(s.webkitTextFillColor) === (fill ?? cand.foreground) && s.textShadow === 'none' && lines.length === now.length &&
                    lines.every((r, j) => covers(r, now[j]) && covers(now[j], r)) && (!ink[i].partial || ink[i].partial.stable());
            }
        }
        let previous, original;
        samplePage.ink = async (fill, verifyOriginal = false) => {
            if (fill) {
                if (previous) checkFrame(previous);
                else {
                    if (verifyOriginal) {
                        original = valid.slice();
                        checkFrame(null, original);
                    }
                    sheets.push(sheet);
                }
                style.setProperty('-webkit-text-fill-color', fill, 'important');
                style.setProperty('text-shadow', 'none', 'important');
                await paintedFrame();
                checkFrame(fill);
                previous = fill;
                return {active: valid.some(Boolean), direct: valid.some((ok, i) => ok && !pixelCandidates[i].needs_fg_diff)};
            }
            try {
                if (previous) checkFrame(previous);
            } finally {
                // Restore the original fill before re-enabling transitions.
                style.removeProperty('-webkit-text-fill-color');
                style.removeProperty('text-shadow');
                await paintedFrame();
                const index = sheets.indexOf(sheet);
                if (index >= 0) sheets.splice(index, 1);
                delete samplePage.ink;
                await paintedFrame();
            }
            // Without an earlier original, the caller can check one restored exposure.
            // Its stability affects only the optional stroke, not the preceding masks.
            if (verifyOriginal && !clip && valid.some(Boolean)) samplePage.ink = () => {
                delete samplePage.ink;
                checkFrame(null);
                return valid;
            };
            return {valid, dpr, width: clip?.width ?? innerWidth, height: clip?.height ?? innerHeight,
                ...!clip && {scroll_x: scrollX, scroll_y: scrollY, original}};
        };
    }
    if (contrastOnly) return {runs, unread, pixel_candidates: pixelCandidates, clip};
    if (fonts.status !== 'loaded' || Array.from(fonts).some(font => font.status === 'error')) gap('fonts');
    // Phone layout is an estimate. A zoom restriction needs a single, unambiguous declaration.
    const phone = {}, viewports = page('querySelectorAll')('meta[name=viewport i]');
    let knownZoom = viewports.length <= 1;
    for (const meta of viewports) {
        const content = (attribute(meta, 'content') || '').toLowerCase();
        for (const [, key, value] of content.matchAll(/(?:^|[\s,;])(width|initial-scale)\s*=\s*([^\s,;]+)/g)) phone[key] = value;
        if (!knownZoom || !/user-scalable|maximum-scale/.test(content)) continue;
        for (const token of content.split(/[,;]/)) {
            if (!/user-scalable|maximum-scale/.test(token)) continue;
            // Do not recover a number from a prefix, or a directive from a missing separator.
            const setting = token.trim().match(/^(user-scalable|maximum-scale)\s*=\s*(\S+)$/);
            if (!setting || setting[1] in phone) { knownZoom = false; break; }
            const [, key, value] = setting;
            const syntax = key === 'user-scalable' ? /^(?:yes|no|-?\d{1,5})$/ : /^\d{1,5}(?:\.\d{1,5})?$/;
            if (!syntax.test(value)) { knownZoom = false; break; }
            phone[key] = value;
        }
    }
    const userZoom = phone['user-scalable'], lang = (attribute(root, 'lang') || '').trim();
    const out = {runs, targets, unread, unseen, missing, concealed, overlaps, markup: first && captions ? markup() : [], page: {
        live, language: /^[a-z]{2,8}(?:-[a-z0-9]{1,8})*$/i.test(lang), lang_given: lang !== '',
        title: page('title')().trim() !== '',
        phone_px: phone.width || phone['initial-scale'] ? parseFloat(phone.width) || null : 'unset',
        zoom_locked: knownZoom ? userZoom === 'no' || Number(userZoom) === 0 || Number(phone['maximum-scale']) < 2 : null
    }};
    if (overlaps.length) out.searchInsets = searchInsets;
    if (ligatures?.probes.size) out.icon_candidates = [...ligatures.probes.keys()];
    if (pixels) out.pixel_candidates = pixelCandidates;
    return out;
}
samplePage.panels = new WeakMap();
samplePage.iconFont = s => /icon|symbol|font ?awesome|icomoon/i.test(s.fontFamily.split(',')[0]);
samplePage.singleLetter = /^[^\p{L}\p{N}]*\p{L}[^\p{L}\p{N}]*$/u;

// Shared by flat, pixel and glass readings. An enabled control can use the very same
// words as an inactive one. Descriptions and errors may explain how to enable it.
samplePage.contrastUse = (doc, parentOf, matches, attribute) => {
    const active = new Set(), inactive = new Set();
    const unavailable = el => matches(el, ':is(button,input,select,textarea):disabled,[aria-disabled=true i]');
    const labels = el => unavailable(el) ? inactive : active;
    const references = ['aria-labelledby', 'aria-describedby', 'aria-errormessage'];
    const owners = Document.prototype.querySelectorAll.call(doc, 'label,[aria-labelledby],[aria-describedby],[aria-errormessage]');
    for (const owner of owners) {
        const field = matches(owner, 'label') && owner.control;
        if (field) labels(field).add(owner);
        for (const key of references) {
            const ids = attribute(owner, key);
            if (!ids) continue;
            const used = key === 'aria-labelledby' ? labels(owner) : active;
            for (const id of ids.split(/\s+/)) {
                const target = id && Document.prototype.getElementById.call(doc, id);
                if (target) used.add(target);
            }
        }
    }
    return (el, control) => {
        // A link inside an inactive label is still a link. In the other direction,
        // a surrounding label doesn't make a nested disabled button operable.
        if (control && !unavailable(control)) return 'active';
        let linked = false;
        if (active.size || inactive.size) for (let up = el; up; up = parentOf(up)) {
            if (active.has(up)) return 'active';
            if (up === control) break;
            linked ||= inactive.has(up);
        }
        if (control) return matches(control, ':disabled') ? 'disabled' : 'aria-disabled';
        if (linked) return 'inactive';
    };
};
// Recognize only known stubs. A quoted "return false" isn't cancellation and expressions
// passed to a logger may have side effects. Never execute the action to classify it.
samplePage.scriptEffect = handler => {
    const inertStatement = /\s+|;|javascript\s*:|\/\*[\s\S]*?\*\/|\/\/[^\r\n]*|void\s*(?:\(\s*0\s*\)|0\b)|return[ \t]+true\b|(?:window\.)?(?:alert|console\.(?:log|warn|info|debug|error))\s*\((?:"(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*'|[\w$.,\s])*\)|(return[ \t]+false\b|event\.preventDefault\s*\(\s*\))/y;
    // URL schemes are case-insensitive; JavaScript identifiers are not.
    if (/^javascript\s*:/i.test(handler)) inertStatement.lastIndex = handler.indexOf(':') + 1;
    let effect = 'inert';
    while (inertStatement.lastIndex < handler.length) {
        const part = inertStatement.exec(handler);
        if (!part) return 'unknown';
        if (part[1]) effect = 'cancelled';
    }
    return effect;
};
// Data blocks (e.g. JSON) don't run, so their presence cannot excuse an unresolved template.
samplePage.scriptType = /^(?:module|(?:application|text)\/(?:x-)?(?:java|ecma)script|text\/(?:javascript1\.[0-5]|jscript|livescript))?$/i;
samplePage.countIds = (elements, counts = new Map()) => {
    for (const el of elements) {
        const id = Element.prototype.getAttribute.call(el, 'id');
        counts.set(id, (counts.get(id) || 0) + 1);
    }
    return counts;
};
