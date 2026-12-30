"""Opt-in live interactive / SPA, real-media, forced-colors, and keyboard-focus runner."""
from __future__ import annotations

import asyncio
from collections import Counter, defaultdict
from itertools import chain
import json
import os
from pathlib import Path
import re
from urllib.parse import quote, unquote, urlsplit

import yaml

import axcheck
import chrome
import intent
import live_probes
import lookcheck
import pagecheck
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
    "state-operational-states",
    "shape-text-alternatives",
})


def automation_sets():
    """Return canonical (pagecheck, lookcheck, livecheck) automated rule-ID sets."""
    return pagecheck.RULES, lookcheck.RULES, LIVE_RULES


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
    ".ico": "image/x-icon",
    ".woff2": "font/woff2",
    ".woff": "font/woff",
    ".ttf": "font/ttf",
    ".otf": "font/otf",
}
_LIVE_SUFFIXES = tuple(_MIME_MAP)
_LIVE_SECONDS = 120

_HAS_DARK_SCHEME_JS = r"""(() => {
    const theme = /prefers-color-scheme|color-scheme\s*:\s*[^;]*dark|light-dark\(/i;
    if (document.querySelector('meta[name=color-scheme i][content~=dark i], [media*="prefers-color-scheme" i]'))
        return true;
    for (const el of document.querySelectorAll('[style*="scheme" i],[style*="light-dark" i]'))
        if (theme.test(el.getAttribute('style'))) return true;
    const visited = new Set();
    const scan = sheet => {
        if (!sheet || visited.has(sheet)) return false;
        visited.add(sheet);
        try {
            for (const rule of sheet.cssRules)
                if (theme.test(rule.cssText) || scan(rule.styleSheet)) return true;
        } catch (e) {}
        return false;
    };
    return [...document.styleSheets, ...document.adoptedStyleSheets].some(scan);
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


async def _route_live(context, url, folder, base):
    """Use the same sandbox and origin boundary in each independent live pass."""
    parts = urlsplit(url)
    origin = f"{parts.scheme}://{parts.netloc}"
    if folder is None:
        async def serve(route):
            if _same_origin(route.request.url, origin):
                await route.continue_()
            else:
                await route.abort()
    else:
        prefix = len(urlsplit(base).path)

        async def serve(route):
            req_url = route.request.url
            if not req_url.startswith(base):
                return await route.abort()
            try:
                rel = unquote(urlsplit(req_url).path[prefix:], errors="strict")
                if "\\" in rel or ":" in rel or any(not p or p.endswith((".", " ")) for p in rel.split("/")):
                    return await route.abort()
                file = pagecheck.local_path(folder / rel, _LIVE_SUFFIXES)
                data = file.read_bytes()
            except (OSError, ValueError):
                return await route.abort()
            await route.fulfill(body=data, content_type=_MIME_MAP[file.suffix.lower()])

    await context.route("**/*", serve)
    return origin


# Only requests for rendering inputs count here. A fetch to a URL ending in
# .js may be polling, and network idle by itself says nothing about success.
_INPUTS = {"script": "scripts", "stylesheet": "styles", "font": "fonts", "image": "media", "media": "media"}
# Shared by all screens, resizes and theme switches in one named state.
_RENDER_SECONDS = 2.5
_GAP_TEXT = {
    "scripts": "one or more page scripts unavailable, blocked or still loading",
    "styles": "stylesheet unavailable, blocked or still loading",
    "fonts": "fonts unavailable or still loading",
    "media": "picture or media unavailable, blocked or still loading",
    "resources": "main document still loading",
    "unsettled": "rendered content or controls did not settle within the observation window",
}


class _NavigationError(ValueError):
    """The requested main document cannot be used for observation or further actions."""


class _LiveCapture:
    """Observe the main document and its rendering inputs, without requesting anything."""

    def __init__(self, page, origin):
        self.page = page
        self.origin = origin
        self.state = "initial"
        self.broken_resources = {}
        self.issues = set()
        self._main = None
        self._ready = asyncio.Event()
        self._changed = asyncio.Event()
        self._parsed = False
        self._remaining = _RENDER_SECONDS
        self.unsettled = False
        self._effect_document = None
        self.outcome = None
        self.changed = None
        self._error = None
        self._pending = {}
        self._redirects = {}
        self._missing = set()
        page.on("request", self._request)
        page.on("response", self._response)
        page.on("requestfailed", self._failed)
        page.on("requestfinished", self._finished)
        page.on("domcontentloaded", self._loaded)

    def begin_visit(self):
        # Only a deliberate load of the starting URL can recover from a failed
        # navigation. A later redirect or a script on an error page cannot.
        self._main = None
        self._ready.clear()
        self._error = None
        self.state = "initial"
        self._parsed = False
        self._remaining = _RENDER_SECONDS
        self.unsettled = False
        self.outcome = None
        self.changed = None

    def _loaded(self, _page):
        self._parsed = True
        self._changed.set()

    def _request(self, request):
        kind = request.resource_type
        if kind not in _INPUTS and kind != "document":
            return
        if request.frame != self.page.main_frame:
            return
        if request.is_navigation_request():
            self._main = request
            self._ready.clear()
            self._parsed = False
        elif kind in _INPUTS:
            # Keep the initiating state and original URL through redirects.
            self._pending[request] = self._redirects.pop(request.redirected_from, None) or (
                self._main, self.state, request.url.partition("#")[0],
            )

    def _response(self, response):
        request = response.request
        if request != self._main and request not in self._pending:
            return
        status = response.status
        if status in (301, 302, 303, 307, 308) and response.headers.get("location"):
            if request in self._pending:
                self._redirects[request] = self._pending.pop(request)
            return
        mime = response.headers.get("content-type", "").partition(";")[0].strip().lower()
        usable = 200 <= status < 300 and status not in (204, 205)
        if request == self._main:
            # A 204 may leave the old page in place. A 404 can look exactly
            # like an app screen. Neither is evidence about the destination.
            if not usable or status == 206:
                self._error = f"The live main document returned HTTP {status} instead of a usable HTML page."
            elif mime != "text/html":
                self._error = "The live main document was not an HTML page."
            elif not _same_origin(response.url, self.origin):
                self._error = "The live main document left the permitted origin."
            self._missing.clear()
            self._ready.set()
            self._changed.set()
        elif not usable or (request.resource_type == "stylesheet" and mime != "text/css") or mime == "text/html":
            self._failed(request, status)

    def _finished(self, request):
        source = self._pending.pop(request, None)
        if source and source[0] == self._main:
            # A later successful retry can supply the input for another
            # state, without erasing the earlier failure.
            self._missing.discard((request.resource_type, source[2]))
            self._changed.set()

    def _failed(self, request, status=None):
        if request == self._main:
            self._error = self._error or "The live main document did not load."
            self._ready.set()
            self._changed.set()
            return
        source = self._pending.pop(request, None) or self._redirects.pop(request, None)
        if not source:
            return
        document, state, url = source
        code = _INPUTS[request.resource_type]
        self.issues.add((state, code))
        if document == self._main:
            self._missing.add((request.resource_type, url))
            self._changed.set()
        # A cancelled or policy-blocked request is not a broken local path.
        if code not in ("styles", "scripts") or not _same_origin(url, self.origin):
            return
        if status is None and request.failure == "net::ERR_ABORTED":
            return
        path = urlsplit(url).path
        resources = self.broken_resources.setdefault(state, {})
        if len(resources) < 10:
            resources.setdefault(path, f"{status} {path}" if status else path)

    def check_document(self):
        if self._error:
            raise _NavigationError(self._error)
        if not self._ready.is_set() or not _same_origin(self.page.url, self.origin):
            raise _NavigationError("No usable same-origin HTML main document was loaded.")

    async def wait_document(self, timeout=10_000):
        # A key press can return before navigation commits. Hash changes and
        # pushState do not issue document requests and need no new response.
        if not self._ready.is_set() and not self._error:
            try:
                await asyncio.wait_for(self._ready.wait(), timeout / 1000)
            except asyncio.TimeoutError:
                raise _NavigationError("The live main document did not finish navigating.") from None
        self.check_document()

    def _loading(self):
        for request, (doc, _, url) in chain(self._pending.items(), self._redirects.items()):
            if doc == self._main:
                yield request.resource_type, url

    async def wait_inputs(self):
        """Wait only for the parser and tracked render requests, not polling or other frames."""
        if not self._remaining or (self._parsed and not any(self._loading())):
            return False

        async def drain():
            while not self._error and (not self._parsed or any(self._loading())):
                self._changed.clear()
                await self._changed.wait()

        clock = asyncio.get_running_loop().time
        start = clock()
        try:
            await asyncio.wait_for(drain(), self._remaining)
        except asyncio.TimeoutError:
            self._remaining = 0
        else:
            self._remaining = max(0, self._remaining - (clock() - start))
        await self.wait_document()
        return True

    async def wait_render(self, *, explicit=False):
        """Spend one shared input/render budget at entry to the state, including redirects."""
        from playwright.async_api import TimeoutError

        await self.wait_document()
        await self.wait_inputs()
        clock = asyncio.get_running_loop().time
        while self._remaining:
            start = clock()
            ms = self._remaining * 1000
            try:
                # Playwright rebinds this predicate if a delayed navigation
                # destroys the execution context; the timeout does not restart.
                ready = await self.page.wait_for_function(
                    live_probes._RENDER_READY_JS, arg={"budget": ms, "explicit": explicit}, timeout=ms,
                )
                await ready.dispose()
            except TimeoutError:
                self._remaining = 0
                await self.wait_document()
                break
            self._remaining = max(0, self._remaining - (clock() - start))
            await self.wait_document()
            # A late mount can start a new script, font or image request.
            if not await self.wait_inputs():
                return
        self.unsettled = True

    def paint_blocked(self):
        # Once the state's wait budget expires, the parser or a stylesheet
        # may still be holding up animation frames. Keep the gap, don't wait
        # for the same input again on every screen.
        return not self._remaining and (not self._parsed or any(
            kind in ("stylesheet", "font") for kind, _ in self._loading()
        ))

    def _unavailable(self):
        return chain(self._missing, self._loading())

    def gaps(self):
        gaps = {_INPUTS[kind] for kind, _ in self._unavailable()}
        if not self._parsed:
            gaps.add("resources")
        if self.unsettled:
            gaps.add("unsettled")
        return gaps

    def missing_images(self):
        return [url for kind, url in self._unavailable() if kind == "image"]

    def finish_state(self):
        self.check_document()
        self.issues.update((state, _INPUTS[request.resource_type])
                           for request, (_, state, _) in chain(self._pending.items(), self._redirects.items()))

    def begin_step(self, step):
        self.finish_state()
        self.state = step.get("name", self.state)
        self._remaining = _RENDER_SECONDS
        self.unsettled = False
        self.outcome = None
        self.changed = None

    async def isolated(self, send, expression):
        """Keep comparisons and local probes private, even after a navigation."""
        self.check_document()
        if self._main != self._effect_document:
            frame = (await send("Page.getFrameTree"))["frameTree"]["frame"]
            world = await send("Page.createIsolatedWorld", {"frameId": frame["id"]})
            self._effect_world = world["executionContextId"]
            self._effect_document = self._main
        result = await send("Runtime.evaluate", {
            "expression": expression,
            "contextId": self._effect_world, "returnByValue": True, "awaitPromise": True,
        })
        self.check_document()
        if "exceptionDetails" in result:
            raise ValueError("The live state could not be measured.")
        return result["result"].get("value")

    async def step_effect(self, send, *, before):
        if self.unsettled:
            # A moving destination is not a comparable result or a no-op.
            if self._effect_document == self._main:
                await self.isolated(send, "delete globalThis.__dvBeforeStep")
            return
        effect = await self.isolated(send, f"({live_probes._STEP_EFFECT_JS})({json.dumps(before)})")
        if not before:
            self.outcome = effect["outcome"]
            self.changed = effect["changed"]


def load_steps(path: str | Path | None) -> list[dict]:
    """Load and validate an optional YAML list of interaction steps."""
    if path is None:
        return []
    file = pagecheck.local_path(Path(path), (".yaml", ".yml"))
    try:
        return parse_steps(file.read_bytes())
    except OSError as exc:
        raise ValueError(f"Could not read steps file: {exc}") from None


def parse_steps(data: bytes) -> list[dict]:
    """Validate the exact step bytes covered by the caller's evidence."""
    try:
        steps = yaml.safe_load(data.decode("utf-8"))
    except (UnicodeDecodeError, yaml.YAMLError):
        raise ValueError("Could not read steps file as UTF-8 YAML.") from None
    if not isinstance(steps, list) or not steps:
        raise ValueError("Steps file must be a nonempty YAML list of steps.")
    actions = {"click", "fill", "press", "wait_ms", "wait_for"}
    allowed_keys = actions | {"name", "value"}
    names = {"initial"}
    for idx, item in enumerate(steps, 1):
        if not isinstance(item, dict):
            raise ValueError(f"Step #{idx}: expected a mapping.")
        if item.keys() - allowed_keys:
            raise ValueError(f"Step #{idx}: unknown key(s).")
        name = item.get("name")
        if not isinstance(name, str) or not name.strip():
            raise ValueError(f"Step #{idx}: missing nonempty name.")
        if name.strip() in names:
            raise ValueError(f"Step #{idx}: names must be unique; initial is reserved.")
        names.add(name.strip())
        if actions.isdisjoint(item):
            raise ValueError(f"Step #{idx}: needs at least one of click, fill, press, wait_ms or wait_for.")
        for key in ("click", "fill", "press", "wait_for"):
            if key in item and (not isinstance(item[key], str) or not item[key].strip()):
                raise ValueError(f"Step #{idx}: {key} requires a nonempty string.")
        if ("fill" in item or "value" in item) and not isinstance(item.get("value"), str):
            raise ValueError(f"Step #{idx}: value must be a string and is required for fill.")
        wait = item.get("wait_ms", 0)
        if type(wait) not in (int, float) or not 0 <= wait <= 10_000:
            raise ValueError(f"Step #{idx}: wait_ms must be between 0 and 10000.")
    return steps


