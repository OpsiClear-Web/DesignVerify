"""Generator-only observations on isolated replays of previously captured bytes."""
from __future__ import annotations

import asyncio
import base64
from contextlib import asynccontextmanager
from hashlib import sha256

from playwright.async_api import Error

import live_probes
import pagecheck


_VIEW = {"width": 1280, "height": 800}
_TAB_LIMIT = 12
_VISIBLE = """const visible = el => {
    if (!el || !el.checkVisibility({checkOpacity: true, checkVisibilityCSS: true})) return false;
    const r = el.getBoundingClientRect();
    return r.width > 0 && r.height > 0 && r.bottom > 0 && r.top < innerHeight && r.right > 0 && r.left < innerWidth;
};"""
_ACTIVE = live_probes._js_with_sel(r"""(() => {
    /*SEL_OF*/
    const el = document.activeElement;
    if (!el || el === document.body || el === document.documentElement) return null;
    const path = selOf(el).match(/\d+/g).join('.');
    const tag = el.matches('a,button,input,select,textarea,summary,iframe,video,audio') ? el.localName : 'other';
    return {tag, path, in_view: visible(el)};
})()""")


class _Unavailable(Exception):
    """An accepted edit or requested observation could not be replayed."""


@asynccontextmanager
async def _replay(browser, source, steps, scheme="light", *, sqlite_policy=None):
    """Never hand the browser an upstream reader. Only Search enables page code."""
    url, body, read = source
    context = await browser.new_context(
        offline=True, service_workers="block", accept_downloads=False, permissions=[],
        java_script_enabled=bool(sqlite_policy), color_scheme=scheme, viewport=_VIEW,
    )
    try:
        # Run the scripted exercise at an opaque sandbox origin, not at sqlite.org.
        address = pagecheck._HOST if sqlite_policy else url

        def cached(asset, mime, limit):
            if sqlite_policy and asset.startswith(address):
                asset = url + asset[len(address):]
            return read(asset, mime, limit)

        capture = pagecheck._StaticCapture((address, body, cached))

        async def serve(route):
            request = route.request
            if request.resource_type == "document":
                if capture.sent or request.method != "GET" or request.url != address:
                    return await route.abort()
                if sqlite_policy:
                    capture.sent = True
                    return await route.fulfill(body=body, content_type="text/html; charset=utf-8", headers={
                        "Content-Security-Policy": sqlite_policy,
                        "X-DNS-Prefetch-Control": "off",
                        "Permissions-Policy": "camera=(), microphone=(), geolocation=(), display-capture=(), payment=()",
                    })
            await capture.serve(route)

        await context.route("**/*", serve)
        page = await context.new_page()
        send = (await context.new_cdp_session(page)).send
        await page.goto(address, timeout=10_000)
        frame = (await send("Page.getFrameTree"))["frameTree"]["frame"]["id"]
        world = (await send("Page.createIsolatedWorld", {"frameId": frame}))["executionContextId"]

        async def evaluate(expression):
            result = await asyncio.wait_for(send("Runtime.evaluate", dict(
                expression=expression, contextId=world, returnByValue=True, awaitPromise=True,
            )), timeout=5)
            if "exceptionDetails" in result:
                raise _Unavailable
            return result["result"].get("value")

        if steps and not sqlite_policy:
            await evaluate(pagecheck._PREVIEW_TRANSITIONS)
        for script, _ in steps:
            result = await evaluate(script)
            if any(result.get(key) for key in ("lost", "stale", "protected", "collision")):
                raise _Unavailable
        await evaluate(_VISIBLE)
        # All resources are already cached. Only paint and font layout can lag.
        await evaluate(live_probes._PAINT_JS)
        yield page, send, evaluate
    finally:
        await context.close()


async def _tab(page, evaluate):
    # Do not publish captions, IDs, URLs or field values from the focused element.
    steps = []
    for _ in range(_TAB_LIMIT):
        await page.keyboard.press("Tab")
        await evaluate("new Promise(r => requestAnimationFrame(r))")
        step = await evaluate(_ACTIVE)
        if not step:
            return {"steps": steps, "stop": "no active element"}
        steps.append(step)
    return {"steps": steps, "stop": "sample limit"}


