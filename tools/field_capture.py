"""Opt-in collection for the repository field panel, not a live site crawler.

Measure the anonymous sample frame once. Give both DV visits the same HTML
and frozen same-origin styles, including failures. Only the pixel visit can
use additional, explicitly granted assets. Chrome itself stays offline.
"""
from __future__ import annotations

import argparse
import asyncio
from datetime import datetime, timezone
from hashlib import sha256
import json
from math import isclose
from pathlib import Path
import re

from playwright.async_api import Error, async_playwright

import catalog
import chrome
import measure
import pagecheck
import policy
from primitives import nonblank, number, parse_json, same_state


_FIELD = Path(__file__).resolve().parents[1] / "field"
_PANEL_SIZE = 100
_TAGS = ("a|abbr|address|article|aside|b|blockquote|button|caption|cite|dd|div|dt|em|figcaption|footer|h[1-6]|"
         "header|i|label|legend|li|main|mark|nav|p|q|section|small|span|strong|sub|summary|sup|td|th|time|u")
_COUNT_KEYS = ("text_runs", "text_unmeasured", "text_skipped", "targets", "targets_unmeasured",
               "FAIL", "REVIEW", "UNKNOWN", "complete")
_INK_INTS = ("x", "y", "width", "height", "solid_pixels", "below_pixels")
_INK_FIELDS = {*_INK_INTS, "dpr", "scroll_x", "scroll_y", "ink", "background", "black", "white", "ratio"}


def _nonrendered(row, where):
    keys = {"where", "scheme", "reason", "positive_rects"}
    if (not isinstance(row, dict) or row.get("where") != where or row.get("scheme") != "light"
            or type(row.get("positive_rects")) is not int or row["positive_rects"] != 0):
        return False
    if row.get("reason") == "display-none":
        return (row.keys() == keys | {"display", "rects"} and row["display"] == "none"
                and type(row["rects"]) is int and row["rects"] == 0)
    return (row.get("reason") == "zero-font-size" and row.keys() == keys | {"text_px"}
            and type(row["text_px"]) in (int, float) and row["text_px"] == 0)


def _icon_ligature(row):
    return (isinstance(row, dict) and row.keys() == {"glyphs", "custom", "token_length", "aria_hidden"}
            and type(row["glyphs"]) is int and row["glyphs"] == 1 and row["custom"] is True
            and type(row["token_length"]) is int and row["token_length"] in pagecheck.ICON_TOKEN_LENGTH
            and type(row["aria_hidden"]) is bool)


def _partial_ink(row, background):
    return (row.get("partial") is True and row.get("mode") == "bg_sample"
            and type(row.get("samples_n")) is int and row["samples_n"] > 0
            and len(background) == 1 and nonblank(background[0]) and re.fullmatch("#[a-f0-9]{6}", background[0])
            and ("css_background" not in row or row["css_background"] == background))


def _ink_witness(reading):
    """A solid stroke can corroborate a low minimum without being its worst pixel."""
    w, n = reading.get("ink_witness"), reading.get("samples_n")
    worst = reading["background"][0]
    if (not isinstance(w, dict) or w.keys() != _INK_FIELDS or type(n) is not int
            or any(type(w[k]) is not int for k in _INK_INTS)
            or not (0 <= w["x"] < w["width"] and 0 <= w["y"] < w["height"])
            or not 0 < w["below_pixels"] <= w["solid_pixels"] <= n <= w["width"] * w["height"]
            or w["black"] != "#000000" or w["white"] != "#ffffff" or w["ink"] != reading["foreground"]
            or any(not nonblank(c) or not re.fullmatch("#[a-f0-9]{6}", c) for c in (w["ink"], w["background"], worst))
            or (reading.get("partial") or n == w["solid_pixels"]) and w["background"] != worst
            or "css_background" in reading and w["below_pixels"] != w["solid_pixels"]):
        return False
    number(w["dpr"], "ink_witness.dpr", positive=True)
    number(w["scroll_x"], "ink_witness.scroll_x")
    number(w["scroll_y"], "ink_witness.scroll_y")
    ratio = number(w["ratio"], "ink_witness.ratio")
    actual = policy.contrast(w["ink"], w["background"])
    return (1 <= ratio < reading["limit"] and actual < reading["limit"] and isclose(ratio, actual, rel_tol=1e-9)
            and (ratio >= reading["ratio"] or isclose(ratio, reading["ratio"], rel_tol=1e-9)))


