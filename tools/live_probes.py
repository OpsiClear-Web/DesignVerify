"""Standalone live browser probe scripts and async DOM/CDP/keyboard checks for livecheck."""
from __future__ import annotations

import asyncio
import base64
import json

import pixelcheck


_MAX_TAB_STOPS = 40
_MODAL_TAB_STOPS = 15

# Automatic probes must stay in the document that owns the isolated world.
# Keep hash/history updates observable and distinguish a cancelled navigation
# from a dead control. Remove the guard before authored steps or a real reload.
_GUARD_NAVIGATION_JS = """(() => {
    globalThis.__dvNavAttempts = 0;
    globalThis.__dvGuardNavigation = event => {
        if (!event.destination.sameDocument && !event.defaultPrevented) {
            globalThis.__dvNavAttempts++;
            event.preventDefault();
        }
    };
    navigation.addEventListener('navigate', globalThis.__dvGuardNavigation, true);
})()"""

_UNGUARD_NAVIGATION_JS = """(() => {
    navigation.removeEventListener('navigate', globalThis.__dvGuardNavigation, true);
    delete globalThis.__dvGuardNavigation;
    delete globalThis.__dvNavAttempts;
})()"""

_URL_STATE_JS = "[location.href, globalThis.__dvNavAttempts]"


# Layout can start a font or responsive image request. Let that layout paint,
# then check the request tracker again. A hung font must not block every view.
_PAINT_JS = """(async () => {
    // Allow two complete rendering cycles, even on arrival between frames.
    await new Promise(r => requestAnimationFrame(() => requestAnimationFrame(() => requestAnimationFrame(r))));
    if (document.fonts?.status === 'loading') {
        await Promise.race([document.fonts.ready, new Promise(r => setTimeout(r, 500))]);
    }
    return true;
})()"""


# Only for entry to a live state, not each scroll, resize or theme. Compare
# successive *renderings*: a same-length replacement or a CSS reveal matters,
# a data counter, hidden timer or decorative spinner need not. No text, URLs,
# element handles or field values leave the document.
_RENDER_READY_JS = r"""async ({budget, explicit}) => {
    const end = performance.now() + budget;
    const visible = {checkVisibilityCSS: true, checkOpacity: true, contentVisibilityAuto: true};
    const privateText = 'textarea,input,select,script,style,template,noscript,[contenteditable],' +
        '[role=textbox i],[role=searchbox i],[role=combobox i],[role=spinbutton i]';
    const attrs = ['role','aria-label','aria-labelledby','aria-expanded','aria-pressed','aria-checked',
        'aria-selected','aria-current','aria-invalid','aria-disabled','aria-hidden','aria-busy'];
    const controls = 'button,a[href],input,select,textarea,summary,details,dialog,img,video,canvas,progress,' +
        '[popover],[tabindex],[contenteditable],[role]:not([role=none i],[role=presentation i],[aria-hidden=true i]),' +
        '[aria-label],[aria-labelledby],[aria-expanded],[aria-pressed],[aria-checked],[aria-selected],[aria-busy]';
    const previous = [];
    let quietSince = performance.now();
    while (performance.now() < end) {
        const now = performance.now();
        let used = 0, visited = 0, content = false, busy = false;
        const see = signal => {
            if (previous[used] !== signal) {
                previous[used] = signal;
                quietSince = now;
            }
            used++;
        };
        see(location.href);
        see(document.title);
        see(document.documentElement.lang);
        const roots = [document.body || document.documentElement];
        const painted = new Set();
        for (const root of roots) {
            const walk = document.createTreeWalker(root, NodeFilter.SHOW_ELEMENT | NodeFilter.SHOW_TEXT);
            for (let node = root; node; node = walk.nextNode()) {
                if (++visited % 256 === 0 && performance.now() >= end) return false;
                const text = node.nodeType === Node.TEXT_NODE;
                const el = text ? node.parentElement || node.parentNode.host : node;
                if (text) {
                    if (document.designMode === 'on' || el.closest(privateText) || !/\S/.test(node.data)) continue;
                } else {
                    if (node.shadowRoot) roots.push(node.shadowRoot);
                    if (node.nodeType !== Node.ELEMENT_NODE || !el.matches(controls)) continue;
                }
                if (!el.checkVisibility(visible)) continue;
                see(el);
                if (text) {
                    see(node.data);
                } else {
                    for (const key of attrs) see(el.getAttribute(key));
                    see(el.matches(':disabled')); see(el.matches(':checked')); see(el.matches('[open],:popover-open'));
                    if (el.localName === 'img') see(el.currentSrc);
                    if (el.matches('[aria-busy=true i],progress:not([value]),[role=progressbar i]')) busy = true;
                }
                content = true;
                // Ancestors can fade or repaint without a mutation on the text itself.
                for (let p = el; p && !painted.has(p); p = p.assignedSlot || p.parentElement || p.getRootNode().host) {
                    painted.add(p);
                    see(p.inert); see(p.getAttribute('aria-hidden'));
                    const style = getComputedStyle(p), r = p.getBoundingClientRect();
                    see(Math.round(r.x)); see(Math.round(r.y)); see(Math.round(r.width)); see(Math.round(r.height));
                    see(style.opacity); see(style.color); see(style.backgroundColor); see(style.backgroundImage);
                }
            }
        }
        if (used !== previous.length) {
            previous.length = used;
            quietSince = now;
        }
        // An explicit target can intentionally describe a loading state. A busy
        // indicator alone neither proves nor disproves that rendering finished.
        const quiet = explicit ? 80 : busy ? 1000 : 450;
        const emptyShell = !content && document.scripts.length && !explicit;
        if (!emptyShell && now - quietSince >= quiet && document.readyState !== 'loading' && document.fonts.status !== 'loading')
            return true;
        await new Promise(done => setTimeout(() => requestAnimationFrame(done), 60));
    }
    return false;
}"""


async def _settle(page, evaluate=None, *, capture):
    await capture.wait_document()
    await capture.wait_inputs()
    while not capture.paint_blocked():
        if evaluate is None:
            # Unlike a direct evaluation, this survives a key-triggered navigation.
            ready = await page.wait_for_function(_PAINT_JS)
            await ready.dispose()
        else:
            await evaluate(_PAINT_JS)
        await capture.wait_document()
        if not await capture.wait_inputs():
            break


_SEL_OF_JS = """const selOf = el => {
        const parts = [];
        for (let cur = el; cur && cur.parentElement; cur = cur.parentElement) {
            parts.unshift(':nth-child(' + (Array.prototype.indexOf.call(cur.parentElement.children, cur) + 1) + ')');
        }
        return 'html > ' + parts.join(' > ');
    };"""


def _js_with_sel(code: str) -> str:
    return code.replace("/*SEL_OF*/", _SEL_OF_JS)


_ACTIVE_JS = _js_with_sel("""(() => {
    /*SEL_OF*/
    const el = document.activeElement;
    if (!el || el === document.body || el === document.documentElement) return null;
    const sel = selOf(el);
    const r = el.getBoundingClientRect();
    const s = getComputedStyle(el);
    let obscured = false;
    if (r.width > 0 && r.height > 0 && r.bottom > 0 && r.top < innerHeight && r.right > 0 && r.left < innerWidth) {
        const cx = Math.max(1, Math.min(innerWidth - 1, r.left + r.width / 2));
        const cy = Math.max(1, Math.min(innerHeight - 1, r.top + r.height / 2));
        const top = document.elementFromPoint(cx, cy);
        if (top && top !== el && !el.contains(top)) {
            for (let up = top; up && up !== document.documentElement; up = up.parentElement) {
                const pos = getComputedStyle(up).position;
                if ((pos === 'fixed' || pos === 'sticky') && !up.contains(el)) {
                    obscured = true;
                    break;
                }
            }
        }
    }
    const styleSig = [
        s.outlineStyle, s.outlineWidth, s.outlineColor, s.outlineOffset,
        s.boxShadow, s.borderTopColor, s.borderRightColor, s.borderBottomColor, s.borderLeftColor,
        s.borderTopWidth, s.backgroundColor, s.color
    ].join('|');
    const inModal = !!el.closest('dialog[open], [role="dialog"][aria-modal="true"]');
    return {
        sel, tag: el.localName, inModal, obscured, styleSig,
        rect: {x: r.x, y: r.y, w: r.width, h: r.height},
        label: (el.innerText || el.getAttribute('aria-label') || el.value || '').trim().slice(0, 40)
    };
})()""")

_STEP_TARGET_JS = _js_with_sel("""selector => {
    /*SEL_OF*/
    const el = selector === null ? document.activeElement : document.querySelector(selector);
    if (!el || el === document.body || el === document.documentElement) return null;
    if (selector === null) {
        globalThis.__dvPrevEl = el;
    } else {
        // Observe native click focus before the handler can remove the control.
        // Calling focus() ourselves could run a second, unsolicited action.
        globalThis.__dvPrevEl = null;
        window.addEventListener('click', () => {
            if (document.activeElement === el) globalThis.__dvPrevEl = el;
        }, {capture: true, once: true});
    }
    return {sel: selOf(el), tab: el.getAttribute('role') === 'tab',
        button: el.matches('button,[role=button]') && !el.closest('form')};
}""")


# Compare what changed, not the step label or DOM size. Keep visible words
# and route details in the isolated world. Never read editable field values.
_STEP_EFFECT_JS = r"""async before => {
    const previous = globalThis.__dvBeforeStep;
    const counts = previous?.counts || new Map();
    const add = signal => {
        const key = JSON.stringify(signal), count = (counts.get(key) || 0) + (before ? -1 : 1);
        if (count) counts.set(key, count);
        else counts.delete(key);
    };
    const visible = {checkVisibilityCSS: true, checkOpacity: true, contentVisibilityAuto: true};
    const privateText = 'textarea,input,select,script,style,template,noscript,[contenteditable],' +
        '[role=textbox i],[role=searchbox i],[role=combobox i],[role=spinbutton i]';
    const walker = document.createTreeWalker(document.body || document.documentElement, NodeFilter.SHOW_TEXT);
    const range = document.createRange();
    if (document.designMode !== 'on') for (let node; (node = walker.nextNode());) {
        const el = node.parentElement;
        if (!el || el.closest(privateText) || !el.checkVisibility(visible)) continue;
        const words = node.data.replace(/\s+/g, ' ').trim();
        if (!words) continue;
        range.selectNodeContents(node);
        const box = range.getBoundingClientRect();
        if (box.width && box.height) add(['text', el.id, words]);
    }
    const attrs = ['aria-expanded', 'aria-pressed', 'aria-checked', 'aria-selected', 'aria-current',
                   'aria-invalid', 'aria-disabled', 'aria-hidden', 'aria-busy'];
    const controls = 'button,a[href],input,select,textarea,details,dialog,img,[popover],[role],' +
        attrs.map(key => `[${key}]`).join(',');
    for (const el of document.querySelectorAll(controls)) {
        if (!el.checkVisibility(visible)) continue;
        if (el.localName === 'img') add(['picture', el.currentSrc, el.naturalWidth > 0]);
        add(['state', el.localName, el.id, el.getAttribute('role'), el.matches(':disabled'),
             el.matches(':checked'), el.matches('[open],:popover-open'), !!el.closest('[inert]'),
             ...attrs.map(key => el.getAttribute(key))]);
    }
    if (before) {
        globalThis.__dvBeforeStep = {counts, url: location.href, path: location.pathname};
        return;
    }
    delete globalThis.__dvBeforeStep;
    const route = previous?.url === location.href ? null :
        [previous?.path === location.pathname ? null : location.pathname, location.search, location.hash];
    const data = JSON.stringify(['step/v1', route, [...counts].sort(([a], [b]) => a < b ? -1 : 1)]);
    const digest = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(data));
    return {outcome: Array.from(new Uint8Array(digest), b => b.toString(16).padStart(2, '0')).join(''),
            changed: !!route || !!counts.size};
}"""


_FOCUSABLE_LIST_JS = _js_with_sel("""(() => {
    /*SEL_OF*/
    const q = 'a[href],button,input:not([type=hidden]),select,textarea,summary,[tabindex]:not([tabindex="-1"]),[role=button],[role=link]';
    const out = [];
    for (const el of document.querySelectorAll(q)) {
        if (el.matches(':disabled') || el.closest('[inert],[aria-hidden="true"]')) continue;
        const s = getComputedStyle(el);
        if (s.display === 'none' || s.visibility === 'hidden' || s.opacity === '0') continue;
        const r = el.getBoundingClientRect();
        if (r.width <= 1 || r.height <= 1) continue;
        if (el.tabIndex < 0) continue;
        out.push(selOf(el));
    }
    return out;
})()""")