async def _visit_live(page, url, *, capture):
    from playwright.async_api import Error

    capture.begin_visit()
    try:
        # Check the response at commit. A parser-blocking script can keep
        # DOMContentLoaded pending past the bounded render wait.
        await page.goto(url, wait_until="commit", timeout=30_000)
    except Error:
        # Chrome aborts some navigations (notably HTTP 204) before goto
        # returns. Prefer the recorded status over an error containing a URL.
        capture.check_document()
        raise
    await capture.wait_render()


async def _isolated_keyboard(browser, options, url, folder, base, on_error):
    """Probe the offline opening view without changing the scripted visit or its storage."""
    context = await browser.new_context(**options)
    try:
        origin = await _route_live(context, url, folder, base)
        page = await context.new_page()
        context.on("page", lambda popup: asyncio.create_task(popup.close()) if popup is not page else None)
        capture = _LiveCapture(page, origin)
        send = (await context.new_cdp_session(page)).send

        async def evaluate(expression):
            return await capture.isolated(send, expression)

        await _visit_live(page, url, capture=capture)
        if capture.unsettled:
            return None
        source = await evaluate(f"({live_probes._STEP_EFFECT_JS})(false)")
        page.on("pageerror", on_error)
        await evaluate(live_probes._GUARD_NAVIGATION_JS)
        sampled = {"state-no-focus-stealing"}
        rows = await live_probes._probe_keyboard(page, send, evaluate, sampled=sampled)
        capture.finish_state()
        return source, rows, sampled
    finally:
        await context.close()