async def _anchor(page, evaluate):
    # The specimen's third nav link starts with an empty fragment. Never activate
    # a script URL, a form control or a different document, even if the edits drift.
    fragment = await evaluate("""(() => {
        const link = document.querySelector('nav > a:nth-of-type(3)');
        if (!link || link.matches('[target],[download],[ping],[onclick]') || document.querySelector('base')) return;
        const hash = link.getAttribute('href');
        if (hash !== '#' && hash !== '#sla-details') return;
        link.focus();
        return document.activeElement === link ? hash : null;
    })()""")
    if not fragment:
        return None
    await page.keyboard.press("Enter")
    await evaluate(live_probes._PAINT_JS)
    state = await evaluate("""(() => {
        const target = document.querySelector('#sla-details:target');
        return {targeted: !!target && location.hash === '#sla-details', in_view: visible(target)};
    })()""")
    return {"fragment": fragment, **state}


# Identify the actual inline handler and its defining script in the inert copy.
# Pin just those two sources in CSP. Never publish them or run external scripts.
_SEARCH = r"""const search = () => {
    const links = [...document.querySelectorAll('a[onclick]')].filter(a =>
        /^\s*toggle_search\s*\(\s*\)\s*;?\s*$/.test(a.getAttribute('onclick')));
    const link = links[0];
    if (links.length !== 1 || link.matches('[target],[download],[ping]') ||
        !/^\s*javascript:\s*void\s*\(\s*0\s*\)\s*;?\s*$/i.test(link.getAttribute('href'))) return null;
    return link;
};"""


async def _search_policy(evaluate):
    await evaluate(_SEARCH)
    sources = await evaluate(r"""(() => {
        const link = search();
        const scripts = [...document.querySelectorAll('script:not([src])')].filter(s =>
            /\bfunction\s+toggle_search\s*\(/.test(s.textContent));
        if (link && scripts.length === 1) return [link.getAttribute('onclick'), scripts[0].textContent];
    })()""")
    if not sources:
        return None
    handler, script = (base64.b64encode(sha256(s.encode()).digest()).decode("ascii") for s in sources)
    return (
        "sandbox allow-scripts; default-src 'none'; base-uri 'none'; form-action 'none'; "
        "style-src 'self' https://sqlite.org 'unsafe-inline'; font-src 'self' https://sqlite.org data:; "
        "img-src http: https:; "
        f"script-src-elem 'sha256-{script}'; script-src-attr 'unsafe-hashes' 'sha256-{handler}'"
    )


async def _sqlite_search(browser, source, steps, policy):
    async with _replay(browser, source, steps, sqlite_policy=policy) as (page, _, evaluate):
        await evaluate(_SEARCH)
        ready = await evaluate("""(() => {
            const link = search();
            if (!link || !visible(link) || document.querySelectorAll('#searchmenu').length !== 1 ||
                document.querySelectorAll('#searchbox').length !== 1 ||
                !document.querySelector('#searchmenu input#searchbox')) return false;
            // Keep the inline handler, but disallow every click's default action.
            window.addEventListener('click', e => e.preventDefault(), true);
            window.addEventListener('submit', e => e.preventDefault(), true);
            return true;
        })()""")
        if not ready:
            return None
        await evaluate("""const searchState = () => {
            const field = document.querySelector('#searchbox');
            return {panel_visible: visible(document.querySelector('#searchmenu')),
                    field_visible: visible(field), focused: !!field && document.activeElement === field};
        };""")
        before = await evaluate("searchState()")
        await page.locator('a[onclick*="toggle_search"]').click(timeout=2000)
        # The captured function may defer focus. Observe the field, never type or submit.
        after = await evaluate("""new Promise(resolve => {
            const start = performance.now();
            function read() {
                const state = searchState();
                if ((state.focused && state.field_visible && state.panel_visible) || performance.now() - start > 1200)
                    resolve(state);
                else requestAnimationFrame(read);
            }
            requestAnimationFrame(read);
        })""")
        return {"before": before, "after": after}