_UNFOCUSED_SIG_JS = """sel => {
    const el = document.querySelector(sel);
    if (!el) return null;
    const s = getComputedStyle(el);
    return [
        s.outlineStyle, s.outlineWidth, s.outlineColor, s.outlineOffset,
        s.boxShadow, s.borderTopColor, s.borderRightColor, s.borderBottomColor, s.borderLeftColor,
        s.borderTopWidth, s.backgroundColor, s.color
    ].join('|');
}"""

_OPEN_MODAL_JS = _js_with_sel("""(() => {
    /*SEL_OF*/
    const dialogs = [...document.querySelectorAll('dialog[open], [role="dialog"][aria-modal="true"]')];
    for (const d of dialogs) {
        const s = getComputedStyle(d), r = d.getBoundingClientRect();
        if (s.display !== 'none' && s.visibility !== 'hidden' && r.width > 0 && r.height > 0) {
            return selOf(d);
        }
    }
    return null;
})()""")


async def _probe_forced_colors(send, evaluate, *, capture):
    """Emulate forced-colors: active and flag forced-color-adjust: none or borderless controls."""
    findings = []
    await send("Emulation.setEmulatedMedia", {"features": [{"name": "forced-colors", "value": "active"}]})
    try:
        await _settle(capture.page, evaluate, capture=capture)
        hits = await evaluate(_js_with_sel("""(() => {
            const overrides = [], borderless = [];
            /*SEL_OF*/
            for (const el of document.querySelectorAll('body *')) {
                const s = getComputedStyle(el);
                if (s.display === 'none' || s.visibility === 'hidden') continue;
                const r = el.getBoundingClientRect();
                if (r.width <= 1 || r.height <= 1) continue;
                if (s.forcedColorAdjust === 'none') {
                    if (overrides.length < 30) overrides.push(selOf(el));
                } else if (el.matches('button,[role=button]') && !el.matches(':disabled')) {
                    const hasBorder = ['Top', 'Right', 'Bottom', 'Left'].some(side => parseFloat(s[`border${side}Width`]) > 0 && s[`border${side}Style`] !== 'none');
                    const hasOutline = s.outlineStyle !== 'none' && parseFloat(s.outlineWidth) > 0;
                    if (!hasBorder && !hasOutline && borderless.length < 30) borderless.push(selOf(el));
                }
                if (overrides.length >= 30 && borderless.length >= 30) break;
            }
            return {overrides, borderless};
        })()"""))
    finally:
        await send("Emulation.setEmulatedMedia", {"features": []})
    overrides = hits["overrides"]
    borderless = hits["borderless"]
    if overrides:
        findings.append({
            "status": "REVIEW",
            "rule": "color-forced-colors",
            "audit": "forced-colors-boundary",
            "where": overrides[0],
            "places": overrides,
            "observed": f"forced-color-adjust: none on {len(overrides)} element(s) under active forced colours",
            "expected": "elements respect system forced-colour overrides unless essential",
            "next": "Remove forced-color-adjust: none unless custom canvas/colour semantics require it.",
        })
    if borderless:
        findings.append({
            "status": "REVIEW",
            "rule": "color-forced-colors",
            "audit": "forced-colors-boundary",
            "where": borderless[0],
            "places": borderless,
            "observed": f"borderless control without border or outline on {len(borderless)} button(s) under active forced colours",
            "expected": "every operable control keeps a visible border or outline under forced colours",
            "next": "Add a border (for example 1px solid transparent) or an explicit outline in @media (forced-colors: active).",
        })
    return findings


async def _probe_layout_shift(evaluate):
    """Measure unexpected post-paint cumulative layout shift (CLS) without recent user input."""
    res = await evaluate(_js_with_sel("""(async () => {
        /*SEL_OF*/
        if (typeof PerformanceObserver !== 'function') return {cls: 0, sources: []};
        let cls = 0;
        const sources = [];
        try {
            const obs = new PerformanceObserver(list => {
                for (const e of list.getEntries()) {
                    if (e.hadRecentInput) continue;
                    cls += e.value || 0;
                    for (const src of (e.sources || [])) {
                        const n = src.node;
                        if (n && n.nodeType === 1 && sources.length < 10) {
                            sources.push(selOf(n));
                        }
                    }
                }
            });
            obs.observe({type: 'layout-shift', buffered: true});
            await new Promise(r => setTimeout(r, 100));
            const extra = obs.takeRecords ? obs.takeRecords() : [];
            for (const e of extra) if (!e.hadRecentInput) cls += e.value || 0;
            obs.disconnect();
        } catch (err) {}
        return {cls: Number(cls.toFixed(4)), sources};
    })()"""))
    cls = float((res or {}).get("cls") or 0.0)
    sources = (res or {}).get("sources") or ["document"]
    if cls > 0.1:
        return [{
            "status": "FAIL",
            "rule": "time-layout-shift",
            "audit": "layout-shift-live",
            "where": sources[0],
            "places": sources,
            "cls": cls,
            "observed": f"cumulative layout shift (CLS) {cls:.3f} without user input (limit 0.1)",
            "expected": "CLS <= 0.1 without recent user input",
            "next": "Reserve explicit width/height for images, embeds and banners, and match fallback font metrics.",
        }]
    if cls > 0.02:
        return [{
            "status": "REVIEW",
            "rule": "time-layout-shift",
            "audit": "layout-shift-live",
            "where": sources[0],
            "places": sources,
            "cls": cls,
            "observed": f"minor cumulative layout shift (CLS) {cls:.3f} without user input",
            "expected": "CLS <= 0.1 without recent user input (ideally 0)",
            "next": "Confirm whether the shift displaces controls or reading lines during load.",
        }]
    return []


async def _probe_reduced_motion(send, evaluate, *, capture):
    """Emulate prefers-reduced-motion: reduce and flag running long/infinite animations."""
    await send("Emulation.setEmulatedMedia", {"features": [{"name": "prefers-reduced-motion", "value": "reduce"}]})
    try:
        await _settle(capture.page, evaluate, capture=capture)
        hits = await evaluate(_js_with_sel("""(() => {
            /*SEL_OF*/
            const out = [];
            if (typeof document.getAnimations !== 'function') return out;
            for (const anim of document.getAnimations()) {
                if (anim.playState !== 'running') continue;
                const timing = anim.effect && anim.effect.getComputedTiming ? anim.effect.getComputedTiming() : {};
                const dur = Number(timing.duration || 0);
                const iter = timing.iterations;
                if (iter === Infinity || dur > 200) {
                    const target = anim.effect && anim.effect.target;
                    if (target && target.nodeType === 1) {
                        out.push(selOf(target));
                    } else {
                        out.push('document');
                    }
                    if (out.length >= 20) break;
                }
            }
            for (const el of document.querySelectorAll('body *')) {
                if (out.length >= 20) break;
                const s = getComputedStyle(el);
                const tl = s.animationTimeline || '';
                if (tl && tl !== 'auto' && tl !== 'none' && s.animationName !== 'none') {
                    const sel = selOf(el);
                    if (!out.includes(sel)) out.push(sel);
                }
            }
            return out;
        })()"""))
    finally:
        await send("Emulation.setEmulatedMedia", {"features": []})
    if not hits:
        return []
    return [{
        "status": "FAIL",
        "rule": "time-motion",
        "audit": "motion-not-reduced",
        "where": hits[0],
        "places": hits,
        "observed": f"{len(hits)} animation(s) kept running (>200 ms or infinite) under prefers-reduced-motion: reduce",
        "expected": "non-essential animations stop or shorten under prefers-reduced-motion: reduce",
        "next": "Wrap non-essential motion in @media (prefers-reduced-motion: no-preference) or disable it under reduce.",
    }]


async def _probe_reduced_transparency(send, evaluate, *, capture):
    """Emulate prefers-reduced-transparency: reduce and flag surviving backdrop-filter layers."""
    await send("Emulation.setEmulatedMedia", {"features": [{"name": "prefers-reduced-transparency", "value": "reduce"}]})
    try:
        await _settle(capture.page, evaluate, capture=capture)
        hits = await evaluate(_js_with_sel("""(() => {
            /*SEL_OF*/
            const out = [];
            for (const el of document.querySelectorAll('body *')) {
                const s = getComputedStyle(el);
                if (s.display === 'none' || s.visibility === 'hidden') continue;
                const bf = s.backdropFilter || s.webkitBackdropFilter || 'none';
                if (bf !== 'none' && (el.textContent || '').trim()) {
                    const r = el.getBoundingClientRect();
                    if (r.width > 1 && r.height > 1) {
                        out.push(selOf(el));
                        if (out.length >= 20) break;
                    }
                }
            }
            return out;
        })()"""))
    finally:
        await send("Emulation.setEmulatedMedia", {"features": []})
    if not hits:
        return []
    return [{
        "status": "REVIEW",
        "rule": "depth-effects",
        "audit": "unbacked-transparency",
        "where": hits[0],
        "places": hits,
        "observed": f"backdrop-filter remained active on {len(hits)} element(s) under prefers-reduced-transparency: reduce",
        "expected": "translucent layers fall back to solid fills when users ask for reduced transparency",
        "next": "Provide a solid background and backdrop-filter: none inside @media (prefers-reduced-transparency: reduce).",
    }]


async def _probe_input_preservation(page, evaluate, sampled):
    """Test whether submitting an incomplete local form wipes valid user input."""
    probe = await evaluate("""(() => {
        const forms = Array.from(document.querySelectorAll('form'));
        for (const form of forms) {
            const s = getComputedStyle(form);
            if (s.display === 'none' || s.visibility === 'hidden') continue;
            const fields = Array.from(form.querySelectorAll('input[type="text"],input[type="email"],input[type="search"],input:not([type])'))
                .filter(el => !el.matches(':disabled') && !el.readOnly && getComputedStyle(el).display !== 'none' && getComputedStyle(el).visibility !== 'hidden');
            const req = fields.find(el => el.required && !(el.value || '').trim());
            const keep = fields.find(el => el !== req && !(el.value || '').trim());
            if (!req || !keep) continue;
            keep.setAttribute('data-dv-preserve-probe', '1');
            return { formPresent: true, sel: '[data-dv-preserve-probe="1"]' };
        }
        return null;
    })()""")
    if not probe:
        return []
    sel = probe["sel"]
    try:
        await page.locator(sel).first.fill("dv-preserve-probe", timeout=3_000)
        await evaluate("""(() => {
            const el = document.querySelector('[data-dv-preserve-probe="1"]');
            const form = el && el.form;
            if (!form) return;
            try {
                if (typeof form.requestSubmit === 'function') form.requestSubmit();
                else form.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }));
            } catch (e) {}
        })()""")
        await page.wait_for_timeout(120)
        after_val = await evaluate("""(() => {
            const el = document.querySelector('[data-dv-preserve-probe="1"]');
            return el ? el.value : null;
        })()""")
        if after_val is None:
            return []
        sampled.add("state-input-preservation")
        if after_val != "dv-preserve-probe":
            return [{
                "status": "FAIL",
                "rule": "state-input-preservation",
                "audit": "input-wiped-on-error",
                "where": sel,
                "observed": f"submitting an incomplete form cleared a valid field (expected 'dv-preserve-probe', got {after_val!r})",
                "expected": "valid form entries survive validation or submission errors",
                "next": "Keep entered field values intact when showing inline errors or retrying submission.",
            }]
        return []
    except Exception:
        return []
    finally:
        try:
            await evaluate("""(() => {
                const el = document.querySelector('[data-dv-preserve-probe="1"]');
                if (el) { el.value = ''; el.removeAttribute('data-dv-preserve-probe'); }
            })()""")
        except Exception:
            pass


async def _probe_character_shortcuts(page, evaluate, sampled):
    """Flag bare single-character shortcuts active outside text fields without a visible remap/disable cue."""
    has_remap_cue = await evaluate("""(() => {
        const text = (document.body && document.body.innerText || '').slice(0, 8000);
        return /\\b(remap|disable\\s+shortcuts|keyboard\\s+shortcuts?\\s+off|turn\\s+off\\s+shortcuts)\\b/i.test(text);
    })()""")
    if has_remap_cue:
        return []
    await evaluate("document.activeElement && document.activeElement !== document.body && document.activeElement.blur();")
    before = await evaluate("""(() => ({
        url: [location.href, globalThis.__dvNavAttempts],
        dom: (document.body ? document.body.innerHTML.length : 0) + ':' + document.querySelectorAll('*').length,
        modal: !!document.querySelector('dialog[open],[role="dialog"][aria-modal="true"]'),
    }))()""")
    triggered = []
    for key in ("j", "k", "?"):
        in_input = await evaluate("""(() => {
            const el = document.activeElement;
            if (!el) return false;
            return /^(INPUT|TEXTAREA|SELECT)$/.test(el.tagName) || el.isContentEditable;
        })()""")
        if in_input:
            break
        try:
            await page.keyboard.press(key)
            await page.wait_for_timeout(60)
        except Exception:
            continue
        after = await evaluate("""(() => ({
            url: [location.href, globalThis.__dvNavAttempts],
            dom: (document.body ? document.body.innerHTML.length : 0) + ':' + document.querySelectorAll('*').length,
            modal: !!document.querySelector('dialog[open],[role="dialog"][aria-modal="true"]'),
        }))()""")
        sampled.add("state-character-shortcuts")
        if after != before:
            triggered.append(key)
            if key == "?" and after["modal"]:
                try:
                    await page.keyboard.press("Escape")
                    await page.wait_for_timeout(60)
                except Exception:
                    pass
            before = after
    if not triggered:
        return []
    return [{
        "status": "REVIEW",
        "rule": "state-character-shortcuts",
        "audit": "bare-character-shortcut",
        "where": "document",
        "observed": f"bare character key(s) {', '.join(repr(k) for k in triggered)} changed page state outside any input",
        "expected": "single-character shortcuts can be turned off, remapped with a modifier, or act only when the component is focused",
        "next": "Require a modifier key (Ctrl/Alt/Meta), limit to focused components, or offer a way to disable or remap shortcuts.",
    }]