def _reading(run, pixel, finding, unstyled):
    """Keep the detector's own reading even when it isn't a reading of the labelled pair."""
    if not run and not pixel:
        if finding and finding.get("reason") and finding["status"] in ("UNKNOWN", "REVIEW"):
            return dict(method="none", dv=finding["status"], disposition=finding["disposition"],
                        reason="disabled" if finding["disposition"] == "exempt" else finding["reason"])
        return dict(method="none", dv="UNKNOWN", disposition=None, reason="no-measurement")

    if pixel:
        run = pixel
        ratio, limit = run["min_ratio"], run["limit"]
        direct = not unstyled and pagecheck._direct_pixel(run) and run["mode"] == "bg_sample"
        reason = "styles" if unstyled or run["unstyled"] else run.get("review") or "effect"
        evidence = dict(method="pixel", mode=run["mode"], background=[run["worst_bg"]])
        partial = any(k in run or k in finding for k in ("partial", "css_background"))
        witnessed = "ink_witness" in run or "ink_witness" in finding
        if partial or witnessed:
            # Neither a passing pixel nor a finding for a different sample can certify the run.
            if (not direct or not 1 <= number(ratio, "min_ratio") < number(limit, "limit")
                    or finding.get("status") != "FAIL" or finding.get("disposition") != "violation"
                    or finding.get("review") is not None
                    or any(not same_state(finding.get(k), run.get(k)) for k in
                           ("mode", "samples_n", "foreground", "worst_bg", "min_ratio", "limit",
                            "median_ratio", "bg_spread", "css_background", "ink_witness"))):
                raise ValueError("Conflicting pixel evidence")
            evidence["samples_n"] = run.get("samples_n")
        if partial:
            if not _partial_ink(run, evidence["background"]) or not _partial_ink(finding, evidence["background"]):
                raise ValueError("Conflicting partial pixel evidence")
            evidence["partial"] = True
            if "css_background" in run:
                evidence["css_background"] = run["css_background"]
        if witnessed:
            evidence["ink_witness"] = run.get("ink_witness")
    else:
        ratio, limit = run["ratio"], run["minimum_ratio"]
        direct = not unstyled and limit is not None
        reason = "styles" if unstyled else finding.get("review", "unclassified")
        if not direct:
            limit = finding.get("limit")
        evidence = dict(method="css", background=run["background"])
        if "icon_ligature" in run and not unstyled:
            if direct:
                raise ValueError("Custom glyph classified as text")
            if reason == "symbol" and finding.get("status") == "REVIEW":
                if (finding.get("disposition") != "unresolved" or not _icon_ligature(run["icon_ligature"])
                        or any(finding.get(k) != run[k] for k in ("foreground", "background", "ratio"))):
                    raise ValueError("Conflicting custom glyph evidence")
                evidence["icon_ligature"] = run["icon_ligature"]
    evidence.update(foreground=run["foreground"], text_px=run["text_px"], weight=run["weight"],
                    ratio=ratio, limit=limit)
    if "ink_witness" in evidence:
        actual = measure.item_contrast(evidence)
        if (not _ink_witness(evidence) or limit != measure.contrast_floor(evidence, run["id"])
                or actual >= limit or not isclose(ratio, actual, rel_tol=1e-9)):
            raise ValueError("Conflicting ink witness")
    if direct and ratio >= limit:
        return dict(evidence, dv="CLEAR", disposition=None, reason="meets-limit")
    if finding.get("status") == ("FAIL" if direct else "REVIEW"):
        return dict(evidence, dv=finding["status"], disposition=finding["disposition"],
                    reason="below-limit" if direct else reason)
    return dict(evidence, dv="UNKNOWN", disposition=None, reason="no-finding" if direct else reason)