_UNAVAILABLE_JS = """el => {
    if (el.matches(':disabled')) return true;
    let modal = false;
    for (let p = el; p; p = p.assignedSlot || p.parentElement || (p.parentNode instanceof ShadowRoot && p.parentNode.host)) {
        if ((!modal && p.inert) || p.matches('[aria-disabled=true i]')) return true;
        // Native modal dialogs escape inherited inertness, not aria-disabled.
        if (p.matches('dialog:modal')) modal = true;
    }
    return false;
}"""


async def _run_step(page, step, *, capture, timeout=10_000, send=None):
    """Run only authorized actions. Don't act on an error page, even within a compound step."""
    from playwright.async_api import Error

    async def target(key):
        # Unlike a readiness condition, an action must identify one control.
        loc = page.locator(step[key])
        disabled = "name" in step and await loc.evaluate(_UNAVAILABLE_JS, timeout=timeout)
        # Resolving a locator can itself span a delayed navigation.
        capture.check_document()
        if disabled:
            raise ValueError("Live step target is disabled or inert; the action was not performed.")
        return loc

    await capture.wait_inputs()
    observe = (send is not None and not capture.unsettled and "name" in step
               and not step.keys().isdisjoint(("click", "fill", "press")))
    capture.begin_step(step)
    actions = []
    try:
        if observe:
            await capture.step_effect(send, before=True)
        if "click" in step:
            control = await target("click")
            await control.click(timeout=timeout)
            await capture.wait_document(timeout)
            actions.append("click")
        if "fill" in step:
            control = await target("fill")
            await control.fill(step["value"], timeout=timeout)
            await capture.wait_document(timeout)
            actions.append("input")
        if "press" in step:
            await page.keyboard.press(step["press"])
            await capture.wait_document(timeout)
            actions.append("escape" if step["press"].lower() == "escape" else "key")
        if step.get("wait_ms"):
            await asyncio.sleep(step["wait_ms"] / 1000)
            await capture.wait_document(timeout)
    except Error:
        capture.check_document()
        if "name" in step:
            raise ValueError("Live step could not act on a unique, available control.") from None
        raise
    ready = None
    if "wait_for" in step:
        ready = page.locator(step["wait_for"]).filter(visible=True)
        visible = "els => els.some(el => el.checkVisibility({checkOpacity:true, checkVisibilityCSS:true}))"
        missing = "Live step wait_for did not find a visible matching element."
        clock = asyncio.get_running_loop().time
        deadline = clock() + timeout / 1000
        try:
            await ready.first.wait_for(state="visible", timeout=timeout)
            # Playwright's visible filter includes opacity:0. Keep resolving
            # the selector, not a stale handle, until the requested UI shows.
            while not await ready.evaluate_all(visible):
                capture.check_document()
                remaining = deadline - clock()
                if remaining <= 0:
                    raise ValueError(missing)
                await asyncio.sleep(min(remaining, 0.05))
        except Error:
            capture.check_document()
            raise ValueError(missing) from None
    # Revealing the requested UI may itself initiate scripts, styles and media.
    await capture.wait_render(explicit=ready is not None)
    if ready is not None and not await ready.evaluate_all(visible):
        raise ValueError(missing)
    if observe:
        await capture.step_effect(send, before=False)
    return actions