async def _probe_dead_controls(evaluate):
    """Flag enabled empty-hash / javascript: links that appear interactive."""
    hits = await evaluate(_js_with_sel("""(() => {
        /*SEL_OF*/
        const out = [];
        for (const a of document.querySelectorAll('a[href]')) {
            if (a.closest('[inert],[aria-hidden="true"]')) continue;
            const s = getComputedStyle(a);
            if (s.display === 'none' || s.visibility === 'hidden') continue;
            const r = a.getBoundingClientRect();
            if (r.width <= 1 || r.height <= 1) continue;
            const raw = (a.getAttribute('href') || '').trim();
            if (raw === '#' || /^javascript\\s*:/i.test(raw)) {
                out.push(selOf(a));
                if (out.length >= 20) break;
            }
        }
        return out;
    })()"""))
    if not hits:
        return []
    return [{
        "status": "REVIEW",
        "rule": "state-dead-controls",
        "audit": "dead-control-live",
        "where": hits[0],
        "places": hits,
        "observed": f"{len(hits)} link(s) use '#' or javascript: placeholders",
        "expected": "enabled links navigate to a real destination or use a <button> wired to real state",
        "next": "Confirm each placeholder link performs a real action, or replace it with a real route or button.",
    }]


async def _probe_modal_focus(page, evaluate, modal_sel):
    """Verify Tab/Shift+Tab cycles remain inside an open modal dialog and Escape dismisses non-alert dialogs."""
    findings = []
    escaped = None
    escaped_dir = "Tab"
    sel_json = json.dumps(modal_sel)
    is_inside_js = f"""(() => {{
        const modal = document.querySelector({sel_json});
        const active = document.activeElement;
        if (!modal || !active) return true;
        return modal.contains(active);
    }})()"""
    for _ in range(_MODAL_TAB_STOPS):
        await page.keyboard.press("Tab")
        await evaluate("new Promise(r => requestAnimationFrame(r))")
        if not await evaluate(is_inside_js):
            active = await evaluate(_ACTIVE_JS)
            escaped = active["sel"] if active else modal_sel
            break
    if not escaped:
        for _ in range(3):
            await page.keyboard.press("Shift+Tab")
            await evaluate("new Promise(r => requestAnimationFrame(r))")
            if not await evaluate(is_inside_js):
                active = await evaluate(_ACTIVE_JS)
                escaped = active["sel"] if active else modal_sel
                escaped_dir = "Shift+Tab"
                break
    if escaped:
        findings.append({
            "status": "FAIL",
            "rule": "state-modal-focus",
            "audit": "modal-focus-escape",
            "where": escaped,
            "observed": f"{escaped_dir} moved keyboard focus outside the open modal dialog",
            "expected": "focus wraps inside the open modal while the background is inert",
            "next": "Make the background inert or trap Tab/Shift+Tab inside the open modal.",
        })
    is_alert_dialog = await evaluate(f"""(() => {{
        const modal = document.querySelector({sel_json});
        return !!(modal && (modal.getAttribute('role') || '').toLowerCase() === 'alertdialog');
    }})()""")
    if not is_alert_dialog:
        try:
            await page.keyboard.press("Escape")
            await page.wait_for_timeout(80)
            still_open = await evaluate(f"""(() => {{
                const modal = document.querySelector({sel_json});
                if (!modal || !modal.isConnected) return false;
                if (modal.tagName === 'DIALOG' && !modal.open) return false;
                const s = getComputedStyle(modal);
                const r = modal.getBoundingClientRect();
                return s.display !== 'none' && s.visibility !== 'hidden' && r.width > 0 && r.height > 0;
            }})()""")
        except Exception:
            still_open = False
        if still_open:
            findings.append({
                "status": "REVIEW",
                "rule": "state-modal-focus",
                "audit": "modal-no-escape",
                "where": modal_sel,
                "observed": "pressing Escape did not close the open modal dialog",
                "expected": "non-critical modal dialogs can be dismissed with Escape",
                "next": "Bind Escape to close the dialog (native <dialog>.showModal() handles this automatically) unless dismissal must be blocked.",
            })
    return findings


# Keep the actual controls and text nodes in the isolated world. A selector can
# still resolve after an event handler replaces its target or changes its label.
_CONTROL_PAINT_JS = _js_with_sel("""press => {
    /*SEL_OF*/
    const controls = new Map();
    const selector = press ? 'button,[role=button]:not([aria-disabled=true i])' : 'a[href],button,[role=button]';
    const available = el => el.isConnected && !el.isContentEditable && el.matches(selector) && !el.matches(':disabled') &&
        !el.closest('[inert],[aria-hidden=true i],[contenteditable]') &&
        el.checkVisibility({checkOpacity: true, checkVisibilityCSS: true, contentVisibilityAuto: true});
    const inside = r => r.width >= 12 && r.height >= 12 && r.top >= 0 && r.left >= 0 &&
        r.bottom <= innerHeight && r.right <= innerWidth;
    for (const el of document.querySelectorAll(selector)) {
        if (!available(el)) continue;
        const r = el.getBoundingClientRect();
        if (press) {
            const s = getComputedStyle(el);
            if (!inside(r) || s.pointerEvents === 'none') continue;
            const border = ['Top', 'Right', 'Bottom', 'Left'].some(side => parseFloat(s['border' + side + 'Width']) > 0);
            if (s.appearance !== 'none' && s.backgroundImage === 'none' && s.backgroundColor === 'rgba(0, 0, 0, 0)' && !border) continue;
        } else if (r.width <= 1 || r.height <= 1 || !(el.innerText || '').trim()) continue;
        controls.set(selOf(el), el);
        if (controls.size >= (press ? 6 : 12)) break;
    }
    if (!controls.size) return [];
    const control = sel => {
        const el = controls.get(sel);
        return available(el) && document.querySelector(sel) === el ? el : null;
    };
    let point;
    function aim(sel) {
        const el = control(sel), r = el?.getBoundingClientRect();
        if (!r || !inside(r)) return null;
        const x = r.left + r.width / 2, y = r.top + r.height / 2;
        return el.contains(document.elementFromPoint(x, y)) ? point = {x, y} : null;
    }
    function observed(sel, state) {
        const el = control(sel);
        if (!el || press && !el.contains(document.elementFromPoint(point.x, point.y))) return false;
        if (state === 'active') return el.matches(':hover:active');
        if (el.matches(':active') || el.matches(':hover') !== (state === 'hover')) return false;
        return state === 'focus' ? document.activeElement === el && el.matches(':focus') : !el.matches(':focus-within');
    }
    function moving(el) {
        // A transitioning ancestor or label can change the pair even if the button itself is static.
        for (let up = el; up; up = up.parentElement) {
            const animation = up.getAnimations({subtree: up === el}).find(a => a.pending || a.playState === 'running');
            if (animation) return animation;
        }
    }
    async function ready(sel, state) {
        const end = performance.now() + 500;
        while (observed(sel, state)) {
            const animation = moving(controls.get(sel));
            if (!animation) return true;
            if (performance.now() >= end || animation.effect?.getComputedTiming().endTime === Infinity) break;
            await new Promise(requestAnimationFrame);
        }
        return false;
    }
    const rest = new Map();
    let stable;
    function sample(sel, state, missingImages) {
        const el = controls.get(sel);
        if (!observed(sel, state) || moving(el)) return null;
        const layers = new Set(), nodes = new Map();
        const include = el => {
            for (let up = el; up && !layers.has(up); up = up.parentElement) layers.add(up);
        };
        include(el);
        // Compare the actual ink/backing, not this signature. It only rejects
        // movement or repaint during the successive screenshot exposures.
        const paint = () => {
            const values = [scrollX, scrollY];
            for (const layer of layers) {
                const s = getComputedStyle(layer), r = layer.getBoundingClientRect();
                values.push(r.x, r.y, r.width, r.height, s.visibility, s.color, s.background, s.opacity,
                    s.filter, s.backdropFilter, s.mixBlendMode, s.maskImage, s.clipPath, s.boxShadow);
            }
            return values.join('|');
        };
        let before;
        stable = () => {
            if (!observed(sel, state) || moving(el) || paint() !== before) return false;
            for (const {node, el: parent, text} of nodes.values()) {
                if (!el.contains(node) || node.parentElement !== parent || node.data !== text) return false;
            }
            return true;
        };
        if (press) {
            const r = el.getBoundingClientRect();
            if (!inside(r)) return null;
            const x = Math.max(0, Math.floor(r.left) - 6), y = Math.max(0, Math.floor(r.top) - 6);
            before = paint();
            return {x: scrollX + x, y: scrollY + y, scale: 1,
                width: Math.min(innerWidth, Math.ceil(r.right) + 6) - x,
                height: Math.min(innerHeight, Math.ceil(r.bottom) + 6) - y};
        }
        const shot = samplePage(globalThis, {live: true, pixels: true, captions: false, missingImages,
            contrastOnly: {control: el, nodes, stable}});
        if (state === 'rest') rest.clear();
        shot.same = [];
        for (const [id, run] of nodes) {
            include(run.el);
            if (state === 'rest') rest.set(id, run);
            else {
                const old = rest.get(id);
                if (old?.node === run.node && old.el === run.el && old.text === run.text) shot.same.push(id);
            }
        }
        before = paint();
        return shot;
    }
    const block = event => {
        event.preventDefault();
        if (press) event.stopImmediatePropagation();
    };
    if (press) window.addEventListener('click', block, true);
    window.addEventListener('submit', block, true);
    globalThis.__dvPaint = {control, aim, ready, sample, stable: () => stable(), close() {
        if (press) window.removeEventListener('click', block, true);
        window.removeEventListener('submit', block, true);
        delete globalThis.__dvPaint;
    }};
    return [...controls.keys()];
}""")


async def _control_paint(page, evaluate, capture, sel, state):
    await _settle(page, evaluate, capture=capture)
    args = f"{json.dumps(sel)}, {json.dumps(state)}"
    if capture.paint_blocked() or not await evaluate(f"__dvPaint.ready({args})"):
        return None
    # A hover rule or the end of a transition can start an image request.
    if await capture.wait_inputs():
        await _settle(page, evaluate, capture=capture)
    if capture.paint_blocked():
        return None
    return await evaluate(f"__dvPaint.sample({args}, {json.dumps(capture.missing_images())})")


def _state_contrast_findings(sel, state, rest, current, same, unread, bounds):
    findings = []
    for where, reason in unread:
        if where in rest and where not in current and reason not in ("hidden", "disabled"):
            findings.append({
                "status": "UNKNOWN", "rule": "color-contrast", "audit": "state-contrast-unmeasured",
                "state": state, "where": where, "control": sel, "reason": reason,
                "observed": f"{state} text could not be measured on a stable, unobstructed backing ({reason})",
                "expected": "visible text on a known background",
                "next": "Load all paint resources and check the unobscured label in this state.",
            })
    for where, run in current.items():
        ratio, limit = run["ratio"], run["limit"]
        if ratio >= limit:
            continue
        prior = rest.get(where) if where in same else None
        # A replacement or a foreground estimate cannot establish a measured
        # decrease. Nor does a doubtful baseline excuse a direct state failure.
        if prior == run:
            continue
        drop = prior and not prior.get("estimated") and not run.get("estimated") and ratio < prior["ratio"]
        review = run.get("review")
        shown = pixelcheck.shown_ratio(ratio, bounds)
        observed = f"{state} contrast " + (
            f"dropped from {pixelcheck.shown_ratio(prior['ratio'], bounds)} to {shown}" if drop
            else f"{'estimated at' if run.get('estimated') else 'is'} {shown}"
        )
        finding = {
            "status": "REVIEW" if review else "FAIL", "rule": "color-contrast",
            "audit": "state-contrast-drop" if drop else "state-contrast",
            "where": where, "control": sel, "state": state, "scheme": "light", **run,
            "observed": observed, "expected": f"at least {limit:g}:1 in the {state} state",
            "next": f"Adjust the label or backing colour for :{state} and measure the same text again.",
        }
        if drop:
            finding["rest_ratio"] = prior["ratio"]
        if review == "aria-disabled":
            finding["observed"] += "; aria-disabled, operability untested"
            finding["next"] = "Test keyboard and pointer operation. If active, check contrast in each state."
        elif review:
            finding["observed"] += f"; verify the label and its paint ({review})"
        findings.append(finding)
    return findings