def _readings(report, paths, *, unstyled=False):
    """Index exact light-theme text nodes, not parent elements, dark runs or grouped page errors."""
    observations = report["observations"]
    flat = {r["where"]: r for r in observations["text_runs"] if r["scheme"] == "light" and r["where"] in paths}
    pixels = {r["id"]: r for r in observations.get("pixel_runs", ()) if r["scheme"] == "light" and r["id"] in paths}
    findings = {}
    for row in report["findings"]:
        if row["rule"] != "color-contrast" or row.get("scheme") != "light":
            continue
        if row.get("reason") == "styles":
            unstyled = True
        # A grouped omission can explain a missing reading or a native exemption.
        # Its first place is not a measurement of the entire group.
        if row.get("reason"):
            for path in row.get("places") or (row["where"],):
                if path in paths and path not in flat and path not in pixels:
                    findings[path] = row
        elif row["where"] in paths and ("ratio" in row or row.get("audit") == "pixel-contrast"):
            if (row["where"] in pixels) == (row.get("audit") == "pixel-contrast"):
                findings[row["where"]] = row
    readings = {p: _reading(flat.get(p), pixels.get(p), findings.get(p, {}), unstyled) for p in paths}
    if not unstyled:
        for row in observations.get("nonrendered_text", ()):
            path = row["where"]
            if row["scheme"] != "light" or path not in paths:
                continue
            reading = readings[path]
            if (reading["method"] == "none" and reading["dv"] == "REVIEW"
                    and reading["disposition"] == "unresolved" and reading["reason"] == "skipped"):
                if "nonrendered_text" in reading or not _nonrendered(row, path):
                    raise ValueError("Conflicting nonrendered text evidence")
                reading["nonrendered_text"] = row
    return readings


def _match(sample, reading):
    # The same script-free HTML and full childNodes path bind the tag and control
    # context. CSS may change the pair or typography, never those DOM attributes.
    if reading["method"] == "none":
        return "unmeasured"
    # Only a counterexample on independently established CSS can match.
    # Even an identical worst pixel by itself does not establish a flat backing.
    if reading["method"] == "pixel" and not (
            "css_background" in reading and _partial_ink(reading, reading["background"])
            and reading.get("dv") == "FAIL" and reading.get("disposition") == "violation"
            and reading["reason"] == "below-limit" and reading["ratio"] < reading["limit"]):
        return "pixel"
    if (reading["foreground"] == sample["fg"].lower() and reading["background"] == [sample["bg"].lower()]
            and reading["text_px"] == sample["px"] and reading["weight"] == sample["weight"]):
        return "exact"
    return "pixel" if reading["method"] == "pixel" else "style"


_DOCUMENT = {
    "title": ("state-orientation", ("document-title",), "title", True),
    "lang": ("type-language", ("html-has-lang", "html-lang-valid"), "language", True),
    "zoom_locked": ("type-user-scaling", ("meta-viewport",), "zoom_locked", False),
}


def document_status(report: dict, key: str) -> str:
    rule, audits, fact, clear = _DOCUMENT[key]
    for row in report["findings"]:
        if row["rule"] == rule and row.get("audit") in audits:
            return row["status"]
    return "CLEAR" if report["observations"].get("page", {}).get(fact) is clear else "UNKNOWN"