async def _observe_state(page, send, evaluate, bounds, *, capture, initial=False, looks=(), evidence=None, visuals=None):
    """Run samplePage + pixel contrast + spacing + 200% zoom + 320px reflow (plus optional dark & lookcheck) on the live DOM."""
    gaps = set()
    if visuals is not None:
        visuals[capture.state] = {}

    async def sample(**options):
        if await capture.wait_inputs():
            await live_probes._settle(page, evaluate, capture=capture)
        gaps.update(capture.gaps())
        if options.get("pixels") and "media" in gaps:
            options["missingImages"] = capture.missing_images()
        return await evaluate(f"samplePage(globalThis, {json.dumps(options | {'live': True})})")

    async def capture_screens(scheme, *, captions=True):
        if visuals is not None:
            await pagecheck._screenshot(send, evaluate, visuals[capture.state], scheme)
        screens_out, px_out = [], []
        while True:
            shot = await sample(floor=bounds["target_px"], pixels=True, captions=captions)
            gaps.update(code for where, code in shot["missing"] if where == "document" and code in _GAP_TEXT)
            px_out.extend(await pagecheck.capture_pixel_runs(send, evaluate, shot, scheme, bounds, "styles" in gaps))
            screens_out.append(shot)
            if scheme == "light" and len(screens_out) == 1:
                await evaluate("globalThis.__dvEphemeral.pause()")
            if not await sample(advance=True):
                break
            if len(screens_out) >= pagecheck._SCREENS:
                screens_out[-1]["missing"].append(["document", "length"])
                break
            await live_probes._settle(page, evaluate, capture=capture)
        return screens_out, px_out

    async def sample_look():
        gaps.update(capture.gaps())
        facts = await evaluate("sampleLook(globalThis)")
        return facts | dict(unstyled="styles" in gaps, unscripted=False)

    async def judge_look(facts, **options):
        options = json.dumps(options | dict(limits=policy.LIMITS))
        return await evaluate(f"judgeLook({json.dumps(facts)}, {options})")

    # An authored action can leave the page scrolled. Don't mistake our
    # reset, panel traversal or responsive projections for page transitions.
    await evaluate("scrollY && globalThis.__dvEphemeral.pause()")
    await evaluate("window.scrollTo({top: 0, behavior: 'instant'})")
    await live_probes._settle(page, evaluate, capture=capture)
    day = await sample_look() if initial else None
    light, pixel_runs = await capture_screens("light")
    # Inspect the requested live view, before a resize, theme switch or keyboard
    # sweep can close a responsive panel or change the active controls.
    ax_data = await axcheck.inspect_ax_tree(send)
    image_count, images = await live_probes._probe_broken_images(evaluate, page_origin=capture.origin)

    dark, night = None, None
    if await evaluate(_HAS_DARK_SCHEME_JS):
        await page.emulate_media(color_scheme="dark")
        try:
            await evaluate("window.scrollTo({top: 0, behavior: 'instant'})")
            await live_probes._settle(page, evaluate, capture=capture)
            if initial:
                night = await sample_look()
            dark, dark_pixels = await capture_screens("dark", captions=False)
            pixel_runs.extend(dark_pixels)
            dark_count, dark_images = await live_probes._probe_broken_images(evaluate, page_origin=capture.origin)
            for row in dark_images:
                row["scheme"] = "dark"
            images.extend(dark_images)
        finally:
            await page.emulate_media(color_scheme="light")
            await live_probes._settle(page, evaluate, capture=capture)

    await evaluate("window.scrollTo({top: 0, behavior: 'instant'})")
    spacing = await sample(spacing=True)
    zoom = await sample(zoom=True)
    await page.set_viewport_size({"width": 320, "height": 800})
    await live_probes._settle(page, evaluate, capture=capture)
    reflow = await sample(reflow=True)
    await page.set_viewport_size({"width": 568, "height": 320})
    await live_probes._settle(page, evaluate, capture=capture)
    orientation = await sample(reflow=True)
    await page.set_viewport_size({"width": 1280, "height": 800})
    await live_probes._settle(page, evaluate, capture=capture)

    asked = {}
    if day is not None and "glass" in looks and day["layers"]:
        for name, feature, value in pagecheck._REQUESTS:
            solid = day
            if await evaluate(f"({_HAS_FEATURE_JS})({json.dumps(feature)})"):
                await send("Emulation.setEmulatedMedia", {"features": [{"name": feature, "value": value}]})
                try:
                    await evaluate("window.scrollTo({top: 0, behavior: 'instant'})")
                    await live_probes._settle(page, evaluate, capture=capture)
                    solid = await sample_look()
                finally:
                    await send("Emulation.setEmulatedMedia", {"features": []})
                    await live_probes._settle(page, evaluate, capture=capture)
            asked[name] = dict(layers=solid["layers"])

    # Judge the entire state against one set of caveats. A missing import
    # discovered on resize or in dark mode may also affect the earlier shots.
    gaps.update(capture.gaps())
    light[0]["missing"].extend(["document", code] for code in sorted(gaps))
    if "styles" in gaps:
        for row in pixel_runs:
            row["unstyled"] = True
        for facts in (day, night):
            if facts is not None:
                facts["unstyled"] = True
    samples = dict(light=light, dark=dark, reflow=reflow, orientation=orientation, spacing=spacing, zoom=zoom, whole=True)
    report = await evaluate(f"judgePage({json.dumps(samples)}, {json.dumps(bounds)})")
    pagecheck._recheck(samples, report, bounds)
    pagecheck.merge_pixel_runs(report, pixel_runs, bounds)
    for row in report["findings"]:
        reason = row.get("reason")
        if row["status"] == "UNKNOWN" and reason in gaps:
            row["state"] = capture.state
            if row["rule"] == "color-contrast" and "document" in row["places"]:
                row["observed"] = _GAP_TEXT[reason]
                row.pop("disposition_reason", None)
                if reason == "unsettled":
                    row["next"] = "Repeat with wait_for set to a visible element specific to the expected state."
        if "scripts" in row.get("unless", ()):
            row["disposition_reason"] = row["disposition_reason"].replace("page scripts were not run", _GAP_TEXT["scripts"])
        if row.get("audit") == "pixel-contrast" and "styles" in gaps:
            row["review"] = "styles"
            row["observed"] += "; a stylesheet is missing, so the real colours may differ"
            row["next"] = "Load all stylesheets and repeat the pixel measurement."

    has, faces = [], []
    if day is not None:
        faces = [(day, await judge_look(day, claims=[name for name in looks if name != "dark" or not night], asked=asked))]
        if night is not None:
            faces.append((night, await judge_look(night, claims=list(looks))))
        has = await evaluate(f"pageLooks({', '.join(json.dumps(judged) for _, judged in faces)})")
        if not all(lookcheck.agrees(*face) for face in faces):
            raise ValueError(pagecheck._DISAGREE)
        pagecheck._hold_to_claims(report, faces, looks)

    axcheck.merge_ax_findings(report, ax_data)
    report["findings"].extend(images)
    private = None
    if evidence is not None:
        evidence[capture.state] = private = {"anchors": {}}
    sites = await pagecheck._sample_sites(evaluate, samples, report, capture.state, private=private, pending_probes=True)
    measured = report["samples"][capture.state]
    measured.update(ax_tree=report["observations"]["ax_tree"], images=image_count)
    if dark is not None:
        measured["dark_images"] = dark_count
    if capture.outcome is not None:
        measured["outcome"] = capture.outcome
    return report, pixel_runs, has, faces, sites