async def _probe_state_contrast(page, send, evaluate, *, capture, bounds, record_names, capture_pixel_runs):
    """Compare the same rendered label at rest and in observed local focus and hover states."""
    from itertools import chain

    from playwright.async_api import TimeoutError as PlaywrightTimeoutError

    from measure import item_contrast

    async def measure(sel, state):
        shot = await _control_paint(page, evaluate, capture, sel, state)
        if not shot:
            return None

        async def clipped(method, options):
            return await send(method, options | {"clip": shot["clip"]})

        gaps = capture.gaps()
        pixels = await capture_pixel_runs(clipped, evaluate, shot, "light", bounds, "styles" in gaps)
        if not await evaluate("__dvPaint.stable()"):
            return None
        gaps.update(capture.gaps())
        runs = {}
        for run in chain(shot["runs"], pixels):
            if "background" in run:
                pair = dict(ratio=item_contrast(run), background=run["background"])
            else:
                pair = dict(ratio=run["min_ratio"], worst_bg=run["worst_bg"], samples_n=run["samples_n"])
                if run["needs_fg_diff"]:
                    pair["estimated"] = True
            pair.update(foreground=run["foreground"], limit=pixelcheck.contrast_floor(run["text_px"], run["weight"], bounds))
            review = "styles" if "styles" in gaps else run.get("review") or ("effect" if pair.get("estimated") else None)
            if review:
                pair["review"] = review
            runs[run["id"]] = pair
        return runs, set(shot["same"]), shot["unread"]

    controls = await evaluate(f"({_CONTROL_PAINT_JS})(false)")
    if not controls:
        return []
    findings = []
    try:
        for sel in controls:
            key = json.dumps(sel)
            await page.mouse.move(-1, -1)
            for state in ("focus", "hover"):
                # Focus handlers can persistently change the paint. Never
                # attribute that change to the subsequent hover.
                await evaluate(f"__dvPaint.control({key})?.scrollIntoView({{block:'nearest', inline:'nearest', behavior:'instant'}})")
                baseline = await measure(sel, "rest")
                if baseline is None:
                    break
                if state == "focus":
                    await evaluate(f"__dvPaint.control({key})?.focus({{preventScroll:true}})")
                elif await evaluate(f"!!__dvPaint.control({key})"):
                    try:
                        await page.locator(sel).first.hover(timeout=1_000)
                    except PlaywrightTimeoutError:
                        continue
                else:
                    continue
                try:
                    shot = await measure(sel, state)
                    if shot is None:
                        continue
                    rows = _state_contrast_findings(sel, state, baseline[0], *shot, bounds)
                    if rows:
                        await record_names(row["where"] for row in rows)
                        findings.extend(rows)
                finally:
                    if state == "focus":
                        await evaluate(f"__dvPaint.control({key})?.blur()")
    finally:
        await evaluate("__dvPaint.close()")
        await page.mouse.move(0, 0)
    return findings


async def _probe_keyboard(page, send, evaluate, *, sampled=None):
    """Exercise focus stealing, Tab sweep (trap/visible/obscured/unreachable), and open modal trapping."""
    findings = []

    # 1. Focus stealing check (no input for 300 ms).
    before_idle = await evaluate(_ACTIVE_JS)
    await asyncio.sleep(0.3)
    after_idle = await evaluate(_ACTIVE_JS)
    if (after_idle is not None and (before_idle is None or after_idle["sel"] != before_idle["sel"])):
        findings.append({
            "status": "REVIEW",
            "rule": "state-no-focus-stealing",
            "audit": "focus-stolen",
            "where": after_idle["sel"],
            "observed": "keyboard focus moved without user input after page settle",
            "expected": "background updates and timers never steal keyboard focus",
            "next": "Avoid calling focus() from timers or async updates after load.",
        })

    # 2. Live modal check if a dialog is open initially.
    modal_sel = await evaluate(_OPEN_MODAL_JS)
    if modal_sel:
        findings.extend(await _probe_modal_focus(page, evaluate, modal_sel))
        if sampled is not None:
            sampled.add("state-modal-focus")

    # 3. Tab sweep (reset focus to body without scrolling).
    await evaluate("document.activeElement && document.activeElement !== document.body && document.activeElement.blur(); window.scrollTo({top: 0, behavior: 'instant'});")
    dpr = float(await evaluate("devicePixelRatio || 1"))
    all_focusable = await evaluate(_FOCUSABLE_LIST_JS)
    visited = []
    visited_set = set()
    invisible = []
    obscured = []
    trap_sel = None
    same_streak = 0
    last_sel = None
    wrapped = False

    # Capture initial unfocused signatures before pressing Tab.
    unfocused_sigs = {}
    for sel in all_focusable[:_MAX_TAB_STOPS + 10]:
        sig = await evaluate(f"({_UNFOCUSED_SIG_JS})({json.dumps(sel)})")
        if sig is not None:
            unfocused_sigs[sel] = sig

    for _ in range(_MAX_TAB_STOPS):
        before_scroll = await evaluate("[scrollX, scrollY]")
        before_png = base64.b64decode((await send("Page.captureScreenshot", {"format": "png", "fromSurface": True}))["data"])
        await page.keyboard.press("Tab")
        await evaluate("new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))")
        info = await evaluate(_ACTIVE_JS)
        if not info:
            if visited:
                wrapped = True
            break
        sel = info["sel"]
        if sel == last_sel:
            same_streak += 1
            if same_streak >= 3 and not info["inModal"]:
                trap_sel = sel
                break
        else:
            same_streak = 1
            last_sel = sel
        if sel in visited_set:
            wrapped = True
            break
        visited.append(sel)
        visited_set.add(sel)

        # Check focus visibility: fast style delta first; decode/capture PNGs only when style didn't change.
        if sel not in invisible and info["rect"]["w"] > 0 and info["rect"]["h"] > 0:
            style_changed = (sel in unfocused_sigs and info["styleSig"] != unfocused_sigs[sel])
            if not style_changed:
                after_scroll = await evaluate("[scrollX, scrollY]")
                if after_scroll == before_scroll:
                    before_shot = pixelcheck.decode_png(before_png)
                    after_png = base64.b64decode((await send("Page.captureScreenshot", {"format": "png", "fromSurface": True}))["data"])
                    after_shot = pixelcheck.decode_png(after_png)
                    changed_px = pixelcheck.box_diff_pixels(before_shot, after_shot, info["rect"], dpr=dpr, margin=6, threshold=8)
                    if changed_px == 0:
                        invisible.append(sel)
                else:
                    # Viewport scrolled on Tab: compare blurred vs focused at the new scroll position
                    # to avoid scroll-induced pixel-diff false positives.
                    after_png = base64.b64decode((await send("Page.captureScreenshot", {"format": "png", "fromSurface": True}))["data"])
                    await evaluate(f"(() => {{ const el = document.querySelector({json.dumps(sel)}); if (el) el.blur(); }})()")
                    await evaluate("new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))")
                    blurred_png = base64.b64decode((await send("Page.captureScreenshot", {"format": "png", "fromSurface": True}))["data"])
                    await evaluate(f"(() => {{ const el = document.querySelector({json.dumps(sel)}); if (el) el.focus({{preventScroll: true}}); }})()")
                    await evaluate("new Promise(r => requestAnimationFrame(r))")
                    changed_px = pixelcheck.box_diff_pixels(
                        pixelcheck.decode_png(blurred_png),
                        pixelcheck.decode_png(after_png),
                        info["rect"], dpr=dpr, margin=6, threshold=8,
                    )
                    if changed_px == 0:
                        invisible.append(sel)
        if info["obscured"] and sel not in obscured:
            obscured.append(sel)

    if visited and sampled is not None:
        sampled.update(("state-keyboard", "state-focus-visible", "state-focus-order"))
    if trap_sel:
        findings.append({
            "status": "FAIL",
            "rule": "state-keyboard",
            "audit": "keyboard-trap",
            "where": trap_sel,
            "observed": "keyboard focus stayed trapped on the same control for 3 consecutive Tab presses",
            "expected": "Tab moves focus out of every non-modal control",
            "next": "Remove focus traps outside modal dialogs or provide a standard exit key.",
        })
    if invisible:
        findings.append({
            "status": "FAIL",
            "rule": "state-focus-visible",
            "audit": "focus-not-visible",
            "where": invisible[0],
            "places": invisible,
            "observed": f"no visible focus indicator change on {len(invisible)} control(s) during Tab sweep",
            "expected": "every keyboard-focused control shows a visible focus ring or change",
            "next": "Do not suppress :focus-visible outline without replacing it with a visible indicator.",
        })
    if obscured:
        findings.append({
            "status": "FAIL",
            "rule": "state-focus-order",
            "audit": "focus-obscured",
            "where": obscured[0],
            "places": obscured,
            "observed": f"focused control covered by fixed or sticky overlay at {len(obscured)} stop(s)",
            "expected": "every focused control stays uncovered and readable",
            "next": "Add scroll-margin or adjust sticky/fixed bars so focused stops stay clear.",
        })
    if wrapped and all_focusable:
        unreached = [sel for sel in all_focusable if sel not in visited_set]
        if unreached:
            findings.append({
                "status": "REVIEW",
                "rule": "state-keyboard",
                "audit": "keyboard-unreachable",
                "where": unreached[0],
                "places": unreached,
                "observed": f"{len(unreached)} visible control(s) were not reached in the Tab cycle",
                "expected": "every operable control is reachable by keyboard",
                "next": "Check tabindex values and ensure custom controls are focusable with keyboard activation.",
            })
    return findings


async def _probe_click_not_hover(page, evaluate, sampled):
    """Verify hovering or focusing controls does not trigger navigation or form submission."""
    controls = await evaluate(_js_with_sel("""(() => {
        /*SEL_OF*/
        const q = 'button,a[href],[role="button"],input:not([type=hidden])';
        const out = [];
        for (const el of document.querySelectorAll(q)) {
            if (el.matches(':disabled') || el.closest('[inert],[aria-hidden="true"]')) continue;
            const s = getComputedStyle(el);
            if (s.display === 'none' || s.visibility === 'hidden' || parseFloat(s.opacity) === 0) continue;
            const r = el.getBoundingClientRect();
            if (r.width <= 1 || r.height <= 1) continue;
            out.push(selOf(el));
            if (out.length >= 8) break;
        }
        return out;
    })()"""))
    if not controls:
        return []
    await evaluate("""(() => {
        window.__dvHoverSubmits = 0;
        window.__dvHoverSubmitGuard = e => { window.__dvHoverSubmits++; e.preventDefault(); };
        document.addEventListener('submit', window.__dvHoverSubmitGuard, true);
    })()""")
    findings = []
    seen = set()
    try:
        for sel in controls:
            start_url = await evaluate(_URL_STATE_JS)
            await evaluate("window.__dvHoverSubmits = 0;")
            try:
                await evaluate(f"(() => {{ const el = document.querySelector({json.dumps(sel)}); if (el) el.focus({{preventScroll: true}}); }})()")
                await page.wait_for_timeout(50)
                sampled.add("state-click-not-hover")
            except Exception:
                pass
            submits = await evaluate("window.__dvHoverSubmits || 0")
            cur_url = await evaluate(_URL_STATE_JS)
            if (submits > 0 or cur_url != start_url) and sel not in seen:
                seen.add(sel)
                findings.append({
                    "status": "FAIL",
                    "rule": "state-click-not-hover",
                    "audit": "action-on-hover-or-focus",
                    "where": sel,
                    "observed": "hover or focus triggered navigation or form submission without deliberate activation",
                    "expected": "controls act only on deliberate activation, never on hover or focus",
                    "next": "Move navigation and submission handlers to click/submit activation events instead of hover or focus.",
                })
                continue
            await evaluate("window.__dvHoverSubmits = 0;")
            try:
                await page.locator(sel).first.hover(timeout=800)
                await page.wait_for_timeout(50)
                sampled.add("state-click-not-hover")
            except Exception:
                continue
            submits = await evaluate("window.__dvHoverSubmits || 0")
            cur_url = await evaluate(_URL_STATE_JS)
            if (submits > 0 or cur_url != start_url) and sel not in seen:
                seen.add(sel)
                findings.append({
                    "status": "FAIL",
                    "rule": "state-click-not-hover",
                    "audit": "action-on-hover-or-focus",
                    "where": sel,
                    "observed": "hover or focus triggered navigation or form submission without deliberate activation",
                    "expected": "controls act only on deliberate activation, never on hover or focus",
                    "next": "Move navigation and submission handlers to click/submit activation events instead of hover or focus.",
                })
    finally:
        try:
            await evaluate("""(() => {
                if (window.__dvHoverSubmitGuard) {
                    document.removeEventListener('submit', window.__dvHoverSubmitGuard, true);
                    delete window.__dvHoverSubmitGuard;
                }
                delete window.__dvHoverSubmits;
                document.activeElement && document.activeElement !== document.body && document.activeElement.blur();
            })()""")
            await page.mouse.move(0, 0)
        except Exception:
            pass
    return findings