# The isolated reader is deliberately independent of samplePage and judgePage.
# Only a standard tag, numeric path, CSS facts and structural context leave it.
_READ = r"""(async () => {
    function own(type, key) {
        const d = Object.getOwnPropertyDescriptor(type.prototype, key);
        return Function.prototype.call.bind(d.value || d.get);
    }
    const doc = key => own(Document, key).bind(null, document);
    const query = doc('querySelectorAll'), root = doc('documentElement')();
    const parent = own(Node, 'parentElement'), children = own(Element, 'children'), nodes = own(Node, 'childNodes');
    const closest = own(Element, 'closest'), boxes = own(Element, 'getClientRects');
    const matches = own(Element, 'matches');
    const attr = own(Element, 'getAttribute'), tagOf = own(Element, 'localName');
    const title = doc('title')().trim();
    if (/^(?:access denied|just a moment|permission denied|verify you are human|attention required|request rejected|captcha|robot check)\b/i.test(title)
        || query('#challenge-form,#cf-challenge-running').length
        || (title === 'Vérification en cours' && own(HTMLElement, 'innerText')(doc('body')())
            .includes('Nous vérifions que cette connexion ne provient pas d’un robot.'))) return null;
    const lang = attr(root, 'lang')?.trim() ?? null;
    const viewport = [...query('meta[name="viewport" i]')];
    const zoom = new Map();
    let known = viewport.length <= 1;
    for (const meta of viewport) {
        const content = (attr(meta, 'content') || '').toLowerCase();
        for (const token of content.split(/[,;]/)) {
            if (!/user-scalable|maximum-scale/.test(token)) continue;
            const setting = token.trim().match(/^(user-scalable|maximum-scale)\s*=\s*(\S+)$/);
            if (!setting || zoom.has(setting[1])) { known = false; continue; }
            const [, key, value] = setting;
            if (!(key === 'user-scalable' ? /^(yes|no|-?\d{1,5})$/ : /^\d{1,5}(?:\.\d{1,5})?$/).test(value)) {
                known = false;
                continue;
            }
            zoom.set(key, value);
        }
    }
    const user = zoom.get('user-scalable'), maximum = zoom.get('maximum-scale');
    const facts = {
        title: !!title, lang: lang === null || /^[a-z0-9_-]{0,35}$/i.test(lang) ? lang : '!',
        scripts: query('script').length > 0,
        user_scalable: user ?? null, maximum_scale: maximum ?? null,
        zoom_locked: known ? user === 'no' || Number(user) === 0 || Number(maximum) < 2 : null
    };
    const index = (list, el) => Array.prototype.indexOf.call(list, el);
    function path(el, text) {
        const parts = [];
        for (let p = parent(el); p; el = p, p = parent(p))
            parts.push(`:nth-child(${index(children(p), el) + 1})`);
        return 'html > ' + parts.reverse().join(' > ') + ` [childNodes[${index(nodes(parent(text)), text)}]]`;
    }
    function rgb(css) {
        const match = /^rgb\((\d+), (\d+), (\d+)\)$/.exec(css);
        return match && '#' + match.slice(1).map(x => Number(x).toString(16).padStart(2, '0')).join('');
    }
    function context(el) {
        // A nested action is not the caption of an outer disabled button.
        const owner = closest(el, 'button,a[href],summary,[role=button i],[role=link i],[role=checkbox i],' +
            '[role=switch i],[role=radio i],[role=tab i],[role=menuitem i],[role=slider i],[tabindex],[onclick]');
        if (owner && matches(owner, 'button:disabled')) return 'disabled';
        if (closest(el, '[aria-disabled=true i]')) return 'aria-disabled';
        if (owner && matches(owner, 'button,[role=button i]')) return 'button';
        if (owner && matches(owner, 'a[href],[role=link i]')) return 'link';
        if (!owner && closest(el, '[aria-hidden=true i]')) return 'decorative';
        return 'text';
    }
    // No imputed canvas, native paint, alpha, overlays or image-backed samples.
    function backing(el) {
        let surface = null;
        for (let p = el; p; p = parent(p)) {
            const s = getComputedStyle(p);
            if (s.visibility !== 'visible' || s.opacity !== '1' || s.filter !== 'none' || s.backdropFilter !== 'none' ||
                s.mixBlendMode !== 'normal' || s.maskImage !== 'none' || s.clipPath !== 'none' || s.clip !== 'auto' ||
                s.transform !== 'none' || s.animationName !== 'none' || s.backgroundClip === 'text' ||
                s.boxShadow.includes('inset') || (tagOf(p) === 'button' && s.appearance === 'auto')) return;
            for (const pseudo of ['::before','::after']) {
                const g = getComputedStyle(p, pseudo);
                if (g.opacity !== '0' && g.visibility === 'visible' && g.display !== 'none' &&
                    !['none','normal'].includes(g.content) && ['absolute','fixed'].includes(g.position)) return;
            }
            if (surface) continue;
            if (s.backgroundImage !== 'none' || s.backgroundBlendMode !== 'normal') return;
            if (s.backgroundColor === 'rgba(0, 0, 0, 0)') continue;
            const bg = rgb(s.backgroundColor);
            if (!bg || s.display === 'contents' || s.backgroundClip === 'content-box') return;
            surface = {el: p, bg};
        }
        return surface;
    }
    await doc('fonts')().ready;
    const point = doc('elementFromPoint'), contains = own(Node, 'contains');
    // Pointer-transparent elements are absent from elementFromPoint, even when painted.
    const overlays = [...query('body *')].filter(p => getComputedStyle(p).pointerEvents === 'none' && boxes(p).length);
    function clear(el, r, surface) {
        if (r.width < 1 || r.height < 1 || r.left < 0 || r.top < 0 || r.right > innerWidth || r.bottom > innerHeight) return false;
        if (![...boxes(surface)].some(b => b.left <= r.left && b.right >= r.right && b.top <= r.top && b.bottom >= r.bottom)) return false;
        for (const p of overlays) {
            if (!contains(p, el) && [...boxes(p)].some(b => b.left < r.right && b.right > r.left && b.top < r.bottom && b.bottom > r.top))
                return false;
        }
        for (const x of [.1, .5, .9]) for (const y of [.25, .75])
            if (point(r.left + r.width * x, r.top + r.height * y) !== el) return false;
        return true;
    }
    const styles = new Map(), range = doc('createRange')();
    const walker = doc('createTreeWalker')(root, NodeFilter.SHOW_TEXT);
    const excluded = 'head,script,template,style,svg,noscript,code,pre,samp,kbd,textarea,option,select,output,[contenteditable],math';
    const tags = /^(""" + _TAGS + r""")$/;
    for (let text; (text = walker.nextNode());) {
        const el = parent(text), tag = tagOf(el);
        if (!tags.test(tag) || closest(el, excluded) || !/\p{L}[\p{M}]*\p{L}|\p{Script=Han}/u.test(text.data)) continue;
        const s = getComputedStyle(el), fg = rgb(s.color), px = parseFloat(s.fontSize), weight = Number(s.fontWeight);
        if (!fg || px < 8 || !weight || s.webkitTextFillColor !== s.color || s.textShadow !== 'none' ||
            parseFloat(s.webkitTextStrokeWidth) || s.fontSizeAdjust !== 'none' || s.fontVariationSettings.includes('"wght"') ||
            /icon|symbol|glyph|awesome|material design/i.test(s.fontFamily.split(',')[0])) continue;
        range.setStart(text, text.data.length - text.data.trimStart().length);
        range.setEnd(text, text.data.trimEnd().length);
        const rect = range.getBoundingClientRect();
        if (!rect.width || !rect.height || rect.top + scrollY >= 40 * innerHeight) continue;
        const surface = backing(el);
        if (!surface) continue;
        const item = {fg, bg: surface.bg, px, weight, context: context(el)}, key = JSON.stringify(item);
        if (styles.has(key)) continue;
        if (rect.bottom > innerHeight || rect.top < 0)
            scrollTo({top: scrollY + rect.top - innerHeight / 4, behavior: 'instant'});
        const lines = [...range.getClientRects()];
        if (!lines.length || !lines.every(r => clear(el, r, surface.el))) continue;
        styles.set(key, {...item, tag, where: path(el, text),
            ...(item.context === 'disabled' && {control: 'button:disabled'})});
    }
    return {facts, styles: [...styles.values()]};
})()"""


