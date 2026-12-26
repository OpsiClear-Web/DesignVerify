"""Opt-in live interactive / SPA, real-media, forced-colors, and keyboard-focus runner."""
from __future__ import annotations

import asyncio
import base64
from collections import Counter
import json
import mimetypes
import os
from pathlib import Path
import re
from urllib.parse import quote, unquote, urlsplit

import yaml

import axcheck
import chrome
import lookcheck
import pagecheck
import pixelcheck
import policy


LIVE_RULES = frozenset({
    "state-keyboard",
    "state-focus-visible",
    "state-focus-order",
    "state-modal-focus",
    "state-focus-recovery",
    "state-no-focus-stealing",
    "time-layout-shift",
    "time-motion",
    "depth-effects",
    "state-dead-controls",
    "state-input-preservation",
    "state-character-shortcuts",
    "state-click-not-hover",
    "state-ime-composition",
    "state-boundary-data",
    "state-input-normalization",
    "state-persistence",
    "space-print-pagination",
    "time-audio-separation",
    "type-font-loading",
    "type-font-synthesis",
    "shape-interpolation-bounds",
    "state-component-states",
    "time-ephemeral-dwell",
    "state-direct-links",
})


def automation_sets():
    """Return canonical (pagecheck, lookcheck, livecheck) automated rule-ID sets."""
    return pagecheck.RULES, lookcheck.RULES, LIVE_RULES

_LIVE_SUFFIXES = (
    ".html", ".htm", ".css", ".js", ".mjs", ".json",
    ".woff2", ".woff", ".ttf", ".otf",
    ".png", ".jpg", ".jpeg", ".gif", ".webp", ".avif", ".svg", ".ico",
)
_MIME_MAP = {
    ".js": "application/javascript; charset=utf-8",
    ".mjs": "application/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".html": "text/html; charset=utf-8",
    ".htm": "text/html; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".avif": "image/avif",
    ".woff2": "font/woff2",
    ".woff": "font/woff",
    ".ttf": "font/ttf",
    ".otf": "font/otf",
}
_MAX_TAB_STOPS = 40
_MODAL_TAB_STOPS = 15
_LIVE_SECONDS = 120

_HAS_DARK_SCHEME_JS = """(() => {
    const meta = document.querySelector('meta[name=color-scheme i]');
    if (meta && /dark/i.test(meta.content || '')) return true;
    const scan = list => {
        for (const rule of list || []) {
            if (rule.cssText && /color-scheme\\s*:\\s*[^;]*dark|light-dark\\(|prefers-color-scheme\\s*:\\s*dark/i.test(rule.cssText)) return true;
            if (rule.cssRules && scan(rule.cssRules)) return true;
        }
        return false;
    };
    for (const sheet of document.styleSheets) {
        try { if (scan(sheet.cssRules)) return true; } catch (e) {}
    }
    return false;
})()"""

_HAS_FEATURE_JS = """feature => {
    const scan = list => {
        for (const rule of list || []) {
            if (rule.cssText && rule.cssText.includes(feature)) return true;
            if (rule.cssRules && scan(rule.cssRules)) return true;
        }
        return false;
    };
    for (const sheet of document.styleSheets) {
        try { if (scan(sheet.cssRules)) return true; } catch (e) {}
    }
    return false;
}"""


def _same_origin(req_url: str, origin: str) -> bool:
    parts = urlsplit(req_url)
    return f"{parts.scheme}://{parts.netloc}" == origin


def _open_live(target: str, root: str | None = None):
    """Open a local file (with sandboxed local assets), localhost HTTP, or public HTTPS URL."""
    lower = target.lower()
    if lower.startswith(("http://localhost", "http://127.0.0.1")):
        parts = urlsplit(target)
        if parts.scheme != "http" or parts.hostname not in ("localhost", "127.0.0.1"):
            raise pagecheck.Refused("Live HTTP mode allows only localhost or 127.0.0.1.")
        if root is not None:
            raise pagecheck.Refused("--root is for a page on this computer, not for an address.")
        return target, None, None
    if lower.startswith("https://"):
        if root is not None:
            raise pagecheck.Refused("--root is for a page on this computer, not for an address.")
        home = pagecheck._https(target)
        pagecheck._endpoint(home.hostname)
        return home.geturl(), None, None
    if re.match(r"[a-z][a-z0-9+.-]+:", target, re.I):
        raise pagecheck.Refused("Live mode accepts a local .html/.htm file, http://localhost, http://127.0.0.1, or public https://.")
    if Path(target).suffix.lower() not in (".htm", ".html"):
        raise pagecheck.Refused("Give the path of an .html or .htm file, or a valid live URL.")
    page = pagecheck.local_path(Path(target), (".htm", ".html"))
    folder, base = (Path(os.path.abspath(root)), pagecheck._HOST) if root is not None else (page.parent, pagecheck._LOCAL)
    if folder not in page.parents:
        raise pagecheck.Refused("The page isn't in the --root folder, or in a folder below it.")
    url = base + quote(page.relative_to(folder).as_posix())
    return url, folder, base