async def _probe_ime_composition(page, evaluate, sampled):
    """Verify synthetic IME composition Enter (isComposing=true) does not submit forms or fire commands."""
    fields = await evaluate(_js_with_sel("""(() => {
        /*SEL_OF*/
        const q = 'input[type="text"],input[type="search"],input[type="email"],input:not([type]),textarea';
        const out = [];
        for (const el of document.querySelectorAll(q)) {
            if (el.matches(':disabled') || el.readOnly || el.closest('[inert],[aria-hidden="true"]')) continue;
            const s = getComputedStyle(el);
            if (s.display === 'none' || s.visibility === 'hidden') continue;
            const r = el.getBoundingClientRect();
            if (r.width <= 1 || r.height <= 1) continue;
            out.push(selOf(el));
            if (out.length >= 4) break;
        }
        return out;
    })()"""))
    if not fields:
        return []
    start_modal = await evaluate(_OPEN_MODAL_JS)
    await evaluate("""(() => {
        window.__dvImeSubmits = 0;
        window.__dvImeSubmitGuard = e => { window.__dvImeSubmits++; e.preventDefault(); };
        document.addEventListener('submit', window.__dvImeSubmitGuard, true);
    })()""")
    findings = []
    try:
        for sel in fields:
            start_url = await evaluate(_URL_STATE_JS)
            await evaluate(f"""(() => {{
                window.__dvImeSubmits = 0;
                const el = document.querySelector({json.dumps(sel)});
                if (!el) return;
                el.focus({{preventScroll: true}});
                el.dispatchEvent(new CompositionEvent('compositionstart', {{ bubbles: true, data: 'に' }}));
                el.dispatchEvent(new KeyboardEvent('keydown', {{ key: 'Enter', code: 'Enter', keyCode: 229, isComposing: true, bubbles: true, cancelable: true }}));
                el.dispatchEvent(new CompositionEvent('compositionend', {{ bubbles: true, data: 'に' }}));
            }})()""")
            await page.wait_for_timeout(50)
            submits = await evaluate("window.__dvImeSubmits || 0")
            cur_url = await evaluate(_URL_STATE_JS)
            cur_modal = await evaluate(_OPEN_MODAL_JS)
            sampled.add("state-ime-composition")
            if submits > 0 or cur_url != start_url or cur_modal != start_modal:
                findings.append({
                    "status": "FAIL",
                    "rule": "state-ime-composition",
                    "audit": "ime-key-triggers-command",
                    "where": sel,
                    "observed": "IME composition Enter (isComposing=true) triggered submission, navigation, or dialog change",
                    "expected": "keys pressed while composing text never trigger application commands or form submission",
                    "next": "Ignore keydown events when event.isComposing is true or event.keyCode === 229.",
                })
    finally:
        try:
            await evaluate("""(() => {
                if (window.__dvImeSubmitGuard) {
                    document.removeEventListener('submit', window.__dvImeSubmitGuard, true);
                    delete window.__dvImeSubmitGuard;
                }
                delete window.__dvImeSubmits;
                document.activeElement && document.activeElement !== document.body && document.activeElement.blur();
            })()""")
        except Exception:
            pass
    return findings


async def _probe_boundary_data(evaluate, sampled):
    """Inject a long unbroken identifier into the first text input and verify adjacent actions stay reachable."""
    info = await evaluate(_js_with_sel("""(() => {
        const q = 'input[type="text"],input[type="search"],input:not([type])';
        for (const el of document.querySelectorAll(q)) {
            if (el.matches(':disabled') || el.readOnly || el.closest('[inert],[aria-hidden="true"]')) continue;
            const s = getComputedStyle(el);
            if (s.display === 'none' || s.visibility === 'hidden') continue;
            const container = el.form || el.parentElement;
            if (!container) continue;
            const btn = container.querySelector('button:not([disabled]), input[type="submit"]:not([disabled])');
            if (!btn) continue;
            const bs = getComputedStyle(btn);
            if (bs.display === 'none' || bs.visibility === 'hidden') continue;
            const br = btn.getBoundingClientRect();
            if (br.width <= 1 || br.height <= 1 || br.right > innerWidth + 2) continue;
            /*SEL_OF*/
            return {
                inputSel: selOf(el),
                btnSel: selOf(btn),
                origVal: el.value || '',
                baseOverflow: Math.max(0, document.documentElement.scrollWidth - innerWidth),
            };
        }
        return null;
    })()"""))
    if not info:
        return []
    long_val = "ID-" + "X" * 117
    findings = []
    try:
        res = await evaluate(f"""(async () => {{
            const el = document.querySelector({json.dumps(info['inputSel'])});
            const btn = document.querySelector({json.dumps(info['btnSel'])});
            if (!el || !btn) return null;
            el.value = {json.dumps(long_val)};
            el.dispatchEvent(new Event('input', {{ bubbles: true }}));
            el.dispatchEvent(new Event('change', {{ bubbles: true }}));
            await new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)));
            const br = btn.getBoundingClientRect();
            return {{
                btnRight: br.right,
                btnWidth: br.width,
                innerW: innerWidth,
                overflow: Math.max(0, document.documentElement.scrollWidth - innerWidth),
            }};
        }})()""")
        if res:
            sampled.add("state-boundary-data")
            if res["btnRight"] > res["innerW"] + 2 or res["btnWidth"] <= 1:
                findings.append({
                    "status": "FAIL",
                    "rule": "state-boundary-data",
                    "audit": "boundary-data-action-unreachable",
                    "where": info["btnSel"],
                    "observed": f"120-char unbroken input pushed adjacent action button out of viewport (right={res['btnRight']:.1f}px vs width={res['innerW']}px)",
                    "expected": "primary actions remain visible and reachable under long unbroken input",
                    "next": "Constrain inputs with min-width: 0 / max-width: 100% and let action rows wrap.",
                })
            elif res["overflow"] - info["baseOverflow"] > 16:
                findings.append({
                    "status": "REVIEW",
                    "rule": "state-boundary-data",
                    "audit": "boundary-data-overflow",
                    "where": info["inputSel"],
                    "observed": f"120-char unbroken input increased horizontal overflow by {res['overflow'] - info['baseOverflow']:.0f}px",
                    "expected": "long unbroken input does not push layout outside the viewport",
                    "next": "Constrain input sizing with box-sizing: border-box and max-width: 100%.",
                })
    finally:
        try:
            await evaluate(f"""(() => {{
                const el = document.querySelector({json.dumps(info['inputSel'])});
                if (el) {{
                    el.value = {json.dumps(info['origVal'])};
                    el.dispatchEvent(new Event('input', {{ bubbles: true }}));
                    el.dispatchEvent(new Event('change', {{ bubbles: true }}));
                }}
            }})()""")
        except Exception:
            pass
    return findings


async def _probe_input_normalization(evaluate, sampled):
    """Verify valid whitespace/hyphen variants are accepted on email/tel fields."""
    candidate = await evaluate(_js_with_sel("""(() => {
        /*SEL_OF*/
        for (const el of document.querySelectorAll('input[type="email"], input[type="tel"]')) {
            if (el.matches(':disabled') || el.readOnly || el.closest('[inert],[aria-hidden="true"]')) continue;
            const s = getComputedStyle(el);
            if (s.display === 'none' || s.visibility === 'hidden') continue;
            return {
                sel: selOf(el),
                type: (el.getAttribute('type') || '').toLowerCase(),
                orig: el.value || '',
            };
        }
        return null;
    })()"""))
    if not candidate:
        return []
    sample = "  user@example.com  " if candidate["type"] == "email" else "555-0100"
    findings = []
    try:
        valid = await evaluate(f"""(() => {{
            const el = document.querySelector({json.dumps(candidate['sel'])});
            if (!el) return null;
            el.value = {json.dumps(sample)};
            el.dispatchEvent(new Event('input', {{ bubbles: true }}));
            el.dispatchEvent(new Event('change', {{ bubbles: true }}));
            el.dispatchEvent(new Event('blur', {{ bubbles: true }}));
            return el.checkValidity();
        }})()""")
        if valid is None:
            return []
        sampled.add("state-input-normalization")
        if not valid:
            findings.append({
                "status": "REVIEW",
                "rule": "state-input-normalization",
                "audit": "valid-variant-rejected",
                "where": candidate["sel"],
                "observed": f"valid {candidate['type']} variant {sample!r} failed checkValidity()",
                "expected": "harmless whitespace and formatting variants are normalized or accepted without rejecting valid entries",
                "next": "Trim surrounding whitespace on email inputs and allow hyphens/spaces in telephone inputs before validating.",
            })
    finally:
        try:
            await evaluate(f"""(() => {{
                const el = document.querySelector({json.dumps(candidate['sel'])});
                if (el) {{
                    el.value = {json.dumps(candidate['orig'])};
                    el.dispatchEvent(new Event('input', {{ bubbles: true }}));
                    el.dispatchEvent(new Event('change', {{ bubbles: true }}));
                }}
            }})()""")
        except Exception:
            pass
    return findings


async def _probe_print_pagination(page, evaluate, *, capture):
    """Emulate print media and flag horizontal overflow or unhidden fixed/sticky chrome."""
    findings = []
    await page.emulate_media(media="print")
    try:
        await _settle(page, evaluate, capture=capture)
        res = await evaluate(_js_with_sel("""(() => {
            /*SEL_OF*/
            const overflow = Math.max(0, Math.round(document.documentElement.scrollWidth - innerWidth));
            const fixed = [];
            for (const el of document.querySelectorAll('body *')) {
                const s = getComputedStyle(el);
                if (s.display === 'none' || s.visibility === 'hidden') continue;
                if (s.position === 'fixed' || s.position === 'sticky') {
                    const r = el.getBoundingClientRect();
                    if (r.width >= 80 && r.height >= 24) {
                        fixed.push(selOf(el));
                        if (fixed.length >= 10) break;
                    }
                }
            }
            return {overflow, fixed};
        })()"""))
        if res and (res["overflow"] > 4 or res["fixed"]):
            where = res["fixed"][0] if res["fixed"] else "document"
            parts = []
            if res["overflow"] > 4:
                parts.append(f"{res['overflow']} px horizontal overflow")
            if res["fixed"]:
                parts.append(f"{len(res['fixed'])} fixed/sticky element(s) still visible")
            findings.append({
                "status": "REVIEW",
                "rule": "space-print-pagination",
                "audit": "print-pagination-risk",
                "where": where,
                "places": res["fixed"] or ["document"],
                "observed": "print media: " + " and ".join(parts),
                "expected": "printed pages hide fixed/sticky chrome and fit page width without horizontal clipping",
                "next": "Hide navigation/fixed overlays inside @media print and let tables and columns fit within print width.",
            })
    finally:
        await page.emulate_media(media="screen")
        await _settle(page, evaluate, capture=capture)
    return findings


async def _probe_audio_exclusivity(evaluate):
    """Flag simultaneous unmuted playback or unmuted autoplaying media lacking controls."""
    res = await evaluate(_js_with_sel("""(() => {
        /*SEL_OF*/
        const playing = [];
        const autoplayNoCtrl = [];
        for (const el of document.querySelectorAll('audio,video')) {
            if (!el.muted && !el.paused && !el.ended) playing.push(selOf(el));
            if (el.autoplay && !el.muted && !el.controls) autoplayNoCtrl.push(selOf(el));
        }
        return {playing, autoplayNoCtrl};
    })()"""))
    findings = []
    if res and len(res["playing"]) >= 2:
        findings.append({
            "status": "REVIEW",
            "rule": "time-audio-separation",
            "audit": "overlapping-audio-streams",
            "where": res["playing"][0],
            "places": res["playing"],
            "observed": f"{len(res['playing'])} unmuted audio/video streams playing simultaneously",
            "expected": "competing unmuted media streams pause or duck so speech stays clear",
            "next": "Pause or duck competing media when a new audio/video track starts playing.",
        })
    if res and res["autoplayNoCtrl"]:
        findings.append({
            "status": "REVIEW",
            "rule": "time-audio-separation",
            "audit": "unmuted-autoplay-no-controls",
            "where": res["autoplayNoCtrl"][0],
            "places": res["autoplayNoCtrl"],
            "observed": f"{len(res['autoplayNoCtrl'])} unmuted autoplaying media element(s) lack visible controls",
            "expected": "users can mute, pause or lower competing audio streams",
            "next": "Add controls or require deliberate user activation before playing unmuted media.",
        })
    return findings