def _spread(sample):
    # Encoded luma difference for diversity, not a WCAG threshold or a DV result.
    return abs(sum(w * (int(sample["fg"][i:i + 2], 16) - int(sample["bg"][i:i + 2], 16))
                   for i, w in ((1, 299), (3, 587), (5, 114))))


def _select(styles):
    ordered = sorted(styles, key=_spread)
    # Give each observed context a slot. Alternate extremes for the remaining slots.
    selected = {}
    contexts = set()
    for item in ordered:
        if item["context"] not in contexts:
            selected[item["where"]] = item
            contexts.add(item["context"])
    for high, low in zip(reversed(ordered), ordered):
        for item in (high, low):
            if len(selected) == 12:
                return list(selected.values())
            selected[item["where"]] = item
    return list(selected.values())


class _Inputs:
    def __init__(self, url, body, read):
        self.collected = datetime.now(timezone.utc).isoformat(timespec="seconds")
        self.read = read
        self.css = {}
        self.source = url, body, self._sheet
        self.origin = pagecheck._https(url).netloc

    def _sheet(self, url, mime, limit):
        if mime != "text/css" or pagecheck._https(url).netloc != self.origin:
            raise ValueError("Only same-origin stylesheets may be fetched")
        if url not in self.css and self.read is not None:
            self.css[url] = None  # Do not retry a failed, oversized or undecodable resource.
            data = self.read(url, mime, limit)
            if len(data) <= limit:
                data.decode("utf-8")
                self.css[url] = data
        data = self.css.get(url)
        if data is None:
            raise ValueError("Stylesheet unavailable")
        return data