def load_steps(path: str | Path | None) -> list[dict]:
    """Load and validate an optional YAML list of interaction steps."""
    if path is None:
        return []
    file = pagecheck.local_path(Path(path), (".yaml", ".yml"))
    try:
        raw = yaml.safe_load(file.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as exc:
        raise ValueError(f"Could not read steps file: {exc}") from None
    if not isinstance(raw, list) or not raw:
        raise ValueError("Steps file must be a nonempty YAML list of steps.")
    allowed_keys = {"name", "click", "fill", "value", "press", "wait_ms"}
    steps = []
    for idx, item in enumerate(raw, 1):
        if not isinstance(item, dict):
            raise ValueError(f"Step #{idx}: expected a mapping.")
        extra = set(item) - allowed_keys
        if extra:
            raise ValueError(f"Step #{idx}: unknown key(s): {', '.join(sorted(extra))}")
        name = item.get("name")
        if not isinstance(name, str) or not name.strip():
            raise ValueError(f"Step #{idx}: missing nonempty name.")
        actions = [k for k in ("click", "fill", "press", "wait_ms") if k in item]
        if not actions:
            raise ValueError(f"Step #{idx} ({name}): needs at least one of click, fill, press or wait_ms.")
        if "fill" in item and not isinstance(item.get("value"), str):
            raise ValueError(f"Step #{idx} ({name}): fill requires a string value.")
        if "wait_ms" in item and (not isinstance(item["wait_ms"], (int, float)) or item["wait_ms"] < 0 or item["wait_ms"] > 10_000):
            raise ValueError(f"Step #{idx} ({name}): wait_ms must be between 0 and 10000.")
        steps.append(item)
    return steps


async def _settle(page, evaluate, wait_ms=150):
    try:
        await page.wait_for_load_state("networkidle", timeout=5000)
    except Exception:
        pass
    await evaluate("""(() => Promise.all([
        document.fonts ? document.fonts.ready.catch(() => {}) : Promise.resolve(),
        new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))
    ]))()""")
    if wait_ms > 0:
        await asyncio.sleep(wait_ms / 1000)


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

_FOCUSABLE_LIST_JS = _js_with_sel("""(() => {
    /*SEL_OF*/
    const q = 'a[href],button,input:not([type=hidden]),select,textarea,summary,[tabindex]:not([tabindex="-1"]),[role=button],[role=link]';
    const out = [];
    for (const el of document.querySelectorAll(q)) {
        if (el.disabled || el.closest('[inert],[aria-hidden="true"]')) continue;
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


async def _probe_forced_colors(send, evaluate):
    """Emulate forced-colors: active and flag forced-color-adjust: none or borderless controls."""
    findings = []
    await send("Emulation.setEmulatedMedia", {"features": [{"name": "forced-colors", "value": "active"}]})
    try:
        await evaluate("new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))")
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
                } else if (el.matches('button,[role=button]') && !el.disabled) {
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


async def _probe_reduced_motion(send, evaluate):
    """Emulate prefers-reduced-motion: reduce and flag running long/infinite animations."""
    await send("Emulation.setEmulatedMedia", {"features": [{"name": "prefers-reduced-motion", "value": "reduce"}]})
    try:
        await evaluate("new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))")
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


async def _probe_reduced_transparency(send, evaluate):
    """Emulate prefers-reduced-transparency: reduce and flag surviving backdrop-filter layers."""
    await send("Emulation.setEmulatedMedia", {"features": [{"name": "prefers-reduced-transparency", "value": "reduce"}]})
    try:
        await evaluate("new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))")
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


async def _probe_input_preservation(page, evaluate, *, is_local: bool):
    """Test whether submitting an incomplete local form wipes valid user input."""
    if not is_local:
        return []
    probe = await evaluate("""(() => {
        const forms = Array.from(document.querySelectorAll('form'));
        for (const form of forms) {
            const s = getComputedStyle(form);
            if (s.display === 'none' || s.visibility === 'hidden') continue;
            const fields = Array.from(form.querySelectorAll('input[type="text"],input[type="email"],input[type="search"],input:not([type])'))
                .filter(el => !el.disabled && !el.readOnly && getComputedStyle(el).display !== 'none' && getComputedStyle(el).visibility !== 'hidden');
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
        if after_val is not None and after_val != "dv-preserve-probe":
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


async def _probe_character_shortcuts(page, evaluate):
    """Flag bare single-character shortcuts active outside text fields without a visible remap/disable cue."""
    has_remap_cue = await evaluate("""(() => {
        const text = (document.body && document.body.innerText || '').slice(0, 8000);
        return /\\b(remap|disable\\s+shortcuts|keyboard\\s+shortcuts?\\s+off|turn\\s+off\\s+shortcuts)\\b/i.test(text);
    })()""")
    if has_remap_cue:
        return []
    await evaluate("document.activeElement && document.activeElement !== document.body && document.activeElement.blur();")
    before = await evaluate("""(() => ({
        url: location.href,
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
            url: location.href,
            dom: (document.body ? document.body.innerHTML.length : 0) + ':' + document.querySelectorAll('*').length,
            modal: !!document.querySelector('dialog[open],[role="dialog"][aria-modal="true"]'),
        }))()""")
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


_STATE_CONTRAST_MEASURE_JS = """sel => {
    const el = document.querySelector(sel);
    if (!el) return null;
    const parseColor = str => {
        const m = (str || '').match(/rgba?\\(\\s*([\\d.]+)[,\\s]+([\\d.]+)[,\\s]+([\\d.]+)(?:[,\\s/]+([\\d.]+))?\\s*\\)/i);
        if (!m) return null;
        return [Number(m[1]), Number(m[2]), Number(m[3]), m[4] === undefined ? 1 : Number(m[4])];
    };
    const lin = c => {
        const v = c / 255;
        return v <= 0.04045 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4);
    };
    const lum = ([r, g, b]) => 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b);
    const ratio = (c1, c2) => {
        const l1 = lum(c1), l2 = lum(c2);
        return (Math.max(l1, l2) + 0.05) / (Math.min(l1, l2) + 0.05);
    };
    const s = getComputedStyle(el);
    if (s.backgroundImage && s.backgroundImage !== 'none') return null;
    const fg = parseColor(s.color);
    if (!fg || fg[3] < 0.99) return null;
    let bg = null;
    for (let cur = el; cur && cur.nodeType === 1; cur = cur.parentElement) {
        const cs = getComputedStyle(cur);
        if (cs.backgroundImage && cs.backgroundImage !== 'none') return null;
        const c = parseColor(cs.backgroundColor);
        if (c && c[3] >= 0.99) { bg = c; break; }
        if (c && c[3] > 0) return null;
    }
    if (!bg) bg = [255, 255, 255, 1];
    const px = parseFloat(s.fontSize) || 16;
    const wt = parseFloat(s.fontWeight) || 400;
    const limit = (px >= 24 || (px >= 18.66 && wt >= 700)) ? 3.0 : 4.5;
    return {
        fg: s.color,
        bg: bg.slice(0, 3).join(','),
        ratio: Number(ratio(fg, bg).toFixed(4)),
        limit,
    };
}"""


async def _probe_state_contrast(page, evaluate):
    """Measure hover and focus contrast drops on up to 12 interactive controls with solid opaque backgrounds."""
    controls = await evaluate(_js_with_sel("""(() => {
        /*SEL_OF*/
        const q = 'a[href],button,[role="button"]';
        const out = [];
        for (const el of document.querySelectorAll(q)) {
            if (el.disabled || el.closest('[inert],[aria-hidden="true"]')) continue;
            const s = getComputedStyle(el);
            if (s.display === 'none' || s.visibility === 'hidden' || parseFloat(s.opacity) === 0) continue;
            const r = el.getBoundingClientRect();
            if (r.width <= 1 || r.height <= 1) continue;
            if (!(el.innerText || '').trim()) continue;
            out.push(selOf(el));
            if (out.length >= 12) break;
        }
        return out;
    })()"""))
    if not controls:
        return []
    findings = []
    seen = set()
    await evaluate("""(() => {
        window.__dvContrastSubmitGuard = e => { e.preventDefault(); };
        document.addEventListener('submit', window.__dvContrastSubmitGuard, true);
    })()""")
    try:
        for sel in controls:
            rest = await evaluate(f"({_STATE_CONTRAST_MEASURE_JS})({json.dumps(sel)})")
            if not rest:
                continue
            for state_name in ("focus", "hover"):
                if state_name == "focus":
                    try:
                        await evaluate(f"(() => {{ const el = document.querySelector({json.dumps(sel)}); if (el) el.focus({{preventScroll: true}}); }})()")
                        await evaluate("new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))")
                    except Exception:
                        continue
                else:
                    try:
                        await page.locator(sel).first.hover(timeout=1_000)
                        await evaluate("new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))")
                    except Exception:
                        continue
                cur = await evaluate(f"({_STATE_CONTRAST_MEASURE_JS})({json.dumps(sel)})")
                if state_name == "focus":
                    try:
                        await evaluate("document.activeElement && document.activeElement !== document.body && document.activeElement.blur();")
                    except Exception:
                        pass
                if not cur:
                    continue
                if cur["fg"] == rest["fg"] and cur["bg"] == rest["bg"]:
                    continue
                if cur["ratio"] < cur["limit"] and (sel, state_name) not in seen:
                    seen.add((sel, state_name))
                    findings.append({
                        "status": "FAIL",
                        "rule": "color-contrast",
                        "audit": "state-contrast-drop",
                        "where": sel,
                        "state": state_name,
                        "observed": f"{state_name} contrast dropped from {rest['ratio']:.2f}:1 to {cur['ratio']:.2f}:1 (limit {cur['limit']:.1f}:1)",
                        "expected": f"contrast stays at least {cur['limit']:.1f}:1 in {state_name} state",
                        "next": f"Adjust foreground or background colours for :{state_name} so contrast remains >= {cur['limit']:.1f}:1.",
                    })
    finally:
        try:
            await evaluate("""(() => {
                if (window.__dvContrastSubmitGuard) {
                    document.removeEventListener('submit', window.__dvContrastSubmitGuard, true);
                    delete window.__dvContrastSubmitGuard;
                }
                document.activeElement && document.activeElement !== document.body && document.activeElement.blur();
            })()""")
            await page.mouse.move(0, 0)
        except Exception:
            pass
    return findings


async def _probe_keyboard(page, send, evaluate):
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


async def _probe_click_not_hover(page, evaluate):
    """Verify hovering or focusing controls does not trigger navigation or form submission."""
    controls = await evaluate(_js_with_sel("""(() => {
        /*SEL_OF*/
        const q = 'button,a[href],[role="button"],input:not([type=hidden])';
        const out = [];
        for (const el of document.querySelectorAll(q)) {
            if (el.disabled || el.closest('[inert],[aria-hidden="true"]')) continue;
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
    start_url = await evaluate("location.href")
    await evaluate("""(() => {
        window.__dvHoverSubmits = 0;
        window.__dvHoverSubmitGuard = e => { window.__dvHoverSubmits++; e.preventDefault(); };
        document.addEventListener('submit', window.__dvHoverSubmitGuard, true);
    })()""")
    findings = []
    seen = set()
    try:
        for sel in controls:
            await evaluate("window.__dvHoverSubmits = 0;")
            try:
                await evaluate(f"(() => {{ const el = document.querySelector({json.dumps(sel)}); if (el) el.focus({{preventScroll: true}}); }})()")
                await page.wait_for_timeout(50)
            except Exception:
                pass
            submits = await evaluate("window.__dvHoverSubmits || 0")
            cur_url = await evaluate("location.href")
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
            except Exception:
                continue
            submits = await evaluate("window.__dvHoverSubmits || 0")
            cur_url = await evaluate("location.href")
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


async def _probe_ime_composition(page, evaluate, *, is_local: bool):
    """Verify synthetic IME composition Enter (isComposing=true) does not submit forms or fire commands."""
    if not is_local:
        return []
    fields = await evaluate(_js_with_sel("""(() => {
        /*SEL_OF*/
        const q = 'input[type="text"],input[type="search"],input[type="email"],input:not([type]),textarea';
        const out = [];
        for (const el of document.querySelectorAll(q)) {
            if (el.disabled || el.readOnly || el.closest('[inert],[aria-hidden="true"]')) continue;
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
    start_url = await evaluate("location.href")
    start_modal = await evaluate(_OPEN_MODAL_JS)
    await evaluate("""(() => {
        window.__dvImeSubmits = 0;
        window.__dvImeSubmitGuard = e => { window.__dvImeSubmits++; e.preventDefault(); };
        document.addEventListener('submit', window.__dvImeSubmitGuard, true);
    })()""")
    findings = []
    try:
        for sel in fields:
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
            cur_url = await evaluate("location.href")
            cur_modal = await evaluate(_OPEN_MODAL_JS)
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


async def _probe_boundary_data(evaluate, *, is_local: bool):
    """Inject a long unbroken identifier into the first text input and verify adjacent actions stay reachable."""
    if not is_local:
        return []
    info = await evaluate(_js_with_sel("""(() => {
        const q = 'input[type="text"],input[type="search"],input:not([type])';
        for (const el of document.querySelectorAll(q)) {
            if (el.disabled || el.readOnly || el.closest('[inert],[aria-hidden="true"]')) continue;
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


async def _probe_input_normalization(evaluate, *, is_local: bool):
    """Verify valid whitespace/hyphen variants are accepted on email/tel fields."""
    if not is_local:
        return []
    candidate = await evaluate(_js_with_sel("""(() => {
        /*SEL_OF*/
        for (const el of document.querySelectorAll('input[type="email"], input[type="tel"]')) {
            if (el.disabled || el.readOnly || el.closest('[inert],[aria-hidden="true"]')) continue;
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
            if (!el) return true;
            el.value = {json.dumps(sample)};
            el.dispatchEvent(new Event('input', {{ bubbles: true }}));
            el.dispatchEvent(new Event('change', {{ bubbles: true }}));
            el.dispatchEvent(new Event('blur', {{ bubbles: true }}));
            return el.checkValidity();
        }})()""")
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


async def _probe_print_pagination(page, evaluate):
    """Emulate print media and flag horizontal overflow or unhidden fixed/sticky chrome."""
    findings = []
    await page.emulate_media(media="print")
    try:
        await _settle(page, evaluate, wait_ms=60)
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
        await _settle(page, evaluate, wait_ms=40)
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


_EPHEMERAL_OBSERVER_JS = """(() => {
    if (globalThis.__dvEphemeral) return;
    const state = { records: new Map(), seq: 0, lastInputAt: -Infinity };
    globalThis.__dvEphemeral = state;
    const onInput = () => { if (!globalThis.__dvSyntheticInput) state.lastInputAt = performance.now(); };
    document.addEventListener('pointerdown', onInput, true);
    document.addEventListener('keydown', onInput, true);
    const sel = '[role="status"],[role="alert"],[aria-live],.toast,.snackbar,[data-toast]';
    const shown = el => {
        if (!el || !el.isConnected || el.hidden) return false;
        const s = getComputedStyle(el);
        if (s.display === 'none' || s.visibility === 'hidden' || parseFloat(s.opacity) === 0) return false;
        const r = el.getBoundingClientRect();
        return r.width > 0 && r.height > 0 && (el.innerText || '').trim().length > 0;
    };
    const pathOf = el => {
        if (!el || el.nodeType !== 1) return 'document';
        if (el.id) return '#' + el.id;
        return el.tagName.toLowerCase() + (el.classList.length ? '.' + el.classList[0] : '');
    };
    const check = el => {
        if (!el || el.nodeType !== 1) return;
        const now = performance.now();
        const rec = state.records.get(el);
        if (shown(el)) {
            if (!rec) {
                const txt = (el.innerText || '').trim();
                const role = (el.getAttribute('role') || '').toLowerCase();
                state.records.set(el, {
                    id: ++state.seq,
                    sel: pathOf(el),
                    shownAt: now,
                    hiddenAt: null,
                    words: txt ? txt.split(/\\s+/).length : 0,
                    isAlert: role === 'alert' || (el.getAttribute('aria-live') || '').toLowerCase() === 'assertive',
                    hasUndo: /\\bundo\\b/i.test(txt),
                    dismissedByUser: false,
                });
            }
        } else if (rec && rec.hiddenAt === null) {
            rec.hiddenAt = now;
            rec.dismissedByUser = (now - state.lastInputAt) <= 200;
        }
    };
    const scanAll = () => {
        for (const el of document.querySelectorAll(sel)) check(el);
        for (const el of state.records.keys()) {
            if (!el.isConnected) {
                const rec = state.records.get(el);
                if (rec && rec.hiddenAt === null) {
                    const now = performance.now();
                    rec.hiddenAt = now;
                    rec.dismissedByUser = (now - state.lastInputAt) <= 200;
                }
            } else {
                check(el);
            }
        }
    };
    const obs = new MutationObserver(scanAll);
    const start = () => {
        if (!document.documentElement) return;
        obs.observe(document.documentElement, { childList: true, subtree: true, attributes: true, attributeFilter: ['hidden', 'class', 'style', 'role', 'aria-live'], characterData: true });
        scanAll();
    };
    if (document.documentElement) start();
    else document.addEventListener('DOMContentLoaded', start, { once: true });
    globalThis.__dvEphemeralScan = scanAll;
})();"""


async def _probe_component_states(page, evaluate):
    """Flag custom-styled buttons whose :active visual signature equals :hover."""
    candidates = await evaluate(_js_with_sel("""(() => {
        /*SEL_OF*/
        const out = [];
        const sig = el => {
            const s = getComputedStyle(el);
            return [s.backgroundColor, s.borderColor, s.color, s.boxShadow, s.transform, s.outlineColor, s.opacity, s.filter].join('|');
        };
        for (const el of document.querySelectorAll('button:not(:disabled),[role="button"]:not([aria-disabled="true"])')) {
            if (out.length >= 6) break;
            if (el.closest('[inert],[aria-hidden="true"]')) continue;
            const s = getComputedStyle(el);
            if (s.display === 'none' || s.visibility === 'hidden' || s.pointerEvents === 'none') continue;
            const r = el.getBoundingClientRect();
            if (r.width < 12 || r.height < 12 || r.top < 0 || r.left < 0 || r.bottom > window.innerHeight || r.right > window.innerWidth) continue;
            const hasBg = s.backgroundColor && s.backgroundColor !== 'rgba(0, 0, 0, 0)' && s.backgroundColor !== 'transparent';
            const hasBorder = ['Top', 'Right', 'Bottom', 'Left'].some(side => parseFloat(s['border' + side + 'Width']) > 0);
            const authorStyled = s.appearance === 'none' || s.webkitAppearance === 'none' || hasBg || hasBorder;
            if (!authorStyled) continue;
            out.push({ sel: selOf(el), cx: Math.round(r.left + r.width / 2), cy: Math.round(r.top + r.height / 2), rest: sig(el) });
        }
        return out;
    })()"""))
    if not candidates:
        return []
    sig_js = """sel => {
        const el = document.querySelector(sel);
        if (!el) return null;
        const s = getComputedStyle(el);
        return [s.backgroundColor, s.borderColor, s.color, s.boxShadow, s.transform, s.outlineColor, s.opacity, s.filter].join('|');
    }"""
    same_hits = []
    await page.evaluate("globalThis.__dvSyntheticInput = true")
    await evaluate("""(() => {
        const block = e => { e.preventDefault(); e.stopImmediatePropagation(); };
        globalThis.__dvBlockClick = block;
        window.addEventListener('click', block, true);
        window.addEventListener('submit', block, true);
    })()""")
    try:
        for item in candidates:
            sel = item["sel"]
            await page.mouse.move(item["cx"], item["cy"])
            await page.wait_for_timeout(30)
            hover_sig = await evaluate(f"({sig_js})({json.dumps(sel)})")
            if hover_sig is None:
                continue
            await page.mouse.down()
            try:
                await page.wait_for_timeout(30)
                active_sig = await evaluate(f"({sig_js})({json.dumps(sel)})")
            finally:
                try:
                    await page.mouse.move(0, 0)
                except Exception:
                    pass
                await page.mouse.up()
            if active_sig is not None and active_sig == hover_sig:
                same_hits.append(sel)
    finally:
        try:
            await page.mouse.move(0, 0)
        except Exception:
            pass
        try:
            await page.evaluate("globalThis.__dvSyntheticInput = false")
        except Exception:
            pass
        try:
            await evaluate("""(() => {
                if (globalThis.__dvBlockClick) {
                    window.removeEventListener('click', globalThis.__dvBlockClick, true);
                    window.removeEventListener('submit', globalThis.__dvBlockClick, true);
                    delete globalThis.__dvBlockClick;
                }
            })()""")
        except Exception:
            pass
    if not same_hits:
        return []
    return [{
        "status": "REVIEW",
        "rule": "state-component-states",
        "audit": "active-same-as-hover",
        "where": same_hits[0],
        "places": same_hits,
        "observed": f"{len(same_hits)} custom-styled button(s) look identical in :hover and :active states",
        "expected": "pressed (:active) buttons look distinct from hovered-only buttons",
        "next": "Add a distinct :active style (e.g. background shift, border weight, inset shadow or transform) on interactive buttons.",
    }]


async def _probe_ephemeral_dwell(page, *, wait_budget_ms: int = 600):
    """Flag auto-dismissed alerts or ephemeral notices vanishing faster than 1500 + 250*words ms (4000 ms for Undo)."""
    info = await page.evaluate("""(() => {
        if (!globalThis.__dvEphemeral) return null;
        globalThis.__dvEphemeralScan?.();
        const now = performance.now();
        let youngActive = false;
        for (const rec of globalThis.__dvEphemeral.records.values()) {
            if (rec.hiddenAt === null && (now - rec.shownAt) < 1500) {
                youngActive = true;
                break;
            }
        }
        return { youngActive, count: globalThis.__dvEphemeral.records.size };
    })()""")
    if not info or info["count"] == 0:
        return []
    if info["youngActive"] and wait_budget_ms > 0:
        waited = 0
        while waited < wait_budget_ms:
            await page.wait_for_timeout(100)
            waited += 100
            still_young = await page.evaluate("""(() => {
                globalThis.__dvEphemeralScan?.();
                for (const rec of globalThis.__dvEphemeral.records.values()) {
                    if (rec.hiddenAt === null) return true;
                }
                return false;
            })()""")
            if not still_young:
                break
    records = await page.evaluate("""(() => {
        if (!globalThis.__dvEphemeral) return [];
        globalThis.__dvEphemeralScan?.();
        const out = [];
        for (const rec of globalThis.__dvEphemeral.records.values()) {
            if (rec.reported || rec.hiddenAt === null || rec.dismissedByUser) continue;
            const dwell = rec.hiddenAt - rec.shownAt;
            if (dwell < 50) continue;
            rec.reported = true;
            out.push({ sel: rec.sel, dwell: Math.round(dwell), words: rec.words, isAlert: rec.isAlert, hasUndo: rec.hasUndo });
        }
        return out;
    })()""")
    findings = []
    for rec in records or ():
        floor_ms = max(4000 if rec["hasUndo"] else 0, 1500 + 250 * int(rec["words"]))
        if rec["isAlert"]:
            findings.append({
                "status": "REVIEW",
                "rule": "time-ephemeral-dwell",
                "audit": "auto-dismissed-error",
                "where": rec["sel"],
                "observed": f"alert/assertive notice auto-dismissed after {rec['dwell']} ms without user dismissal",
                "expected": "errors and recovery instructions remain visible until dismissed or resolved",
                "next": "Keep error and assertive alert notices open until the user explicitly dismisses or fixes them.",
            })
        elif rec["dwell"] < floor_ms:
            findings.append({
                "status": "REVIEW",
                "rule": "time-ephemeral-dwell",
                "audit": "ephemeral-dwell-too-short",
                "where": rec["sel"],
                "observed": f"ephemeral notice ({rec['words']} words) vanished after {rec['dwell']} ms (floor {floor_ms} ms)",
                "expected": f"at least {floor_ms} ms dwell (1500 ms + 250 ms/word; 4000 ms for Undo) and pause on hover/focus",
                "next": "Increase toast auto-dismiss duration and pause the timer on pointer hover and keyboard focus.",
            })
    return findings


async def _probe_direct_links(page, evaluate, *, is_local: bool, has_steps: bool):
    """Flag tab switches that change active tabpanel content without updating URL state."""
    if not is_local or has_steps:
        return []
    info = await evaluate(_js_with_sel("""(() => {
        /*SEL_OF*/
        if (!document.querySelector('script')) return null;
        for (const list of document.querySelectorAll('[role="tablist"]')) {
            const tabs = Array.from(list.querySelectorAll('[role="tab"]')).filter(el => {
                const s = getComputedStyle(el);
                return s.display !== 'none' && s.visibility !== 'hidden' && !el.disabled && !el.closest('[inert]');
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
    url_before = page.url
    findings = []
    try:
        await page.locator(info["otherSel"]).first.click(timeout=3_000)
        await _settle(page, evaluate, wait_ms=80)
        after = await evaluate("""(() => Array.from(document.querySelectorAll('[role="tabpanel"]')).map(p => {
            const s = getComputedStyle(p);
            return (p.hidden || s.display === 'none' || s.visibility === 'hidden' ? '0' : '1') + ':' + (p.innerText || '').slice(0, 80);
        }).join('|'))()""")
        url_after = page.url
        if after != info["before"] and url_after == url_before:
            findings.append({
                "status": "REVIEW",
                "rule": "state-direct-links",
                "audit": "tab-view-without-url-state",
                "where": info["otherSel"],
                "observed": f"switching tab changed tabpanel content without updating URL ({url_after})",
                "expected": "primary view switches update the URL hash, query or path so links restore the view",
                "next": "Sync active tab/view state with location.hash, query parameters or History API pushState/replaceState.",
            })
    except Exception:
        return []
    finally:
        try:
            await page.locator(info["activeSel"]).first.click(timeout=3_000)
            await _settle(page, evaluate, wait_ms=60)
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


async def _probe_persistence(page, *, is_local: bool, has_steps: bool):
    """On local scripted pages with an empty search/filter input, verify reload preserves the entered query."""
    if not is_local or has_steps:
        return []
    info = await page.evaluate(_js_with_sel("""(() => {
        /*SEL_OF*/
        if (!document.querySelector('script')) return null;
        const q = 'input[type="search"], input[name*="filter" i], input[name*="search" i], input[id*="filter" i], input[id*="search" i]';
        for (const el of document.querySelectorAll(q)) {
            if (el.disabled || el.readOnly || el.closest('[inert],[aria-hidden="true"]')) continue;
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
        await page.reload(wait_until="domcontentloaded", timeout=15_000)
        await page.wait_for_timeout(150)
        kept = await page.evaluate(f"""(() => {{
            const el = document.querySelector({json.dumps(info['sel'])});
            const inVal = !!(el && el.value === {json.dumps(probe_val)});
            const inUrl = location.href.includes({json.dumps(probe_val)});
            return inVal || inUrl;
        }})()""")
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
    except Exception:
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


async def _observe_state(page, send, evaluate, bounds, *, touch=False, pixels=True,
                         run_dark=False, run_looks=False, looks=()):
    """Run samplePage + pixel contrast + spacing + 200% zoom + 320px reflow (plus optional dark & lookcheck) on the live DOM."""
    async def sample(**options):
        return await evaluate(f"samplePage(globalThis, {json.dumps(options | {'live': True})})")

    async def capture_screens(scheme, *, captions=True):
        screens_out, px_out = [], []
        while True:
            shot = await sample(floor=bounds["target_px"], pixels=pixels, captions=captions)
            if pixels:
                px_out.extend(await pagecheck.capture_pixel_runs(send, evaluate, shot, scheme, bounds, False))
            screens_out.append(shot)
            if not await sample(advance=True):
                break
            if len(screens_out) >= pagecheck._SCREENS:
                screens_out[-1]["missing"].append(["document", "length"])
                break
            await _settle(page, evaluate, wait_ms=50)
        return screens_out, px_out

    async def sample_look(unstyled):
        facts = await evaluate("sampleLook(globalThis)")
        return facts | dict(unstyled=unstyled, unscripted=False)

    async def judge_look(facts, **options):
        options = json.dumps(options | dict(limits=policy.LIMITS))
        return await evaluate(f"judgeLook({json.dumps(facts)}, {options})")

    await evaluate("window.scrollTo({top: 0, behavior: 'instant'})")
    await _settle(page, evaluate, wait_ms=50)
    day = await sample_look(False) if run_looks else None
    light, pixel_runs = await capture_screens("light")
    unstyled = any(code == "styles" for screen in light for _, code in screen["missing"])
    if day is not None and unstyled:
        day["unstyled"] = True

    await evaluate("window.scrollTo({top: 0, behavior: 'instant'})")
    spacing = await sample(spacing=True)
    zoom = await sample(zoom=True)
    await page.set_viewport_size({"width": 320, "height": 800})
    await _settle(page, evaluate, wait_ms=80)
    reflow = await sample(reflow=True)
    await page.set_viewport_size({"width": 568, "height": 320})
    await _settle(page, evaluate, wait_ms=80)
    orientation = await sample(reflow=True)
    await page.set_viewport_size({"width": 1280, "height": 800})
    await _settle(page, evaluate, wait_ms=80)

    asked = {}
    if run_looks and day is not None and "glass" in looks and day["layers"]:
        for name, feature, value in pagecheck._REQUESTS:
            solid = day
            if await evaluate(f"({_HAS_FEATURE_JS})({json.dumps(feature)})"):
                await send("Emulation.setEmulatedMedia", {"features": [{"name": feature, "value": value}]})
                try:
                    await evaluate("window.scrollTo({top: 0, behavior: 'instant'})")
                    await _settle(page, evaluate, wait_ms=50)
                    solid = await sample_look(unstyled)
                finally:
                    await send("Emulation.setEmulatedMedia", {"features": []})
                    await _settle(page, evaluate, wait_ms=50)
            asked[name] = dict(layers=solid["layers"])

    dark, night = None, None
    if run_dark and await evaluate(_HAS_DARK_SCHEME_JS):
        await page.emulate_media(color_scheme="dark")
        try:
            await evaluate("window.scrollTo({top: 0, behavior: 'instant'})")
            await _settle(page, evaluate, wait_ms=80)
            if run_looks:
                night = await sample_look(unstyled)
            dark, dark_pixels = await capture_screens("dark", captions=False)
            pixel_runs.extend(dark_pixels)
        finally:
            await page.emulate_media(color_scheme="light")
            await evaluate("window.scrollTo({top: 0, behavior: 'instant'})")
            await _settle(page, evaluate, wait_ms=50)

    samples = dict(light=light, dark=dark, reflow=reflow, orientation=orientation, spacing=spacing, zoom=zoom, whole=True)
    report = await evaluate(f"judgePage({json.dumps(samples)}, {json.dumps(bounds)})")
    pagecheck._recheck(samples, report, bounds)
    pagecheck.merge_pixel_runs(report, pixel_runs, bounds)

    has, faces = [], []
    if run_looks and day is not None:
        faces = [(day, await judge_look(day, claims=[name for name in looks if name != "dark" or not night], asked=asked))]
        if night is not None:
            faces.append((night, await judge_look(night, claims=list(looks))))
        has = await evaluate(f"pageLooks({', '.join(json.dumps(judged) for _, judged in faces)})")
        if not all(lookcheck.agrees(*face) for face in faces):
            raise ValueError(pagecheck._DISAGREE)
        pagecheck._hold_to_claims(report, faces, looks)

    return report, pixel_runs, has, faces, dark is not None


async def _inspect_live_async(target, bounds, *, touch=False, root=None, steps=(), browser=None, looks=()):
    from playwright.async_api import Error, async_playwright

    url, folder, base = _open_live(target, root)
    playwright = None
    owns_browser = browser is None
    context = None
    try:
        if owns_browser:
            playwright = await async_playwright().start()
            try:
                browser = await chrome.launch(playwright, offline=folder is not None)
            except Error:
                raise ValueError("Google Chrome didn't start, so nothing was measured.") from None
        context = await browser.new_context(
            java_script_enabled=True,
            accept_downloads=False,
            has_touch=touch,
            color_scheme="light",
            viewport={"width": 1280, "height": 800},
        )
        if folder is not None:
            async def serve_local(route):
                req_url = route.request.url
                if not req_url.startswith(base):
                    await route.abort()
                    return
                rel = unquote(urlsplit(req_url).path[len(urlsplit(base).path):], errors="strict")
                if "\\" in rel or ":" in rel or any(not p or p.endswith((".", " ")) for p in rel.split("/")):
                    await route.abort()
                    return
                try:
                    file = pagecheck.local_path(folder / rel, _LIVE_SUFFIXES)
                    data = file.read_bytes()
                    ctype = _MIME_MAP.get(file.suffix.lower()) or mimetypes.guess_type(file.name)[0] or "application/octet-stream"
                    await route.fulfill(body=data, content_type=ctype)
                except (OSError, ValueError):
                    await route.abort()
            await context.route("**/*", serve_local)
        else:
            origin = f"{urlsplit(url).scheme}://{urlsplit(url).netloc}"
            async def serve_remote(route):
                if _same_origin(route.request.url, origin):
                    await route.continue_()
                else:
                    await route.abort()
            await context.route("**/*", serve_remote)

        page = await context.new_page()
        # Auto-close unexpected popups spawned after the main page exists.
        context.on("page", lambda popup: asyncio.create_task(popup.close()) if popup is not page else None)
        await page.add_init_script(_EPHEMERAL_OBSERVER_JS)
        send = (await context.new_cdp_session(page)).send
        await page.goto(url, wait_until="domcontentloaded", timeout=30_000)
        frame = (await send("Page.getFrameTree"))["frameTree"]["frame"]["id"]
        world = (await send("Page.createIsolatedWorld", {"frameId": frame}))["executionContextId"]

        async def evaluate(expression):
            result = await send("Runtime.evaluate", dict(expression=expression, contextId=world, returnByValue=True, awaitPromise=True))
            if "exceptionDetails" in result:
                raise ValueError("DesignVerify could not evaluate the live page.")
            return result["result"].get("value")

        async def inject():
            await evaluate("\n".join(Path(__file__).with_name(name).read_text(encoding="utf-8") for name in pagecheck._SCRIPTS))

        names_map = {}

        async def record_names(places):
            todo = sorted({p for p in places if p not in names_map})
            if not todo:
                return
            named = await evaluate(f"samplePage(globalThis, {{names: {json.dumps(todo)}}})")
            for place, name in zip(todo, named):
                names_map[place] = name

        def places_of(rows):
            return {p for row in rows for p in row.get("places") or [row["where"]]}

        await _settle(page, evaluate, wait_ms=200)
        await inject()
        report, pixel_runs, has_looks, faces, had_dark = await _observe_state(
            page, send, evaluate, bounds, touch=touch, pixels=True,
            run_dark=True, run_looks=True, looks=looks,
        )
        # Replace static "keyboard interaction not exercised" placeholder with real live probes.
        report["findings"] = [
            f for f in report["findings"]
            if not (f["rule"] == "state-focus-visible" and f["observed"] == "keyboard interaction not exercised")
        ]
        is_local = folder is not None or url.lower().startswith(("http://localhost", "http://127.0.0.1"))
        for probe in (
            lambda: _probe_ephemeral_dwell(page),
            lambda: _probe_forced_colors(send, evaluate),
            lambda: _probe_keyboard(page, send, evaluate),
            lambda: _probe_layout_shift(evaluate),
            lambda: _probe_reduced_motion(send, evaluate),
            lambda: _probe_reduced_transparency(send, evaluate),
            lambda: _probe_dead_controls(evaluate),
            lambda: _probe_character_shortcuts(page, evaluate),
            lambda: _probe_input_preservation(page, evaluate, is_local=is_local),
            lambda: _probe_click_not_hover(page, evaluate),
            lambda: _probe_ime_composition(page, evaluate, is_local=is_local),
            lambda: _probe_boundary_data(evaluate, is_local=is_local),
            lambda: _probe_input_normalization(evaluate, is_local=is_local),
            lambda: _probe_state_contrast(page, evaluate),
            lambda: _probe_print_pagination(page, evaluate),
            lambda: _probe_audio_exclusivity(evaluate),
            lambda: _probe_font_loading_and_synthesis(evaluate),
            lambda: _probe_svg_interpolation(evaluate),
            lambda: _probe_component_states(page, evaluate),
            lambda: _probe_direct_links(page, evaluate, is_local=is_local, has_steps=bool(steps)),
        ):
            report["findings"].extend(await probe())
        axcheck.merge_ax_findings(report, await axcheck.inspect_ax_tree(send))

        await record_names(
            places_of(report["findings"])
            | places_of(row for _, judged in faces for row in judged["findings"])
            | {row["id"] for row in pixel_runs}
        )
        # Run reload-based persistence probe after isolated-world evaluations finish.
        persist_findings = await _probe_persistence(page, is_local=is_local, has_steps=bool(steps))
        if persist_findings:
            report["findings"].extend(persist_findings)
            for pf in persist_findings:
                names_map.setdefault(pf["where"], pf["where"])

        seen_keys = {(f["rule"], f.get("audit", ""), f["where"]) for f in report["findings"]}
        state_names = ["initial"]
        for step in steps:
            state_names.append(step["name"])
            if "click" in step:
                try:
                    await page.locator(step["click"]).first.focus(timeout=2_000)
                except Exception:
                    pass
            had_focus = await evaluate("""(() => {
                const el = document.activeElement;
                const ok = !!(el && el !== document.body && el !== document.documentElement);
                globalThis.__dvPrevEl = ok ? el : null;
                return ok;
            })()""")
            prev_sel = (await evaluate(_ACTIVE_JS) or {}).get("sel") if had_focus else None
            if prev_sel:
                await record_names([prev_sel])
            if "click" in step:
                tab_url_before = page.url
                clicked_is_tab = await evaluate(f"""(() => {{
                    const el = document.querySelector({json.dumps(step['click'])});
                    return !!(el && el.getAttribute('role') === 'tab');
                }})()""")
                await page.locator(step["click"]).first.click(timeout=10_000)
            else:
                clicked_is_tab = False
                tab_url_before = ""
            if "fill" in step:
                await page.locator(step["fill"]).first.fill(step["value"], timeout=10_000)
            if "press" in step:
                await page.keyboard.press(step["press"])
            await _settle(page, evaluate, wait_ms=int(step.get("wait_ms", 150)))
            await inject()
            step_new_findings = []
            if clicked_is_tab and page.url == tab_url_before:
                f_tab = {
                    "status": "REVIEW",
                    "rule": "state-direct-links",
                    "audit": "tab-view-without-url-state",
                    "where": step["click"],
                    "state": step["name"],
                    "observed": f"tab step '{step['name']}' did not update URL ({page.url})",
                    "expected": "primary view switches update the URL hash, query or path so links restore the view",
                    "next": "Sync active tab/view state with location.hash, query parameters or History API pushState/replaceState.",
                }
                key_tab = (f_tab["rule"], f_tab["audit"], f_tab["where"])
                if key_tab not in seen_keys:
                    seen_keys.add(key_tab)
                    report["findings"].append(f_tab)
                    step_new_findings.append(f_tab)
            for ef in await _probe_ephemeral_dwell(page, wait_budget_ms=0):
                ef["state"] = step["name"]
                ekey = (ef["rule"], ef.get("audit", ""), ef["where"])
                if ekey not in seen_keys:
                    seen_keys.add(ekey)
                    report["findings"].append(ef)
                    step_new_findings.append(ef)
            for af in await _probe_live_announcements(evaluate):
                af["state"] = step["name"]
                akey = (af["rule"], af.get("audit", ""), af["where"])
                if akey not in seen_keys:
                    seen_keys.add(akey)
                    report["findings"].append(af)
                    step_new_findings.append(af)
            # Focus recovery check: if previously focused node disconnected and focus fell back to body.
            if prev_sel:
                lost = await evaluate("""(() => {
                    const prev = globalThis.__dvPrevEl;
                    delete globalThis.__dvPrevEl;
                    if (!prev) return false;
                    const atBody = !document.activeElement || document.activeElement === document.body || document.activeElement === document.documentElement;
                    return !prev.isConnected && atBody;
                })()""")
                if lost:
                    f = {
                        "status": "REVIEW",
                        "rule": "state-focus-recovery",
                        "audit": "focus-lost",
                        "where": prev_sel,
                        "state": step["name"],
                        "observed": f"focused element disappeared after step '{step['name']}' and focus fell back to body",
                        "expected": "focus moves to a valid neighbouring control or heading when its target vanishes",
                        "next": "Move focus programmatically to a logical neighbour or container after deleting or collapsing the focused item.",
                    }
                    report["findings"].append(f)
                    step_new_findings.append(f)
            modal_sel = await evaluate(_OPEN_MODAL_JS)
            if modal_sel:
                for mf in await _probe_modal_focus(page, evaluate, modal_sel):
                    mf["state"] = step["name"]
                    key = (mf["rule"], mf.get("audit", ""), mf["where"])
                    if key not in seen_keys:
                        seen_keys.add(key)
                        report["findings"].append(mf)
                        step_new_findings.append(mf)
            step_report, step_pixels, _, _, _ = await _observe_state(page, send, evaluate, bounds, touch=touch, pixels=True)
            pixel_runs.extend(step_pixels)
            for sf in step_report["findings"]:
                if sf["rule"] == "state-focus-visible" and sf["observed"] == "keyboard interaction not exercised":
                    continue
                key = (sf["rule"], sf.get("audit", ""), sf["where"])
                if key not in seen_keys:
                    seen_keys.add(key)
                    sf["state"] = step["name"]
                    report["findings"].append(sf)
                    step_new_findings.append(sf)
            await record_names(places_of(step_new_findings) | {row["id"] for row in step_pixels})

        # Recompute finding status counts cleanly.
        counts = Counter(f["status"] for f in report["findings"])
        report["counts"]["FAIL"] = counts["FAIL"]
        report["counts"]["REVIEW"] = counts["REVIEW"]
        report["counts"]["UNKNOWN"] = counts["UNKNOWN"]
        report["counts"]["complete"] = (
            report["counts"]["text_unmeasured"] == 0
            and report["counts"]["targets_unmeasured"] == 0
            and report["counts"]["UNKNOWN"] == 0
        )

        report["names"] = names_map
        report["looks"] = has_looks
        report["live"] = True
        report["states"] = state_names
        scheme_note = "light and dark" if had_dark else "light"
        report["scope"] = (
            f"Live Chrome session with scripts and real images at 1280 × 800 ({scheme_note}), 200% font size, "
            f"increased text spacing, 320 × 800 reflow, CDP forced-colors: active, reduced-motion, "
            f"reduced-transparency, layout-shift (CLS), CDP accessibility tree, composited pixel contrast, "
            f"looks, and keyboard-focus probing ({len(state_names)} state{'s' if len(state_names) != 1 else ''}: "
            f"{', '.join(state_names)}). Not compliance or release approval."
        )
        return report
    except Error:
        raise ValueError("Chrome stopped before the live check finished, so nothing was measured.") from None
    finally:
        await chrome.close_async(
            browser if owns_browser else None,
            playwright if owns_browser else None,
            context=context,
        )


def inspect_live(target: str, profile: dict, *, touch: bool = False, root: str | None = None, looks=(), steps_path=None):
    """Synchronous entry point running live interactive checks in Chrome."""
    from playwright.async_api import Error

    steps = load_steps(steps_path)
    bounds = pagecheck.limits(profile["targets"], touch=touch)
    chrome.wait_for_turn()
    try:
        return asyncio.run(asyncio.wait_for(
            _inspect_live_async(
                os.fspath(target), bounds,
                touch=touch, root=root and os.fspath(root), steps=steps, looks=looks,
            ),
            timeout=_LIVE_SECONDS,
        ))
    except (TimeoutError, asyncio.TimeoutError):
        raise ValueError(
            f"Live Chrome check was still running after {_LIVE_SECONDS} seconds, so it was stopped."
        ) from None
    except Error:
        raise ValueError("Chrome stopped before the live check finished, so nothing was measured.") from None