async def _probe_font_loading_and_synthesis(evaluate):
    """Flag @font-face font-display: block and faux bold/italic synthesis on single-cut families."""
    res = await evaluate(_js_with_sel("""(() => {
        /*SEL_OF*/
        const blockFamilies = [];
        const families = new Map();
        const walk = list => {
            for (const rule of list || []) {
                if (rule.disabled) continue;
                if (rule.constructor && rule.constructor.name === 'CSSFontFaceRule' && rule.style) {
                    const famRaw = (rule.style.getPropertyValue('font-family') || '').replace(/['"]/g, '').trim();
                    const disp = (rule.style.getPropertyValue('font-display') || '').trim().toLowerCase();
                    if (disp === 'block') blockFamilies.push(famRaw || 'unnamed');
                    if (famRaw) {
                        const key = famRaw.toLowerCase();
                        if (!families.has(key)) families.set(key, {weights: new Set(), styles: new Set()});
                        const info = families.get(key);
                        info.weights.add((rule.style.getPropertyValue('font-weight') || '400').trim().toLowerCase());
                        info.styles.add((rule.style.getPropertyValue('font-style') || 'normal').trim().toLowerCase());
                    }
                }
                try {
                    if (rule.cssRules) walk(rule.cssRules);
                    else if (rule.styleSheet && rule.styleSheet.cssRules) walk(rule.styleSheet.cssRules);
                } catch (e) {}
            }
        };
        walk([...document.styleSheets, ...(document.adoptedStyleSheets || [])]);
        const synth = [];
        if (families.size) {
            for (const el of document.querySelectorAll('body *')) {
                if (synth.length >= 5) break;
                const s = getComputedStyle(el);
                if (s.display === 'none' || s.visibility === 'hidden' || s.fontSynthesis === 'none') continue;
                let direct = '';
                for (const n of el.childNodes) if (n.nodeType === 3) direct += n.nodeValue;
                if (!direct.trim()) continue;
                const firstFam = (s.fontFamily || '').split(',')[0].replace(/['"]/g, '').trim().toLowerCase();
                const face = families.get(firstFam);
                if (!face) continue;
                const wt = parseFloat(s.fontWeight) || 400;
                const wantBold = wt >= 600 && !([...face.weights].some(w => {
                    if (w.includes(' ')) {
                        const parts = w.split(/\\s+/).map(Number);
                        return parts.length === 2 && parts[1] >= 600;
                    }
                    return (w === 'bold' ? 700 : parseFloat(w) || 400) >= 600;
                }));
                const wantItalic = (s.fontStyle === 'italic' || s.fontStyle === 'oblique') &&
                    !face.styles.has('italic') && !face.styles.has('oblique');
                if (wantBold || wantItalic) synth.push(selOf(el));
            }
        }
        return {blockFamilies, synth};
    })()"""))
    findings = []
    if res and res["blockFamilies"]:
        findings.append({
            "status": "REVIEW",
            "rule": "type-font-loading",
            "audit": "font-display-block",
            "where": "document",
            "observed": f"@font-face declares font-display: block ({', '.join(res['blockFamilies'][:3])})",
            "expected": "font-display: swap or optional so text stays readable before fonts finish loading",
            "next": "Change font-display: block to swap or optional on text webfonts.",
        })
    if res and res["synth"]:
        findings.append({
            "status": "REVIEW",
            "rule": "type-font-synthesis",
            "audit": "faux-font-synthesis",
            "where": res["synth"][0],
            "places": res["synth"],
            "observed": f"bold or italic requested on a font family lacking that weight/style cut ({len(res['synth'])} element(s))",
            "expected": "real bold/italic font files or font-synthesis: none",
            "next": "Load the matching weight/style font face or avoid requesting unsupported bold/italic styles.",
        })
    return findings


async def _probe_svg_interpolation(evaluate):
    """Flag cubic Bezier SVG chart paths whose bbox Y-range overshoots on-curve endpoints by >6."""
    hits = await evaluate(_js_with_sel("""(() => {
        /*SEL_OF*/
        const out = [];
        for (const svg of document.querySelectorAll('svg')) {
            const sr = svg.getBoundingClientRect();
            if (sr.width < 80 || sr.height < 50) continue;
            for (const path of svg.querySelectorAll('path[d]')) {
                const d = path.getAttribute('d') || '';
                if (!/[Cc]/.test(d)) continue;
                try {
                    const bb = path.getBBox();
                    const nums = d.match(/-?\\d+(?:\\.\\d+)?/g);
                    if (!nums || nums.length < 8) continue;
                    const vals = nums.map(Number);
                    const ys = [vals[1]];
                    for (let i = 2; i + 5 < vals.length; i += 6) ys.push(vals[i + 5]);
                    const epMinY = Math.min(...ys), epMaxY = Math.max(...ys);
                    if (epMinY - bb.y > 6 || (bb.y + bb.height) - epMaxY > 6) {
                        out.push(selOf(path));
                        break;
                    }
                } catch (e) {}
            }
            if (out.length >= 10) break;
        }
        return out;
    })()"""))
    if not hits:
        return []
    return [{
        "status": "REVIEW",
        "rule": "shape-interpolation-bounds",
        "audit": "overshooting-chart-curve",
        "where": hits[0],
        "places": hits,
        "observed": f"cubic Bezier SVG path overshoots its on-curve endpoint vertical range by > 6 units ({len(hits)} chart(s))",
        "expected": "linear or monotone interpolation staying within observed data bounds",
        "next": "Use linear segments or monotone cubic interpolation so curves never fabricate phantom extrema.",
    }]


# Observe rendered frames, not individual mutations. A click can both create
# and remove a node before it ever paints. CSS can hide one without a mutation.
_EPHEMERAL_OBSERVER_JS = _js_with_sel(r"""(() => {
    if (window !== window.top) return;
    /*SEL_OF*/
    const notice = '[role=status i],[role=alert i],[aria-live]:not([aria-live=off i]),.toast,.snackbar,[data-toast]';
    const dialog = 'dialog[open],[role=dialog i],[role=alertdialog i],[aria-modal=true i]';
    const controls = 'a[href],button,input,select,textarea,summary,[role=button i],[role=link i],[role=checkbox i],' +
        '[role=switch i],[role=radio i],[role=tab i],[role=menuitem i],[role=slider i],[contenteditable=true i],[tabindex]';
    const notices = new Map(), layers = new Map(), done = [];
    let frame = 0, paused = false, origin, serial = 0, sawNotice = false;
    const visible = el => el.checkVisibility({checkOpacity:true, checkVisibilityCSS:true, contentVisibilityAuto:true});
    const onscreen = (el, r) => r.width > 1 && r.height > 1 && r.right > 0 && r.bottom > 0 &&
        r.left < innerWidth && r.top < innerHeight && visible(el);
    const text = el => el.isConnected && onscreen(el, el.getBoundingClientRect()) &&
        !el.closest('input,textarea,[contenteditable]') && !el.querySelector('[contenteditable]') &&
        (el.innerText || '').trim();
    function close(rec, now) {
        // Keep only structural paths and measurements, never nodes or page strings.
        if (rec.dismissed || rec.disturbed || done.length >= 64) return;
        const {target, started, ...row} = rec;
        done.push({...row, dwell: Math.ceil(now - started)});
    }
    function dismiss(event) {
        if (paused || !event.isTrusted) return;
        const escape = event.key === 'Escape';
        if (event.type === 'keydown' && !escape) return;
        const button = event.target.closest('[aria-controls],[popovertarget]');
        const related = el => el.contains(event.target) || button?.popoverTargetElement === el ||
            (el.id && button?.getAttribute('aria-controls')?.split(/\s+/).includes(el.id));
        for (const [el, rec] of notices) if (related(el)) rec.dismissed = true;
        for (const [el, rec] of layers) {
            // A separate backdrop can be a sibling, not an ancestor of the close button.
            if (escape || related(el) || event.target.closest(dialog)) rec.dismissed = true;
        }
    }
    window.addEventListener('click', dismiss, true);
    window.addEventListener('keydown', dismiss, true);

    const reaches = (hit, el) => hit && (el.contains(hit) || hit.closest('label')?.control === el);
    function intercept(el, now) {
        const r = el.getBoundingClientRect();
        if (!onscreen(el, r) || el.matches(':disabled') || el.closest('[inert],[aria-disabled=true i],[aria-hidden=true i]') ||
            getComputedStyle(el).pointerEvents === 'none') return;
        const x = r.left + r.width / 2, y = r.top + r.height / 2;
        const hit = document.elementFromPoint(x, y);
        if (!hit || reaches(hit, el)) return;
        // One witness per layer. A native dialog's backdrop hits the dialog,
        // even when the point lies outside the dialog's own bounding box.
        for (let layer = hit; layer && !layer.contains(el); layer = layer.parentElement) {
            if (layers.has(layer)) break;
            const kind = layer.matches(dialog) ? 'dialog' : layer.matches(':popover-open') ? 'popover' :
                getComputedStyle(layer).position;
            if (!['dialog','popover','fixed','absolute','sticky'].includes(kind)) continue;
            layers.set(layer, {id: ++serial, kind, started: now, target: el, sel: selOf(el),
                blocker: selOf(layer), x, y, focused: document.activeElement === el});
            break;
        }
    }
    function scan(finishing = false) {
        const now = performance.now();
        for (const [el, rec] of notices) {
            if (text(el)) continue;
            notices.delete(el);
            close(rec, now);
        }
        for (const [layer, rec] of layers) {
            const {target, x, y} = rec;
            const hit = document.elementFromPoint(x, y);
            if (layer.contains(hit) && target.isConnected) continue;
            layers.delete(layer);
            // Require positive recovery at the very same point on the same
            // node. A change of screen, clipping or another layer isn't proof.
            if (target.isConnected && reaches(hit, target) && visible(target)) close(rec, now);
        }
        if (finishing || done.length >= 64) return;
        for (const el of document.querySelectorAll(notice)) {
            if (notices.size >= 64) break;
            // A live-region host wrapping a toast is not a second notice.
            if (notices.has(el) || el.querySelector(notice)) continue;
            const msg = text(el);
            if (!msg) continue;
            sawNotice = true;
            notices.set(el, {id: ++serial, started: now, sel: selOf(el), words: msg.split(/\s+/).length,
                isAlert: !!el.closest('[role=alert i],[aria-live=assertive i]'), hasUndo: /\bundo\b/i.test(msg)});
        }
        // Prefer a focused witness even when it is late in a long document.
        const focus = document.activeElement;
        if (focus?.matches(controls) && layers.size < 64) intercept(focus, now);
        let checked = 0;
        for (const el of document.querySelectorAll(controls)) {
            if (layers.size >= 64 || ++checked > 512) break;
            if (el !== focus) intercept(el, now);
        }
    }
    const schedule = () => {
        if (paused || frame) return;
        frame = requestAnimationFrame(() => {
            frame = 0;
            // The isolated sampler temporarily substitutes glyph fills and
            // disables transitions. Don't measure its intermediate frames.
            if (typeof samplePage === 'function' && samplePage.ink) return schedule();
            scan();
            if (document.getAnimations().some(a => a.playState === 'running')) schedule();
        });
    };
    const mutations = {subtree:true, childList:true, characterData:true, attributes:true};
    const observer = new MutationObserver(schedule);
    function resume() {
        paused = false;
        observer.observe(document, mutations);
        schedule();
    }
    for (const type of ['load','toggle','animationstart','animationend','transitionrun','transitionend']) {
        window.addEventListener(type, schedule, true);
    }
    // A site's resize/scroll handler may actually remove a notice or close a
    // panel. Don't call a DOM change in that projection frame a timed expiry.
    const disturbed = new MutationObserver(changes => {
        const affected = el => !el.isConnected || changes.some(m => el.contains(m.target) ||
            (m.type === 'attributes' && m.target.contains(el)));
        for (const [el, rec] of notices) if (affected(el)) rec.disturbed = true;
        for (const [el, rec] of layers) if (affected(el) || affected(rec.target)) rec.disturbed = true;
    });
    const changeView = () => {
        if (!paused) return schedule();
        if (!notices.size && !layers.size) return;
        disturbed.observe(document, mutations);
        requestAnimationFrame(() => disturbed.disconnect());
    };
    window.addEventListener('scroll', changeView, true);
    window.addEventListener('resize', changeView, true);
    function young(active) {
        const cutoff = performance.now() - 1500;
        for (const rec of active.values()) {
            if (rec.step === undefined && rec.started > cutoff && !rec.dismissed) return true;
        }
        return false;
    }
    async function pause() {
        if (paused) return;
        scan();
        // Give newly observed candidates a short natural window before
        // scrolling or resizing. Never add a sleep for an ordinary page or
        // keep waiting on the same persistent notice/dialog in later states.
        const deadline = performance.now() + 600;
        while (performance.now() < deadline && (young(notices) || young(layers))) {
            await new Promise(resolve => setTimeout(resolve, 50));
            scan();
        }
        paused = true;
        observer.disconnect();
        cancelAnimationFrame(frame);
        frame = 0;
        origin = [scrollX, scrollY, innerWidth, innerHeight];
    }
    function drain(step) {
        // Recheck only existing episodes after the original view returns.
        // A timer may have expired during capture. Dwell is an upper bound.
        const [x, y, w, h] = origin;
        if (x === scrollX && y === scrollY && w === innerWidth && h === innerHeight) scan(true);
        else { notices.clear(); layers.clear(); }
        for (const active of [notices, layers]) for (const rec of active.values()) {
            rec.step ??= step;
            delete rec.disturbed;
        }
        const records = done.splice(0);
        const sampled = sawNotice;
        sawNotice = false;
        return {records, sampled};
    }
    globalThis.__dvEphemeral = {resume, pause, drain};
    resume();
})()""")