async def _frame(browser, inputs):
    capture = pagecheck._StaticCapture(inputs.source)
    context = await browser.new_context(offline=True, java_script_enabled=False, service_workers="block",
                                        accept_downloads=False, color_scheme="light", viewport={"width": 1280, "height": 800})
    try:
        await context.route("**/*", capture.serve)
        page = await context.new_page()
        page.on("requestfailed", capture.failed)
        page.on("requestfinished", capture.finished)
        await page.goto(inputs.source[0])
        send = (await context.new_cdp_session(page)).send
        frame = (await send("Page.getFrameTree"))["frameTree"]["frame"]["id"]
        world = (await send("Page.createIsolatedWorld", {"frameId": frame}))["executionContextId"]
        result = await send("Runtime.evaluate", dict(expression=_READ, contextId=world, returnByValue=True, awaitPromise=True))
        if "exceptionDetails" in result:
            raise ValueError("Independent capture failed")
        payload = result["result"]["value"]
        if payload is None:
            raise ValueError("Access challenge")
        if not payload["styles"]:
            raise ValueError("No eligible flat text")
        return payload["facts"], payload["styles"], capture.gaps
    finally:
        inputs.read = None
        await context.close()


async def _measure(browser, source, bounds, samples, gaps, *, pixels):
    report = await pagecheck._inspect(browser, source, bounds, pixels=pixels)
    gaps.update(f["reason"] for f in report["findings"]
                if f["rule"] == "color-contrast" and f["status"] == "UNKNOWN" and "reason" in f)
    readings = _readings(report, {sample["where"] for sample in samples}, unstyled="styles" in gaps)
    for i, sample in enumerate(samples, 1):
        reading = readings[sample["where"]]
        reading["match"] = _match(sample, reading)
        if pixels:
            sample["assisted"] = reading
        else:
            sample.update(id=f"t{i:02d}", dv=reading.pop("dv"), disposition=reading.pop("disposition"), reading=reading)
    return dict(counts={k: report["counts"][k] for k in _COUNT_KEYS}, gaps=sorted(gaps),
                document_dv={k: document_status(report, k) for k in _DOCUMENT},
                **{k: report[k] for k in ("asset_digest", "asset_counts") if k in report})


async def _observe(browser, slug, inputs, bounds, *, assets=(), read_asset=None):
    if assets and inputs.read is None and read_asset is None:
        raise ValueError("Frozen inputs require a local reader for granted assets")
    document, styles, gaps = await _frame(browser, inputs)
    samples = _select(styles)
    direct = await _measure(browser, inputs.source, bounds, samples, gaps, pixels=False)
    source = pagecheck._with_assets(inputs.source, assets, read=read_asset) if assets else inputs.source
    assisted = await _measure(browser, source, bounds, samples, set(), pixels=True)
    sheets = sorted({sha256(css).digest() for css in inputs.css.values() if css is not None})
    return dict(id=slug, collected=inputs.collected, browser=browser.version,
                source_sha256=sha256(inputs.source[1].encode()).hexdigest(),
                css_sha256=sha256(b"".join(sheets)).hexdigest(), css_count=len(sheets),
                document=document, eligible_styles=len(styles), samples=samples, assisted=assisted, **direct)