async def _behavior(browser, source, steps, slug):
    result = {"tab": None}
    demo = slug == "ai-slop-demo" and source[0].startswith(pagecheck._LOCAL)
    sqlite = slug == "sqlite" and source[0] == "https://sqlite.org/"
    if demo:
        result["anchor"] = None
    if sqlite:
        result["sqlite_search"] = None
    try:
        async with _replay(browser, source, steps) as (page, _, evaluate):
            result["tab"] = await _tab(page, evaluate)
            if demo:
                result["anchor"] = await _anchor(page, evaluate)
            if sqlite:
                policy = await _search_policy(evaluate)
        if sqlite and policy:
            result["sqlite_search"] = await _sqlite_search(browser, source, steps, policy)
    except (Error, asyncio.TimeoutError, _Unavailable):
        # An unobserved step stays null. Do not export browser exceptions or page data.
        pass
    return result


async def _dark(browser, source, steps, max_height):
    try:
        async with _replay(browser, source, steps, "dark") as (_, send, evaluate):
            height = await evaluate("Math.max(document.documentElement.scrollHeight, document.body.scrollHeight, innerHeight)")
            size = [_VIEW["width"], min(height, max_height)]
            shot = await send("Page.captureScreenshot", {
                "format": "webp", "quality": 82, "fromSurface": True, "captureBeyondViewport": True,
                "clip": {"x": 0, "y": 0, "width": size[0], "height": size[1], "scale": 1},
            })
            return shot.get("data"), size
    except (Error, asyncio.TimeoutError, _Unavailable):
        return None, None


# Decode the same files embedded in the report. Count changed RGBA pixels,
# not changed compressed bytes; exclude unmatched edges just like the curtain.
_COMPARE = """async ([mime, ...pair]) => {
    const [a, b] = await Promise.all(pair.map(async data => {
        const image = new Image();
        image.src = `data:${mime};base64,${data}`;
        await image.decode();
        return image;
    }));
    const width = Math.min(a.naturalWidth, b.naturalWidth), height = Math.min(a.naturalHeight, b.naturalHeight);
    const tile = document.createElement('canvas');
    tile.width = width;
    tile.height = 128;
    const ctx = tile.getContext('2d', {willReadFrequently: true});
    ctx.globalCompositeOperation = 'copy';
    function read(img, y, h) {
        ctx.drawImage(img, 0, y, width, h, 0, 0, width, h);
        return new Uint32Array(ctx.getImageData(0, 0, width, h).data.buffer);
    }
    let different = 0;
    for (let y = 0; y < height; y += tile.height) {
        const h = Math.min(tile.height, height - y);
        const x = read(a, y, h), z = read(b, y, h);
        for (let i = 0; i < x.length; i++) if (x[i] !== z[i]) ++different;
    }
    return {different_pixels: different, compared_pixels: width * height};
}"""


async def _visual(page, shots, mime):
    result = dict(different_pixels=None, compared_pixels=None)
    before, after = shots["before"][0], shots["after"][0]
    for side, (data, size) in shots.items():
        if data and side == "after" and data == before:
            result[side] = result["before"]
            result.update(different_pixels=0, compared_pixels=size[0] * size[1])
        else:
            result[side] = {"size": size, "sha256": sha256(base64.b64decode(data)).hexdigest()} if data else None
    if before and after and before != after:
        try:
            result.update(await page.evaluate(_COMPARE, [mime, before, after]))
        except Error:
            return result
    return result


async def collect(browser, source, steps, result, *, slug, collected, max_height):
    """Return metadata separately from image data; neither changes the static verdict."""
    shots, dark, behavior = {}, {}, {}
    needs_dark = any("dark" in result[side + "_report"]["samples"]["initial"]["text"] for side in ("before", "after"))
    for side, edits in (("before", ()), ("after", steps)):
        shots[side] = result[side + "_screenshot"], result[side + "_size"]
        behavior[side] = await _behavior(browser, source, edits, slug)
        if needs_dark:
            dark[side] = await _dark(browser, source, edits, max_height)
    page = await browser.new_page(offline=True, java_script_enabled=False, service_workers="block")
    try:
        visuals = {"light": await _visual(page, shots, result["screenshot_mime"])}
        if needs_dark:
            visuals["dark"] = await _visual(page, dark, "image/webp")
    finally:
        await page.close()
    return {
        "collected": collected, "source_sha256": sha256(source[1].encode()).hexdigest(),
        "browser": "Chrome " + browser.version, "viewport": _VIEW, "visuals": visuals, "behavior": behavior,
    }, {side: data for side, (data, _) in dark.items()}