async def _probe_component_states(page, send, evaluate, sampled, *, capture):
    """Compare actual control pixels, including gradients, descendants and generated feedback."""
    candidates = await evaluate(f"({_CONTROL_PAINT_JS})(true)")
    if not candidates:
        return []

    async def painted(clip):
        shot = await send("Page.captureScreenshot", {
            "format": "png", "fromSurface": True, "optimizeForSpeed": True, "clip": clip,
        })
        return shot["data"] if await evaluate("__dvPaint.stable()") else None

    same_hits = []
    try:
        for sel in candidates:
            point = await evaluate(f"__dvPaint.aim({json.dumps(sel)})")
            if not point:
                continue
            await page.mouse.move(point["x"], point["y"])
            clip = await _control_paint(page, evaluate, capture, sel, "hover")
            if not clip or "styles" in capture.gaps():
                continue
            hover = await painted(clip)
            if hover is None:
                continue
            await page.mouse.down()
            try:
                if not await _control_paint(page, evaluate, capture, sel, "active"):
                    continue
                active = await painted(clip)
            finally:
                try:
                    await page.mouse.move(-1, -1)
                finally:
                    await page.mouse.up()
            if active is None or "styles" in capture.gaps():
                continue
            # Chrome can dither a stationary gradient by one channel level
            # between exposures. That alone isn't evidence of press feedback.
            same = active == hover
            if not same:
                hover = pixelcheck.decode_png(base64.b64decode(hover))
                active = pixelcheck.decode_png(base64.b64decode(active))
                if active[:2] != hover[:2]:
                    continue
                same = all(abs(a - b) <= 1 for a, b in zip(active[2], hover[2]))
            sampled.add("state-component-states")
            if same:
                same_hits.append(sel)
    finally:
        await evaluate("__dvPaint.close()")
        await page.mouse.move(0, 0)
    if not same_hits:
        return []
    return [{
        "status": "REVIEW",
        "rule": "state-component-states",
        "audit": "active-same-as-hover",
        "where": same_hits[0],
        "places": same_hits,
        "observed": f"{len(same_hits)} custom-styled button(s) showed at most a 1/255 change per RGB channel from :hover to :active in the sampled area",
        "expected": "pressed (:active) buttons look distinct from hovered-only buttons",
        "next": "Add a distinct :active style (e.g. background shift, border weight, inset shadow or transform) on interactive buttons.",
    }]


async def _probe_ephemeral_dwell(evaluate, sampled, states):
    """Drain completed episodes once, attributed to the state where each began."""
    info = await evaluate(f"globalThis.__dvEphemeral.drain({len(states) - 1})")
    if info["sampled"]:
        sampled.add("time-ephemeral-dwell")
    findings = []
    for rec in info["records"]:
        site = {"where": rec["sel"], "state": states[rec.get("step", -1)], "episode": rec["id"]}
        if "kind" in rec:
            sampled.add("state-focus-order")
            control = "focused" if rec["focused"] else "visible"
            findings.append({
                **site,
                "status": "REVIEW",
                "rule": "state-focus-order",
                "audit": "transient-target-obscured",
                "layer": rec["kind"],
                "blocker": rec["blocker"],
                "hit_point": [rec["x"], rec["y"]],
                "observed": (f"{rec['kind']} layer intercepted the centre hit of a {control} control; "
                             f"the same point hit that control again within {rec['dwell']} ms"),
                "expected": "controls needed in the current state stay reachable and focused controls remain visible",
                "next": "Check focus and hit areas while the layer is open. Confirm whether background exclusion is intentional.",
            })
            continue
        floor_ms = max(4000 if rec["hasUndo"] else 0, 1500 + 250 * int(rec["words"]))
        if rec["isAlert"]:
            findings.append({
                "status": "REVIEW",
                "rule": "time-ephemeral-dwell",
                "audit": "auto-dismissed-error",
                **site,
                "observed": f"alert/assertive notice disappeared within {rec['dwell']} ms; no dismissal observed",
                "expected": "errors and recovery instructions remain visible until dismissed or resolved",
                "next": "Keep error and assertive alert notices open until the user explicitly dismisses or fixes them.",
            })
        elif rec["dwell"] < floor_ms:
            findings.append({
                "status": "REVIEW",
                "rule": "time-ephemeral-dwell",
                "audit": "ephemeral-dwell-too-short",
                **site,
                "observed": f"ephemeral notice ({rec['words']} words) vanished within {rec['dwell']} ms (floor {floor_ms} ms)",
                "expected": f"at least {floor_ms} ms dwell (1500 ms + 250 ms/word; 4000 ms for Undo) and pause on hover/focus",
                "next": "Increase toast auto-dismiss duration and pause the timer on pointer hover and keyboard focus.",
            })
    return findings


async def _probe_direct_links(page, evaluate, sampled, *, capture):
    """Flag tab switches that change active tabpanel content without updating URL state."""
    info = await evaluate(_js_with_sel("""(() => {
        /*SEL_OF*/
        if (!document.querySelector('script')) return null;
        for (const list of document.querySelectorAll('[role="tablist"]')) {
            const tabs = Array.from(list.querySelectorAll('[role="tab"]')).filter(el => {
                const s = getComputedStyle(el);
                return s.display !== 'none' && s.visibility !== 'hidden' && !el.matches(':disabled') && !el.closest('[inert],a[href]');
            });
            if (tabs.length < 2) continue;
            const active = tabs.find(t => t.getAttribute('aria-selected') === 'true');
            const other = tabs.find(t => t.getAttribute('aria-selected') === 'false');
            if (!active || !other) continue;
            const panelState = () => Array.from(document.querySelectorAll('[role="tabpanel"]')).map(p => {
                const s = getComputedStyle(p);
                return (p.hidden || s.display === 'none' || s.visibility === 'hidden' ? '0' : '1') + ':' + (p.innerText || '').slice(0, 80);
            }).join('|');
            return { activeSel: selOf(active), otherSel: selOf(other), before: panelState() };
        }
        return null;
    })()"""))
    if not info:
        return []
    url_before = await evaluate(_URL_STATE_JS)
    findings = []
    try:
        await page.locator(info["otherSel"]).first.click(timeout=3_000)
        await _settle(page, evaluate, capture=capture)
        after = await evaluate("""(() => Array.from(document.querySelectorAll('[role="tabpanel"]')).map(p => {
            const s = getComputedStyle(p);
            return (p.hidden || s.display === 'none' || s.visibility === 'hidden' ? '0' : '1') + ':' + (p.innerText || '').slice(0, 80);
        }).join('|'))()""")
        sampled.add("state-direct-links")
        if after != info["before"] and await evaluate(_URL_STATE_JS) == url_before:
            findings.append({
                "status": "REVIEW",
                "rule": "state-direct-links",
                "audit": "tab-view-without-url-state",
                "where": info["otherSel"],
                "observed": "switching tab changed tabpanel content without updating the URL",
                "expected": "primary view switches update the URL hash, query or path so links restore the view",
                "next": "Sync active tab/view state with location.hash, query parameters or History API pushState/replaceState.",
            })
    except Exception:
        return []
    finally:
        try:
            await page.locator(info["activeSel"]).first.click(timeout=3_000)
            await _settle(page, evaluate, capture=capture)
        except Exception:
            pass
    return findings


async def _probe_live_announcements(evaluate):
    """Detect newly visible error/toast/status elements lacking live-region semantics."""
    hits = await evaluate(_js_with_sel("""(() => {
        /*SEL_OF*/
        const hasLive = el => {
            for (let up = el; up && up !== document.documentElement; up = up.parentElement) {
                if (up.tagName === 'OUTPUT') return true;
                const r = (up.getAttribute('role') || '').toLowerCase();
                if (r === 'alert' || r === 'status' || r === 'log') return true;
                const lv = (up.getAttribute('aria-live') || '').toLowerCase();
                if (lv === 'polite' || lv === 'assertive') return true;
            }
            return false;
        };
        const out = [];
        const seen = new Set();
        const check = el => {
            if (!el || seen.has(el) || el.hidden || el.closest('[inert],[aria-hidden="true"]')) return;
            const s = getComputedStyle(el);
            if (s.display === 'none' || s.visibility === 'hidden' || parseFloat(s.opacity) === 0) return;
            const r = el.getBoundingClientRect();
            if (r.width <= 0 || r.height <= 0 || (el.innerText || '').trim().length < 3) return;
            if (hasLive(el)) return;
            seen.add(el);
            out.push(selOf(el));
        };
        for (const el of document.querySelectorAll('[aria-invalid="true"][aria-errormessage]')) {
            for (const tid of (el.getAttribute('aria-errormessage') || '').split(/\\s+/).filter(Boolean)) {
                check(document.getElementById(tid));
            }
        }
        for (const el of document.querySelectorAll('.field-error,.form-error,.error-message,.toast,.snackbar')) {
            check(el);
        }
        for (const el of document.querySelectorAll('.error')) {
            if (el.closest('form') || el.parentElement?.querySelector('input,select,textarea')) check(el);
        }
        return out.slice(0, 10);
    })()"""))
    if not hits:
        return []
    return [{
        "status": "REVIEW",
        "rule": "state-announcements",
        "audit": "unannounced-live-mutation",
        "where": hits[0],
        "places": hits,
        "observed": f"{len(hits)} visible error/toast/status element(s) appeared without live-region semantics",
        "expected": "asynchronous status messages and errors use role=\"status\"/\"alert\"/\"log\", aria-live or <output>",
        "next": "Wrap or annotate dynamically revealed error/status banners with role=\"status\" or role=\"alert\".",
    }]


async def _probe_persistence(page, evaluate, sampled, *, capture):
    """On local scripted pages with an empty search/filter input, verify reload preserves the entered query."""
    from playwright.async_api import Error
    info = await page.evaluate(_js_with_sel("""(() => {
        /*SEL_OF*/
        if (!document.querySelector('script')) return null;
        const q = 'input[type="search"], input[name*="filter" i], input[name*="search" i], input[id*="filter" i], input[id*="search" i]';
        for (const el of document.querySelectorAll(q)) {
            if (el.matches(':disabled') || el.readOnly || el.closest('[inert],[aria-hidden="true"]')) continue;
            if ((el.value || '').trim()) continue;
            const s = getComputedStyle(el);
            if (s.display === 'none' || s.visibility === 'hidden') continue;
            return { sel: selOf(el) };
        }
        return null;
    })()"""))
    if not info:
        return []
    probe_val = "dv-persist-check"
    findings = []
    try:
        await page.evaluate(f"""(() => {{
            const el = document.querySelector({json.dumps(info['sel'])});
            if (!el) return;
            el.value = {json.dumps(probe_val)};
            el.dispatchEvent(new Event('input', {{ bubbles: true }}));
            el.dispatchEvent(new Event('change', {{ bubbles: true }}));
        }})()""")
        await page.wait_for_timeout(100)
        await evaluate(_UNGUARD_NAVIGATION_JS)
        await page.reload(wait_until="domcontentloaded", timeout=15_000)
        await capture.wait_document()
        await page.wait_for_timeout(150)
        capture.check_document()
        kept = await page.evaluate(f"""(() => {{
            const el = document.querySelector({json.dumps(info['sel'])});
            const inVal = !!(el && el.value === {json.dumps(probe_val)});
            const inUrl = location.href.includes({json.dumps(probe_val)});
            return inVal || inUrl;
        }})()""")
        sampled.add("state-persistence")
        if not kept:
            findings.append({
                "status": "REVIEW",
                "rule": "state-persistence",
                "audit": "filter-not-persisted",
                "where": info["sel"],
                "observed": "search/filter input value was lost after page reload",
                "expected": "non-sensitive filters and search queries survive reloads and Back navigation",
                "next": "Sync non-sensitive search/filter state to URL parameters or sessionStorage/localStorage.",
            })
    except Error:
        capture.check_document()
        return []
    finally:
        try:
            await page.evaluate("""(() => {
                try { sessionStorage.clear(); } catch (e) {}
                try { localStorage.clear(); } catch (e) {}
            })()""")
        except Exception:
            pass
    return findings