def _index(rows, source):
    if not isinstance(rows, list):
        raise ValueError(f"{source}: expected a list")
    result = {}
    for row in rows:
        key = row.get("id") if isinstance(row, dict) else None
        if not nonblank(key) or not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", key) or key in result:
            raise ValueError(f"{source}: invalid or duplicate id {key!r}")
        result[key] = row
    return result


def _roster(root=None):
    path = (_FIELD if root is None else root) / "sites.json"
    sites = _index(parse_json(path.read_bytes()), path.name)
    if len(sites) != _PANEL_SIZE:
        raise ValueError(f"Expected exactly {_PANEL_SIZE} sites")
    hosts = set()
    for sid, site in sites.items():
        if not all(nonblank(site.get(k)) for k in ("name", "category", "url")):
            raise ValueError(f"{sid}: missing site name, category or URL")
        url = pagecheck._https(site["url"])
        if url.query or url.geturl() != site["url"]:
            raise ValueError(f"{sid}: expected a canonical public URL without a query or fragment")
        host = url.hostname.rstrip(".").removeprefix("www.")
        if host in hosts:
            raise ValueError(f"{sid}: duplicate host")
        hosts.add(host)
    return sites


def _distinct_sources(records):
    sources = set()
    for record in records:
        source = record["source_sha256"]
        if source in sources:
            raise ValueError(f'{record["id"]}: duplicate source document')
        sources.add(source)


def _publish(records, output):
    if [r["id"] for r in records] != list(_roster()) or not all(r["samples"] for r in records):
        raise ValueError("Incomplete field panel")
    _distinct_sources(records)
    if not any(s["context"] == "disabled" for r in records for s in r["samples"]):
        raise ValueError("No native disabled sample")
    text = ",\n".join(json.dumps(row, separators=(",", ":"), allow_nan=False) for row in records)
    with output.open("x", encoding="utf-8", newline="\n") as stream:
        stream.write("[\n" + text + "\n]\n")


def _grants(path, sites):
    if path is None:
        return {}
    grants = parse_json(pagecheck.local_path(path, (".json",)).read_bytes())
    if (not isinstance(grants, dict) or not grants.keys() <= {s["id"] for s in sites}
            or any(not isinstance(urls, list) or not all(isinstance(u, str) for u in urls) for urls in grants.values())):
        raise ValueError("Expected a JSON object mapping roster IDs to lists of approved HTTPS asset URLs")
    return {sid: pagecheck._asset_urls(urls) for sid, urls in grants.items()}


async def _collect(output, assets):
    sites = _roster()
    grants = _grants(assets, sites.values())
    bounds = pagecheck.limits(catalog.load(catalog.PROFILES / "default.yaml")["targets"])
    playwright = await async_playwright().start()
    browser, records = None, []
    try:
        browser = await chrome.launch(playwright, offline=True)
        for slug, site in sites.items():
            print(f"Collecting {slug}", flush=True)
            inputs = _Inputs(*pagecheck._source(site["url"]))
            records.append(await asyncio.wait_for(_observe(browser, slug, inputs, bounds, assets=grants.get(slug, ())),
                                                  timeout=2 * pagecheck._SECONDS))
    finally:
        await chrome.close_async(browser, playwright)
    _publish(records, output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--collect", type=Path, required=True, metavar="NEW.json",
                        help=f"Fetch the public roster and write a new JSON file after all {_PANEL_SIZE} sites complete")
    parser.add_argument("--assets", type=Path, metavar="LOCAL.json",
                        help="Also allow these exact HTTPS assets for the pixel visit only: {siteID: [URL, ...]}")
    args = parser.parse_args()
    try:
        target = pagecheck.local_path(args.collect, (".json",), new=True)
        with chrome.wait_for_turn():
            asyncio.run(_collect(target, args.assets))
    except (ValueError, OSError, asyncio.TimeoutError, Error) as error:
        parser.exit(1, f"Collection stopped: {error if isinstance(error, ValueError) else type(error).__name__}\n")
