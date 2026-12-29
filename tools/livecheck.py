"""Opt-in live interactive / SPA, real-media, forced-colors, and keyboard-focus runner."""
from __future__ import annotations

import asyncio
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
            await live_probes._settle(page, evaluate, wait_ms=50)
        all_pixel_ids = {row["id"] for row in px_out}
        if all_pixel_ids:
            for scr in screens_out:
                scr["unread"] = [row for row in scr["unread"] if row[0] not in all_pixel_ids]
        return screens_out, px_out

    async def sample_look(unstyled):
        facts = await evaluate("sampleLook(globalThis)")
        return facts | dict(unstyled=unstyled, unscripted=False)

    async def judge_look(facts, **options):
        options = json.dumps(options | dict(limits=policy.LIMITS))
        return await evaluate(f"judgeLook({json.dumps(facts)}, {options})")

    await evaluate("window.scrollTo({top: 0, behavior: 'instant'})")
    await live_probes._settle(page, evaluate, wait_ms=50)
    day = await sample_look(False) if run_looks else None
    light, pixel_runs = await capture_screens("light")
    unstyled = any(code == "styles" for screen in light for _, code in screen["missing"])
    if day is not None and unstyled:
        day["unstyled"] = True

    await evaluate("window.scrollTo({top: 0, behavior: 'instant'})")
    spacing = await sample(spacing=True)
    zoom = await sample(zoom=True)
    await page.set_viewport_size({"width": 320, "height": 800})
    await live_probes._settle(page, evaluate, wait_ms=80)
    reflow = await sample(reflow=True)
    await page.set_viewport_size({"width": 568, "height": 320})
    await live_probes._settle(page, evaluate, wait_ms=80)
    orientation = await sample(reflow=True)
    await page.set_viewport_size({"width": 1280, "height": 800})
    await live_probes._settle(page, evaluate, wait_ms=80)

    asked = {}
    if run_looks and day is not None and "glass" in looks and day["layers"]:
        for name, feature, value in pagecheck._REQUESTS:
            solid = day
            if await evaluate(f"({_HAS_FEATURE_JS})({json.dumps(feature)})"):
                await send("Emulation.setEmulatedMedia", {"features": [{"name": feature, "value": value}]})
                try:
                    await evaluate("window.scrollTo({top: 0, behavior: 'instant'})")
                    await live_probes._settle(page, evaluate, wait_ms=50)
                    solid = await sample_look(unstyled)
                finally:
                    await send("Emulation.setEmulatedMedia", {"features": []})
                    await live_probes._settle(page, evaluate, wait_ms=50)
            asked[name] = dict(layers=solid["layers"])

    dark, night = None, None
    if run_dark and await evaluate(_HAS_DARK_SCHEME_JS):
        await page.emulate_media(color_scheme="dark")
        try:
            await evaluate("window.scrollTo({top: 0, behavior: 'instant'})")
            await live_probes._settle(page, evaluate, wait_ms=80)
            if run_looks:
                night = await sample_look(unstyled)
            dark, dark_pixels = await capture_screens("dark", captions=False)
            pixel_runs.extend(dark_pixels)
        finally:
            await page.emulate_media(color_scheme="light")
            await evaluate("window.scrollTo({top: 0, behavior: 'instant'})")
            await live_probes._settle(page, evaluate, wait_ms=50)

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
        context = await browser.new_context(
            offline=sandboxed,
            service_workers="block",
            java_script_enabled=True,
            accept_downloads=False,
            has_touch=touch,
            color_scheme="light",
            viewport={"width": 1280, "height": 800},
        )
        state_names = ["initial"]
        page_errors: dict[str, list[str]] = {}
        broken_resources: dict[str, dict[str, str]] = {}
        page_origin = f"{urlsplit(url).scheme}://{urlsplit(url).netloc}"
        if sandboxed:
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
            origin = page_origin
            async def serve_remote(route):
                if _same_origin(route.request.url, origin):
                    await route.continue_()
                else:
                    await route.abort()
            await context.route("**/*", serve_remote)

        page = await context.new_page()

        def on_error(err):
            errors = page_errors.setdefault(state_names[-1], [])
            if len(errors) < 10:
                errors.append(str(err)[:200])

        # A response can arrive in a later state. Attribute it to the action
        # that initiated the load, not whichever step happens to be running.
        pending = {}

        def on_request(request):
            if not _same_origin(request.url, page_origin):
                return
            path = urlsplit(request.url).path
            if request.resource_type in ("script", "stylesheet") or path.lower().endswith((".js", ".mjs", ".css")):
                pending[request] = (state_names[-1], path)

        def on_failure(request, status=None):
            source = pending.pop(request, None)
            if source is None or (status is None and request.failure == "net::ERR_ABORTED"):
                return
            state, path = source
            resources = broken_resources.setdefault(state, {})
            if len(resources) < 10:
                resources.setdefault(path, f"{status} {path}" if status else path)

        def on_response(response):
            if response.status >= 400:
                on_failure(response.request, response.status)

        page.on("pageerror", on_error)
        page.on("request", on_request)
        page.on("requestfailed", on_failure)
        page.on("response", on_response)
        page.on("requestfinished", lambda request: pending.pop(request, None))
        # Auto-close unexpected popups spawned after the main page exists.
        context.on("page", lambda popup: asyncio.create_task(popup.close()) if popup is not page else None)
        await page.add_init_script(live_probes._EPHEMERAL_OBSERVER_JS)
        send = (await context.new_cdp_session(page)).send
        await page.goto(url, wait_until="domcontentloaded", timeout=30_000)
        frame = (await send("Page.getFrameTree"))["frameTree"]["frame"]
        world = (await send("Page.createIsolatedWorld", {"frameId": frame["id"]}))["executionContextId"]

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

        await live_probes._settle(page, evaluate, wait_ms=200)
        await inject()
        report, pixel_runs, has_looks, faces, had_dark = await _observe_state(
            page, send, evaluate, bounds, touch=touch, pixels=True,
            run_dark=True, run_looks=True, looks=looks,
        )
        for probe in (
            lambda: live_probes._probe_ephemeral_dwell(page),
            lambda: live_probes._probe_forced_colors(send, evaluate),
            lambda: live_probes._probe_layout_shift(evaluate),
            lambda: live_probes._probe_reduced_motion(send, evaluate),
            lambda: live_probes._probe_reduced_transparency(send, evaluate),
            lambda: live_probes._probe_dead_controls(evaluate),
            lambda: live_probes._probe_print_pagination(page, evaluate),
            lambda: live_probes._probe_audio_exclusivity(evaluate),
            lambda: live_probes._probe_font_loading_and_synthesis(evaluate),
            lambda: live_probes._probe_svg_interpolation(evaluate),
            lambda: live_probes._probe_broken_images(evaluate, page_origin=page_origin),
        ):
            report["findings"].extend(await probe())
        axcheck.merge_ax_findings(report, await axcheck.inspect_ax_tree(send))

        # Even a focus, hover, key or input event can commit a server action.
        # Only a file served from the offline sandbox permits unsolicited input.
        if sandboxed:
            await evaluate(live_probes._GUARD_NAVIGATION_JS)
            report["findings"] = [
                f for f in report["findings"]
                if not (f["rule"] == "state-focus-visible" and f["observed"] == "keyboard interaction not exercised")
            ]
            report["findings"].extend(await live_probes._probe_keyboard(page, send, evaluate))
            if not steps:
                for probe in (
                    lambda: live_probes._probe_character_shortcuts(page, evaluate),
                    lambda: live_probes._probe_input_preservation(page, evaluate),
                    lambda: live_probes._probe_click_not_hover(page, evaluate),
                    lambda: live_probes._probe_ime_composition(page, evaluate),
                    lambda: live_probes._probe_boundary_data(evaluate),
                    lambda: live_probes._probe_input_normalization(evaluate),
                    lambda: live_probes._probe_state_contrast(page, evaluate),
                    lambda: live_probes._probe_component_states(page, evaluate),
                    lambda: live_probes._probe_direct_links(page, evaluate),
                    lambda: live_probes._probe_aria_toggles_and_dead_buttons(page, evaluate),
                ):
                    report["findings"].extend(await probe())

        await record_names(
            places_of(report["findings"])
            | places_of(row for _, judged in faces for row in judged["findings"])
            | {row["id"] for row in pixel_runs}
        )
        # Run reload-based persistence probe after isolated-world evaluations finish.
        if sandboxed:
            if steps:
                await evaluate(live_probes._UNGUARD_NAVIGATION_JS)
            else:
                for finding in await live_probes._probe_persistence(page, evaluate):
                    report["findings"].append(finding)
                    names_map.setdefault(finding["where"], finding["where"])

        seen_keys = {(f["rule"], f.get("audit", ""), f["where"]) for f in report["findings"]}
        for step in steps:
            state_names.append(step["name"])
            target_info = await evaluate(f"({live_probes._STEP_TARGET_JS})({json.dumps(step.get('click'))})")
            prev_sel = target_info["sel"] if target_info else None
            if prev_sel:
                await record_names([prev_sel])
            tab_url_before = page.url if "click" in step and target_info and target_info["tab"] else None
            if "click" in step:
                await page.locator(step["click"]).first.click(timeout=10_000)
            if "fill" in step:
                await page.locator(step["fill"]).first.fill(step["value"], timeout=10_000)
            if "press" in step:
                await page.keyboard.press(step["press"])
            # Explicit steps may replace the document. Do not evaluate in the
            # previous isolated world until the current loader is known.
            await live_probes._settle(page, page.evaluate, wait_ms=int(step.get("wait_ms", 150)))
            current = (await send("Page.getFrameTree"))["frameTree"]["frame"]
            if current["loaderId"] != frame["loaderId"]:
                frame = current
                world = (await send("Page.createIsolatedWorld", {"frameId": frame["id"]}))["executionContextId"]
                await inject()
            step_new_findings = []
            if tab_url_before is not None and page.url == tab_url_before:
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
            for ef in await live_probes._probe_ephemeral_dwell(page, wait_budget_ms=0):
                ef["state"] = step["name"]
                ekey = (ef["rule"], ef.get("audit", ""), ef["where"])
                if ekey not in seen_keys:
                    seen_keys.add(ekey)
                    report["findings"].append(ef)
                    step_new_findings.append(ef)
            for af in await live_probes._probe_live_announcements(evaluate):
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
            step_report, step_pixels, _, _, _ = await _observe_state(page, send, evaluate, bounds, touch=touch, pixels=True)
            pixel_runs.extend(step_pixels)
            step_report["findings"].extend(await live_probes._probe_broken_images(evaluate, page_origin=page_origin))
            # Escape would close a dialog needed by subsequent steps.
            if sandboxed and len(state_names) == len(steps) + 1:
                modal_sel = await evaluate(live_probes._OPEN_MODAL_JS)
                if modal_sel:
                    await evaluate(live_probes._GUARD_NAVIGATION_JS)
                    step_report["findings"].extend(await live_probes._probe_modal_focus(page, evaluate, modal_sel))
            for sf in step_report["findings"]:
                if sandboxed and sf["rule"] == "state-focus-visible" and sf["observed"] == "keyboard interaction not exercised":
                    continue
                key = (sf["rule"], sf.get("audit", ""), sf["where"])
                if key not in seen_keys:
                    seen_keys.add(key)
                    sf["state"] = step["name"]
                    report["findings"].append(sf)
                    step_new_findings.append(sf)
            await record_names(places_of(step_new_findings) | {row["id"] for row in step_pixels})

        # Include late observations (including the persistence reload) exactly
        # once per affected state, outside the cross-state DOM deduplication.
        if page_errors or broken_resources:
            names_map.setdefault("document", "document")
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
        for state, resources in broken_resources.items():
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
        interaction_note = "keyboard-focus probing" if sandboxed else "no automatic control interactions"
        report["scope"] = (
            f"Live Chrome session with scripts and real images at 1280 × 800 ({scheme_note}), 200% font size, "
            f"increased text spacing, 320 × 800 reflow, CDP forced-colors: active, reduced-motion, "
            f"reduced-transparency, layout-shift (CLS), CDP accessibility tree, composited pixel contrast, "
            f"looks, and {interaction_note} ({len(state_names)} state{'s' if len(state_names) != 1 else ''}: "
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