async def _inspect_live_async(target, bounds, *, touch=False, root=None, steps=(), browser=None, looks=(), evidence=None,
                              visuals=None):
    from playwright.async_api import Error, async_playwright

    url, folder, base = _open_live(target, root)
    sandboxed = folder is not None
    playwright = None
    owns_browser = browser is None
    context = None
    try:
        if owns_browser:
            playwright = await async_playwright().start()
            try:
                browser = await chrome.launch(playwright, offline=sandboxed)
            except Error:
                raise ValueError("Google Chrome didn't start, so nothing was measured.") from None
        options = dict(
            offline=sandboxed,
            service_workers="block",
            java_script_enabled=True,
            accept_downloads=False,
            has_touch=touch,
            color_scheme="light",
            viewport={"width": 1280, "height": 800},
        )
        context = await browser.new_context(**options)
        state_names = ["initial"]
        page_errors: dict[str, list[str]] = {}
        page_origin = await _route_live(context, url, folder, base)

        page = await context.new_page()
        capture = _LiveCapture(page, page_origin)

        def record_error(errors, err):
            if len(errors) < 10:
                errors.append(re.sub(r"\?\S+", "", str(err))[:200])

        page.on("pageerror", lambda err: record_error(page_errors.setdefault(capture.state, []), err))
        # Auto-close unexpected popups spawned after the main page exists.
        context.on("page", lambda popup: asyncio.create_task(popup.close()) if popup is not page else None)
        # Observe from document creation, but keep the observer and its
        # results out of the page's JavaScript world, including on navigation.
        session = await context.new_cdp_session(page)
        send = session.send
        worlds = {}

        def created(event):
            ctx = event["context"]
            if ctx["name"] == "designverify-live":
                worlds[ctx["auxData"]["frameId"]] = ctx["id"]

        session.on("Runtime.executionContextCreated", created)
        await send("Runtime.enable")
        await send("Page.enable")
        await send("Page.addScriptToEvaluateOnNewDocument", {
            "source": live_probes._EPHEMERAL_OBSERVER_JS, "worldName": "designverify-live",
        })
        # Run the copy before the real visit starts: Tab and Escape can consume
        # a control, and even waiting for the sweep can expire a timed panel.
        keyboard = None
        if sandboxed and steps:
            key_errors = []
            keyboard = await _isolated_keyboard(browser, options, url, folder, base,
                                                 lambda err: record_error(key_errors, err))
        await _visit_live(page, url, capture=capture)
        if keyboard is not None:
            # A fresh visit is not necessarily the same opening state. Keep
            # the unexercised-keyboard review if its visible signals differ.
            if capture.unsettled or keyboard[0] != await capture.isolated(send, f"({live_probes._STEP_EFFECT_JS})(false)"):
                keyboard = None
            elif key_errors:
                initial_errors = page_errors.setdefault("initial", [])
                initial_errors.extend(key_errors[:10 - len(initial_errors)])
        scripts = "\n".join(Path(__file__).with_name(name).read_text(encoding="utf-8") for name in pagecheck._SCRIPTS)
        loader = world = None

        async def evaluate(expression):
            capture.check_document()
            result = await send("Runtime.evaluate", dict(expression=expression, contextId=world, returnByValue=True, awaitPromise=True))
            capture.check_document()
            if "exceptionDetails" in result:
                raise ValueError("DesignVerify could not evaluate the live page.")
            return result["result"].get("value")

        async def bind_document():
            nonlocal loader, world
            frame = (await send("Page.getFrameTree"))["frameTree"]["frame"]
            if frame["loaderId"] != loader:
                loader = frame["loaderId"]
                world = worlds[frame["id"]]
                await evaluate(scripts)

        names_map = {}
        names_by_place = defaultdict(dict)

        async def record_names(places):
            todo = sorted({p for p in places if capture.state not in names_by_place[p]})
            if not todo:
                return
            named = await evaluate(f"samplePage(globalThis, {{names: {json.dumps(todo)}}})")
            for place, name in zip(todo, named):
                labels = names_by_place[place]
                labels[capture.state] = name
                names_map[place] = (name if len(set(labels.values())) == 1 else
                                    "; ".join(f"{state}: {label}" for state, label in labels.items()))

        def places_of(rows):
            return {p for row in rows for p in row.get("places") or [row["where"]]}

        await bind_document()
        report, pixel_runs, has_looks, faces, sites = await _observe_state(
            page, send, evaluate, bounds, capture=capture, initial=True, looks=looks, evidence=evidence, visuals=visuals,
        )
        counts = report["counts"]
        # Runtime errors and failed resources are monitored from before navigation.
        sampled = {"state-operational-states"}

        def record(rows, *rules):
            report["findings"].extend(rows)
            sampled.update(rules)

        episodes = await live_probes._probe_ephemeral_dwell(evaluate, sampled, state_names)
        record(await live_probes._probe_forced_colors(send, evaluate, capture=capture))
        record(await live_probes._probe_layout_shift(evaluate), "time-layout-shift")
        record(await live_probes._probe_reduced_motion(send, evaluate, capture=capture), "time-motion")
        record(await live_probes._probe_reduced_transparency(send, evaluate, capture=capture), "depth-effects")
        record(await live_probes._probe_dead_controls(evaluate), "state-dead-controls")
        record(await live_probes._probe_print_pagination(page, evaluate, capture=capture), "space-print-pagination")
        record(await live_probes._probe_audio_exclusivity(evaluate), "time-audio-separation")
        record(await live_probes._probe_font_loading_and_synthesis(evaluate), "type-font-loading", "type-font-synthesis")
        record(await live_probes._probe_svg_interpolation(evaluate), "shape-interpolation-bounds")

        # Even a focus, hover, key or input event can commit a server action.
        # Only a file served from the offline sandbox permits unsolicited input.
        if sandboxed:
            await record_names(places_of(report["findings"]) | {row["id"] for row in pixel_runs})
            if not steps:
                await evaluate(live_probes._GUARD_NAVIGATION_JS)
                record(await live_probes._probe_keyboard(page, send, evaluate, sampled=sampled), "state-no-focus-stealing")
            elif keyboard is not None:
                record(keyboard[1], *keyboard[2])
            if "state-focus-visible" in sampled:
                report["findings"] = [
                    f for f in report["findings"]
                    if not (f["rule"] == "state-focus-visible" and f["observed"] == "keyboard interaction not exercised")
                ]
            if not steps:
                record(await live_probes._probe_character_shortcuts(page, evaluate, sampled))
                record(await live_probes._probe_input_preservation(page, evaluate, sampled))
                record(await live_probes._probe_click_not_hover(page, evaluate, sampled))
                record(await live_probes._probe_ime_composition(page, evaluate, sampled))
                record(await live_probes._probe_boundary_data(evaluate, sampled))
                record(await live_probes._probe_input_normalization(evaluate, sampled))
                if "styles" not in capture.gaps():
                    record(await live_probes._probe_state_contrast(
                        page, send, evaluate, capture=capture, bounds=bounds, record_names=record_names,
                        capture_pixel_runs=pagecheck.capture_pixel_runs,
                    ))
                    feedback = await live_probes._probe_component_states(page, send, evaluate, sampled, capture=capture)
                    await record_names(places_of(feedback))
                    record(feedback)
                record(await live_probes._probe_direct_links(page, evaluate, sampled, capture=capture))
                record(await live_probes._probe_aria_toggles_and_dead_buttons(page, evaluate, sampled))

        await record_names(
            places_of(report["findings"])
            | places_of(row for _, judged in faces for row in judged["findings"])
            | {row["id"] for row in pixel_runs}
        )
        # Run reload-based persistence probe after isolated-world evaluations finish.
        if sandboxed and not steps:
            for finding in await live_probes._probe_persistence(page, evaluate, sampled, capture=capture):
                report["findings"].append(finding)
                names_map.setdefault(finding["where"], finding["where"])

        pagecheck._save_anchors(report, "initial", sites, report["findings"])

        # Equal measurements at a reused path need not concern the same element.
        # Include every grouped failure site, but still collapse identical repeats.
        def occurrence(row, sites):
            # AX backend numbers and DOM paths are document-local. Image
            # probes already collapse repeats by actual element, not path.
            key = loader, row["rule"], row["where"]
            if row["status"] == "UNKNOWN" or row.get("audit") in ("broken-image-live", "step-no-change"):
                return key + (capture.state,)
            if row["status"] != "FAIL":
                return key
            _, _, anchors = sites
            places = row.get("places") or (row["where"],)
            return key + tuple(anchors.get(path.partition(" [childNodes[")[0]) for path in places)

        seen = defaultdict(list)
        if steps:
            for row in report["findings"]:
                seen[occurrence(row, sites)].append(row)
        step_results = []
        for step in steps:
            state_names.append(step["name"])
            target_info = None
            if not step.keys().isdisjoint(("click", "fill", "press")):
                target_info = await evaluate(f"({live_probes._STEP_TARGET_JS})({json.dumps(step.get('click'))})")
            prev_sel = target_info["sel"] if target_info else None
            if prev_sel:
                await record_names([prev_sel])
            tab_url_before = page.url if "click" in step and target_info and target_info["tab"] else None
            await evaluate("globalThis.__dvEphemeral.resume()")
            await _run_step(page, step, capture=capture, send=send)
            # Never issue a CDP evaluation against a replaced document.
            await bind_document()
            candidates = []
            if (sandboxed and capture.changed is False and target_info and target_info["button"]
                    and "click" in step and step.keys().isdisjoint(("fill", "press", "wait_for"))):
                candidates.append({
                    "status": "REVIEW", "rule": "state-dead-controls", "audit": "step-no-change",
                    "where": prev_sel,
                    "observed": "click produced no observed change to visible text, control state or route",
                    "expected": "the action has an observable result",
                    "next": "Check the effect and use wait_for to identify the expected visible result.",
                })
            if tab_url_before is not None:
                sampled.add("state-direct-links")
            if tab_url_before is not None and page.url == tab_url_before:
                candidates.append({
                    "status": "REVIEW",
                    "rule": "state-direct-links",
                    "audit": "tab-view-without-url-state",
                    "where": prev_sel,
                    "observed": f"tab step '{step['name']}' did not update the URL",
                    "expected": "primary view switches update the URL hash, query or path so links restore the view",
                    "next": "Sync active tab/view state with location.hash, query parameters or History API pushState/replaceState.",
                })
            candidates.extend(await live_probes._probe_live_announcements(evaluate))
            # Focus recovery check: if previously focused node disconnected and focus fell back to body.
            if prev_sel:
                lost = await evaluate("""(() => {
                    const prev = globalThis.__dvPrevEl;
                    delete globalThis.__dvPrevEl;
                    if (!prev) return null;
                    const atBody = !document.activeElement || document.activeElement === document.body || document.activeElement === document.documentElement;
                    return !prev.isConnected && atBody;
                })()""")
                if lost is not None:
                    sampled.add("state-focus-recovery")
                if lost:
                    candidates.append({
                        "status": "REVIEW",
                        "rule": "state-focus-recovery",
                        "audit": "focus-lost",
                        "where": prev_sel,
                        "observed": f"focused element disappeared after step '{step['name']}' and focus fell back to body",
                        "expected": "focus moves to a valid neighbouring control or heading when its target vanishes",
                        "next": "Move focus programmatically to a logical neighbour or container after deleting or collapsing the focused item.",
                    })
            modal_probe = sandboxed and len(state_names) == len(steps) + 1
            step_report, step_pixels, _, _, sites = await _observe_state(
                page, send, evaluate, bounds, capture=capture, evidence=evidence, visuals=visuals,
            )
            episodes.extend(await live_probes._probe_ephemeral_dwell(evaluate, sampled, state_names))
            # Identical findings deduplicate, but every state contributes its full denominator.
            report["samples"].update(step_report["samples"])
            report["observations"].setdefault("states", {})[step["name"]] = step_report["observations"]
            sampled.update(pagecheck.sampled_rules(step_report))
            for key in ("text_runs", "text_unmeasured", "text_skipped", "targets", "targets_unmeasured"):
                counts[key] += step_report["counts"][key]
            # Escape would close a dialog needed by subsequent steps.
            if modal_probe:
                modal_sel = await evaluate(live_probes._OPEN_MODAL_JS)
                if modal_sel:
                    await record_names(places_of(step_report["findings"]) | {row["id"] for row in step_pixels})
                    await evaluate(live_probes._GUARD_NAVIGATION_JS)
                    step_report["findings"].extend(await live_probes._probe_modal_focus(page, evaluate, modal_sel))
                    sampled.add("state-modal-focus")
            candidates.extend(step_report["findings"])
            new = []
            for row in candidates:
                previous = seen[occurrence(row, sites)]
                if row not in previous:
                    previous.append(row)
                    new.append(row)
            pagecheck._save_anchors(report, step["name"], sites, new)
            step_results.append((step["name"], new))
            await record_names(places_of(row for row in new if row.get("audit") not in (
                "focus-lost", "tab-view-without-url-state", "step-no-change",
            )) | {row["id"] for row in step_pixels})

        for state, findings in step_results:
            for row in findings:
                row["state"] = state
            report["findings"].extend(findings)

        # Repeated episodes are separate evidence, even at the same path.
        # Never read a name from a vanished node's potentially reused slot.
        for row in episodes:
            names_map.setdefault(row["where"], row["where"])
        report["findings"].extend(episodes)

        # Include late observations (including the persistence reload) exactly
        # once per affected state, outside the cross-state DOM deduplication.
        await capture.wait_inputs()
        capture.finish_state()
        if page_errors or capture.broken_resources or capture.issues:
            names_map.setdefault("document", "document")
        reported = {(row.get("state"), row.get("reason")) for row in report["findings"] if row["status"] == "UNKNOWN"}
        for state, code in sorted(capture.issues - reported):
            report["findings"].append({
                "status": "UNKNOWN", "rule": "state-operational-states", "reason": code,
                "state": state, "where": "document", "observed": _GAP_TEXT[code],
                "expected": "rendering inputs available during observation",
                "next": "Provide the missing inputs and repeat this state.",
            })
        for state, errors in page_errors.items():
            report["findings"].append({
                "status": "FAIL",
                "rule": "state-operational-states",
                "audit": "runtime-page-error",
                "where": "document",
                "state": state,
                "observed": f"{len(errors)} uncaught runtime JS error(s): {errors[0]}",
                "expected": "zero uncaught runtime JavaScript errors during load and interaction",
                "next": "Fix the thrown JavaScript exception and verify the page runs cleanly in Chrome.",
            })
        for state, resources in capture.broken_resources.items():
            sample = ", ".join(list(resources.values())[:3])
            report["findings"].append({
                "status": "REVIEW",
                "rule": "state-operational-states",
                "audit": "broken-local-resource",
                "where": "document",
                "state": state,
                "observed": f"{len(resources)} stylesheet/script resource(s) failed to load: {sample}",
                "expected": "every referenced same-origin script and stylesheet resolves cleanly",
                "next": "Fix the missing path or remove the dead script/stylesheet reference.",
            })

        intent.annotate(report["findings"])

        tally = Counter(f["status"] for f in report["findings"])
        for status in ("FAIL", "REVIEW", "UNKNOWN"):
            counts[status] = tally[status]
        for measured, missing, ratio in (("text_runs", "text_unmeasured", "text_coverage"),
                                         ("targets", "targets_unmeasured", "target_coverage")):
            total = counts[measured] + counts[missing]
            counts[ratio] = counts[measured] / total if total else None
        counts["complete"] = not (counts["text_unmeasured"] or counts["targets_unmeasured"] or counts["UNKNOWN"])

        report["names"] = names_map
        report["looks"] = has_looks
        report["live"] = True
        samples = report["samples"].values()
        if any(s["images"] or s.get("dark_images") for s in samples):
            sampled.add("shape-text-alternatives")
        report["live_rules"] = sorted(sampled)
        report["states"] = state_names
        interaction_note = ("Automatic keyboard-focus probing was limited to the offline local file."
                            if sandboxed else "No automatic control interactions on servers, including localhost.")
        ax_note = ("CDP accessibility tree" if all(axcheck.tree_available(s["ax_tree"]) for s in samples)
                   else "CDP accessibility tree (unavailable or incomplete in some states)")
        report["scope"] = (
            "Live Chrome with scripts enabled and only available local, same-origin or inline images. "
            f"Sampled states: {', '.join(state_names)}. Each state: light at 1280 × 800, "
            f"{ax_note}, target boxes, 200% font size, increased text spacing, 320 × 800 and 568 × 320 reflow. "
            "Each state in light and, where declared, dark scheme: flat and composited pixel contrast where "
            "measurable and visible image load checks. Initial state only: looks, forced colors, reduced motion, "
            f"reduced transparency, layout shift (CLS) and print. {interaction_note} "
            "Not compliance or release approval."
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


def inspect_live(target: str, profile: dict, *, touch: bool = False, root: str | None = None, looks=(), steps=()):
    """Run live checks in Chrome with already validated interaction steps."""
    bounds = pagecheck.limits(profile["targets"], touch=touch)
    try:
        with chrome.wait_for_turn():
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