async def _probe_broken_images(evaluate, *, page_origin: str):
    """Flag visible same-origin or data-URI <img> elements that failed to decode/load."""
    count, hits = await evaluate(f"""(() => {{
        /*SEL_OF*/
        const pageOrigin = {json.dumps(page_origin)};
        const out = [];
        let count = 0;
        // A replacement node can have the same path, ID and even broken
        // source. Only collapse repeats of the actual failed image.
        const seen = globalThis.__dvBrokenImages ??= new WeakMap();
        for (const img of document.querySelectorAll('img')) {{
            if (img.hidden || img.getAttribute('aria-hidden') === 'true' || img.closest('[hidden],[inert],[aria-hidden="true"]')) continue;
            // A broken picture can collapse to zero size but still have a
            // rendered box. Exclude suppressed subtrees, not collapsed boxes.
            if (!img.checkVisibility({{checkOpacity: true, checkVisibilityCSS: true, contentVisibilityAuto: true}})) continue;
            const r = img.getBoundingClientRect();
            const aw = parseFloat(img.getAttribute('width') || '');
            const ah = parseFloat(img.getAttribute('height') || '');
            if ((r.width > 0 && r.width <= 1) || (r.height > 0 && r.height <= 1) || aw <= 1 || ah <= 1) continue;
            const raw = (img.currentSrc || img.getAttribute('src') || '').trim();
            if (!raw) continue;
            const isData = /^data:/i.test(raw);
            let sameOrigin = false;
            if (!isData) {{
                try {{
                    const resolved = new URL(raw, document.baseURI);
                    sameOrigin = resolved.origin === pageOrigin;
                }} catch (e) {{
                    sameOrigin = true;
                }}
            }}
            if ((!isData && !sameOrigin) || !img.complete) continue;
            count++;
            if (img.naturalWidth > 0) {{
                seen.delete(img);
            }} else if (out.length < 20) {{
                const path = selOf(img), previous = seen.get(img);
                if (previous?.src === raw && previous.path === path) continue;
                seen.set(img, {{src: raw, path}});
                out.push(path);
            }}
        }}
        return [count, out];
    }})()""".replace("/*SEL_OF*/", _SEL_OF_JS))
    if not hits:
        return count, []
    return count, [{
        "status": "FAIL",
        "rule": "shape-text-alternatives",
        "audit": "broken-image-live",
        "where": hits[0],
        "places": hits,
        "observed": f"{len(hits)} visible image(s) failed to load or decode",
        "expected": "every visible same-origin or inline image loads with naturalWidth > 0",
        "next": "Fix the broken image path, asset URL, or inline SVG data URI so the image renders properly.",
    }]


async def _probe_aria_toggles_and_dead_buttons(page, evaluate, sampled):
    """Click sandboxed ARIA toggles and standalone buttons to detect hardcoded states, stub alerts, or no-ops."""
    findings = []
    safe_destructive = (
        r"\b(delete|remove|destroy|drop|reset|clear|purge|revoke|unsubscribe|"
        r"close|cancel|back|prev|previous|copy|print|download|export|share|"
        r"refresh|reload|dismiss|skip|pay|purchase|checkout|submit|send|"
        r"transfer|logout|sign\s*out)\b"
    )
    sig_js = """sel => {
        const el = document.activeElement;
        const clicked = sel ? document.querySelector(sel) : null;
        const active = el && el !== document.body && el !== document.documentElement && el !== clicked
            ? el.tagName + '#' + (el.id || '') : '';
        const aria = Array.from(document.querySelectorAll('[aria-expanded],[aria-pressed],[aria-selected],[aria-checked]'))
            .slice(0, 40)
            .map(n => [n.getAttribute('aria-expanded'), n.getAttribute('aria-pressed'), n.getAttribute('aria-selected'), n.getAttribute('aria-checked')].join(',')).join(';');
        const modal = !!document.querySelector('dialog[open],[role="dialog"][aria-modal="true"]');
        return [
            location.href,
            globalThis.__dvNavAttempts,
            document.body ? document.body.innerHTML.length : 0,
            document.querySelectorAll('*').length,
            modal ? '1' : '0',
            active,
            aria,
        ].join('|');
    }"""
    await page.evaluate("""(() => {
        globalThis.__dvOrigAlert = window.alert;
        globalThis.__dvAlerts = [];
        window.alert = msg => { globalThis.__dvAlerts.push(String(msg ?? '')); };
        globalThis.__dvProbeSubmits = 0;
        globalThis.__dvProbeSubmitGuard = e => { globalThis.__dvProbeSubmits++; e.preventDefault(); };
        document.addEventListener('submit', globalThis.__dvProbeSubmitGuard, true);
    })()""")
    try:
        # (a) Hardcoded ARIA toggles.
        toggles = await evaluate(f"""(() => {{
            /*SEL_OF*/
            const skipRe = new RegExp({json.dumps(safe_destructive)}, 'i');
            const q = '[aria-expanded],[aria-pressed],[role="switch"][aria-checked],[role="tab"][aria-selected="false"]';
            const out = [];
            for (const el of document.querySelectorAll(q)) {{
                if (el.matches(':disabled') || el.getAttribute('aria-disabled') === 'true' || el.closest('[inert],[aria-hidden="true"],a[href]')) continue;
                const s = getComputedStyle(el);
                if (s.display === 'none' || s.visibility === 'hidden' || parseFloat(s.opacity) === 0) continue;
                const r = el.getBoundingClientRect();
                if (r.width <= 1 || r.height <= 1) continue;
                const lbl = (el.innerText || el.getAttribute('aria-label') || el.title || '').trim();
                if (skipRe.test(lbl)) continue;
                let attr = '';
                if (el.hasAttribute('aria-expanded')) attr = 'aria-expanded';
                else if (el.hasAttribute('aria-pressed')) attr = 'aria-pressed';
                else if (el.getAttribute('role') === 'switch' && el.hasAttribute('aria-checked')) attr = 'aria-checked';
                else if (el.getAttribute('role') === 'tab' && el.getAttribute('aria-selected') === 'false') attr = 'aria-selected';
                if (!attr) continue;
                out.push({{ sel: selOf(el), attr, before: el.getAttribute(attr) }});
                if (out.length >= 6) break;
            }}
            return out;
        }})()""".replace("/*SEL_OF*/", _SEL_OF_JS))
        tested_sels = set()
        stale_hits = []
        alert_hits = []
        for item in toggles or ():
            sel, attr, before_val = item["sel"], item["attr"], item["before"]
            tested_sels.add(sel)
            try:
                url_before = await evaluate(_URL_STATE_JS)
                await page.evaluate("globalThis.__dvAlerts = [];")
                await page.locator(sel).first.click(timeout=2_000)
                await page.wait_for_timeout(80)
                alerts = await page.evaluate("globalThis.__dvAlerts.slice(0)")
                if await evaluate(_URL_STATE_JS) != url_before:
                    continue
                after_val = await evaluate(f"(() => {{ const el = document.querySelector({json.dumps(sel)}); return el ? el.getAttribute({json.dumps(attr)}) : null; }})()")
                if after_val is not None:
                    sampled.add("state-component-states")
                if alerts:
                    alert_hits.append(sel)
                elif after_val is not None and after_val == before_val:
                    stale_hits.append((sel, attr, before_val))
                elif after_val is not None and after_val != before_val and attr in ("aria-expanded", "aria-pressed", "aria-checked"):
                    try:
                        await page.locator(sel).first.click(timeout=2_000)
                        await page.wait_for_timeout(60)
                    except Exception:
                        pass
            except Exception:
                continue

        # (b) Stub alert() or silent no-op standalone <button type="button"> outside forms.
        buttons = await evaluate(f"""(() => {{
            /*SEL_OF*/
            const skipRe = new RegExp({json.dumps(safe_destructive)}, 'i');
            const skipSels = new Set({json.dumps(sorted(tested_sels))});
            const out = [];
            for (const el of document.querySelectorAll('button[type="button"]')) {{
                if (el.matches(':disabled') || el.getAttribute('aria-disabled') === 'true' || el.closest('form,[inert],[aria-hidden="true"]')) continue;
                if (el.hasAttribute('aria-expanded') || el.hasAttribute('aria-pressed') || el.hasAttribute('aria-controls') || el.hasAttribute('popovertarget')) continue;
                const s = getComputedStyle(el);
                if (s.display === 'none' || s.visibility === 'hidden' || parseFloat(s.opacity) === 0) continue;
                const r = el.getBoundingClientRect();
                if (r.width <= 1 || r.height <= 1) continue;
                const lbl = (el.innerText || el.getAttribute('aria-label') || el.title || '').trim();
                if (skipRe.test(lbl)) continue;
                const sel = selOf(el);
                if (skipSels.has(sel)) continue;
                out.push(sel);
                if (out.length >= 4) break;
            }}
            return out;
        }})()""".replace("/*SEL_OF*/", _SEL_OF_JS))
        noop_hits = []
        for sel in buttons or ():
            try:
                await evaluate("document.activeElement && document.activeElement !== document.body && document.activeElement.blur();")
                before_sig = await evaluate(f"({sig_js})({json.dumps(sel)})")
                await page.evaluate("globalThis.__dvAlerts = []; globalThis.__dvProbeSubmits = 0;")
                await page.locator(sel).first.click(timeout=2_000)
                await page.wait_for_timeout(80)
                res = await page.evaluate("({alerts: globalThis.__dvAlerts.slice(0), submits: globalThis.__dvProbeSubmits || 0})")
                after_sig = await evaluate(f"({sig_js})({json.dumps(sel)})")
                if res["alerts"]:
                    if sel not in alert_hits:
                        alert_hits.append(sel)
                elif res["submits"] == 0 and after_sig == before_sig:
                    noop_hits.append(sel)
            except Exception:
                continue

        if stale_hits:
            places = [s for s, _, _ in stale_hits]
            findings.append({
                "status": "REVIEW",
                "rule": "state-component-states",
                "audit": "stale-aria-state",
                "where": places[0],
                "places": places,
                "observed": f"{len(stale_hits)} interactive ARIA toggle(s) did not update {stale_hits[0][1]} (stayed {stale_hits[0][2]!r}) after click",
                "expected": "ARIA state attributes reflect the live control state after activation",
                "next": "Update aria-expanded, aria-pressed, aria-checked or aria-selected inside the click handler so assistive tech sees the change.",
            })
        if alert_hits:
            findings.append({
                "status": "FAIL",
                "rule": "state-dead-controls",
                "audit": "stub-alert-control",
                "where": alert_hits[0],
                "places": alert_hits,
                "observed": f"{len(alert_hits)} control(s) called window.alert() stub when clicked",
                "expected": "enabled controls perform real actions instead of placeholder alert() dialogs",
                "next": "Replace alert() stubs with the real state change, inline confirmation, or remove the placeholder control.",
            })
        if noop_hits:
            findings.append({
                "status": "REVIEW",
                "rule": "state-dead-controls",
                "audit": "dead-button-live",
                "where": noop_hits[0],
                "places": noop_hits,
                "observed": f"{len(noop_hits)} standalone <button type=\"button\"> control(s) produced no DOM, ARIA, focus or URL change when clicked",
                "expected": "enabled buttons perform a real action or explain why they are inactive",
                "next": "Wire the button click handler to a real state change or remove/disable the control.",
            })
    finally:
        try:
            await page.evaluate("""(() => {
                if (globalThis.__dvOrigAlert) {
                    window.alert = globalThis.__dvOrigAlert;
                    delete globalThis.__dvOrigAlert;
                }
                delete globalThis.__dvAlerts;
                if (globalThis.__dvProbeSubmitGuard) {
                    document.removeEventListener('submit', globalThis.__dvProbeSubmitGuard, true);
                    delete globalThis.__dvProbeSubmitGuard;
                }
                delete globalThis.__dvProbeSubmits;
            })()""")
        except Exception:
            pass
    return findings
