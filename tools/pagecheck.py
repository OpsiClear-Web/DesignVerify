"""Read one static HTML rendering. Never give Chrome a file URL or network access."""
from __future__ import annotations

import asyncio
import base64
from collections import Counter, defaultdict
from concurrent.futures import Future, TimeoutError as FutureTimeout
from contextlib import ExitStack
from http.client import HTTPException, HTTPSConnection
from importlib.metadata import PackageNotFoundError, version
from ipaddress import ip_address
import json
from math import isclose
import os
from pathlib import Path, PureWindowsPath
import re
from shutil import rmtree
import socket
import ssl
import stat
import subprocess
import sys
from tempfile import mkdtemp
from threading import Thread, main_thread
from time import monotonic
from urllib.parse import quote, unquote, urlsplit

import axcheck
import chrome
import intent
import live_probes
import lookcheck
import measure
import pixelcheck
import policy


HTML_LIMIT = 4 * 1024 * 1024
_CSS_LIMIT = 512 * 1024
_FONT_LIMIT = 2 * 1024 * 1024
_LIMITS = {"stylesheet": (32, "text/css", _CSS_LIMIT), "font": (32, "font/", _FONT_LIMIT)}
_FONT_TYPES = ("application/octet-stream", "application/font-woff", "application/font-woff2",
               "application/x-font-ttf", "application/x-font-woff")
_SUFFIXES = {"text/css": (".css",), "font/": (".woff2", ".woff", ".ttf", ".otf")}
# Stands in for every picture. Its box keeps the size that the page gives it; for a missing one, Chrome would show the alt text instead.
_NO_PICTURE = '<svg xmlns="http://www.w3.org/2000/svg" width="0" height="0"/>'
_HOST = "https://designverify.invalid/"
_LOCAL = _HOST + "files/"
_SCREENS = 40
_SECONDS = 120
_READ_ERRORS = (OSError, HTTPException, ValueError, FutureTimeout)
# A section on its own has none of these. examples/audit-frame.js looks for the same.
_WHOLE = re.compile(r"<(?:!doctype|html|head|title|body)\b", re.I)
_DARK = re.compile(r"color-scheme|light-dark\(", re.I)
# What findings.js can report on, mapped to the coverage bucket that counts it (or None).
# Single source of truth shared by ledger.py and pagecheck.py.
RULE_SAMPLES = {
    "color-contrast": "text_runs",
    "color-polarity": "text_runs",
    "type-user-scaling": "text_runs",
    "type-spacing-override": "text_runs",
    "type-language": "text_runs",
    "state-orientation": "text_runs",
    "shape-text-alternatives": "text_runs",
    "shape-media-proportion": "text_runs",
    "shape-signifiers": "text_runs",
    "space-no-overlap": "text_runs",
    "state-semantic-structure": "text_runs",
    "state-bypass-blocks": "text_runs",
    "time-limits": "text_runs",
    "color-not-alone": "text_runs",
    "state-platform-conventions": "text_runs",
    "state-target-size": "targets",
    "state-label-in-name": "targets",
    "state-focus-order": "targets",
    "state-accessible-names": "targets",
    "state-link-purpose": "targets",
    "state-forms": "targets",
    "color-forced-colors": "targets",
    "color-value-hierarchy": "targets",
    "state-scrollable-region-keyboard": "targets",
    "state-dead-controls": "targets",
    "space-silent-truncation": "text_runs",
    "space-reading-order": "text_runs",
    "type-line-height": "text_runs",
    "type-measure": "text_runs",
    "type-box-height": "text_runs",
    "type-tabular-numerals": "text_runs",
    "state-scroll-containment": "targets",
    "space-device-orientation": "text_runs",
    "time-pause": "text_runs",
    "depth-figure-ground": "text_runs",
    "state-hover-content": "targets",
    "time-flashing": "text_runs",
    "state-clipboard": "text_runs",
    "type-error-wrap": "text_runs",
    "type-bidirectional": "text_runs",
    "type-critical-amounts": "text_runs",
    "type-grapheme-integrity": "text_runs",
    "type-optical-centre": None,
    "state-focus-visible": None,
    "color-protan-contrast": "text_runs",
    "color-pattern-glare": "text_runs",
    "color-gamut-fallback": "text_runs",
    "type-flush-left": "text_runs",
    "type-scripts": "text_runs",
    "type-line-breaks": "text_runs",
    "space-sticky-occlusion": "text_runs",
    "space-safe-area": "text_runs",
    "space-hit-box-congruence": "targets",
    "state-scroll-fidelity": "text_runs",
    "state-live-region-pacing": "text_runs",
    "type-math-notation": "text_runs",
    "state-disabled-reason": "targets",
    "space-anchored-overlay": "text_runs",
    "color-simultaneous-contrast": "text_runs",
    "state-announcements": "text_runs",
    "state-pointer-cancellation": "targets",
    "state-drag-alternative": "targets",
    "time-caption-fidelity": "text_runs",
    "state-redundant-entry": "targets",
    "state-aria-reference-integrity": "targets",
    "state-placeholder-content": "text_runs",
    "shape-false-affordance": "text_runs",
    "state-keyboard": "targets",
}
RULES = frozenset(RULE_SAMPLES)
# Each file only defines functions. blueprint.js, pagecheck.js and lookcheck.js read the page; the page can't reach them.
_SCRIPTS = ("colour.js", "pagecheck.js", "findings.js", "lookcheck.js", "blueprint.js")
# What a browser can ask a page for. Glass has to turn solid for either.
_REQUESTS = (("less transparency", "prefers-reduced-transparency", "reduce"), ("more contrast", "prefers-contrast", "more"))
_DISAGREE = ("Two calculations of this page's findings disagree, so none are reported. "
             "The fault is in DesignVerify, not in the page.")


def sampled_rules(report: dict) -> set[str]:
    """Return rules with actual samples, not every probe the runner supports."""
    counts = report.get("counts", {})
    sampled = {rule for rule, bucket in RULE_SAMPLES.items() if bucket is not None and (counts.get(bucket) or 0) > 0}
    sampled.update(report.get("live_rules", ()))
    return sampled


class Refused(ValueError):
    """Why a page can't be opened, in words for the person who named it. They never repeat the name."""


def _https(url):
    if not url.isascii() or not url.isprintable() or " " in url or "\\" in url:
        raise ValueError("Invalid HTTPS URL")
    parts = urlsplit(url)
    host = parts.hostname or ""
    authority = f"[{host}]" if ":" in host else host
    if (parts.scheme != "https" or parts.netloc.lower() not in (authority, authority + ":443")
            or not re.fullmatch(r"[a-z0-9.:-]+", host) or not ("." in host or ":" in host)
            or host.rstrip(".").endswith((".localhost", ".local", ".internal", ".onion"))):
        raise ValueError("Expected a public HTTPS URL on port 443 without credentials")
    return parts._replace(netloc=authority, path=parts.path or "/", fragment="")


def _endpoint(host):
    # Reject mixed answers too. The socket below connects to this numeric address,
    # not to a second resolution of the hostname. TLS still verifies the name.
    answers = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    for _, _, _, _, address in answers:
        ip = ip_address(address[0])
        if (not ip.is_global or ip.is_multicast or ip.is_reserved
                or ip.version == 6 and (ip.ipv4_mapped or ip.sixtofour or ip.teredo or ip.is_site_local)):
            raise Refused("That address isn't public, so this doesn't open it.")
    family, _, _, _, address = min(answers, key=lambda row: row[0] != socket.AF_INET)
    return family, address


def _remote(home):
    endpoint = None
    tls = ssl.create_default_context()
    deadline = monotonic() + 15

    def read(url, mime, limit):
        dest = _https(url)
        if dest.netloc != home.netloc:
            raise ValueError("Stylesheets and fonts must be same-origin")

        def fetch():
            nonlocal endpoint
            if endpoint is None:
                endpoint = _endpoint(home.hostname)
            family, address = endpoint
            with socket.socket(family, socket.SOCK_STREAM) as raw:
                raw.settimeout(min(5, deadline - monotonic()))
                raw.connect(address)
                with tls.wrap_socket(raw, server_hostname=home.hostname) as secure:
                    client = HTTPSConnection(home.hostname, context=tls)
                    client.sock = secure
                    path = dest.path + ("?" + dest.query if dest.query else "")
                    client.request("GET", path, headers={"Connection": "close"})
                    with client.getresponse() as response:
                        kind = response.headers.get_content_type()
                        known = kind == mime or mime == "font/" and (kind.startswith(mime) or kind in _FONT_TYPES)
                        if 300 <= response.status < 400:
                            raise Refused("That address leads on to another one. Open it in a browser and give the address that shows there.")
                        if response.status != 200:
                            raise Refused(f"The site answered with error {response.status} instead of a page.")
                        if not known:
                            raise Refused("That address gives a file of another kind, not an HTML page.")
                        if response.getheader("Content-Encoding", "identity") != "identity":
                            raise Refused("The site insists on compressing the page, which this can't read. Save the page and give its path.")
                        return response.read(limit + 1)

        # Socket timeouts alone do not bound DNS or a response trickled a byte at a time.
        result = Future()

        def run():
            try:
                result.set_result(fetch())
            except _READ_ERRORS as error:
                result.set_exception(error)

        if monotonic() >= deadline:
            raise ValueError("Resource time limit reached")
        Thread(target=run, daemon=True).start()
        return result.result(timeout=deadline - monotonic())

    return read


def local_path(path: Path, suffixes: tuple[str, ...], *, new=False) -> Path:
    """Validate a local input or unused output name. Writers must still open exclusively."""
    if (path.suffix.lower() not in suffixes or str(path).startswith(("//", "\\\\"))
            or ":" in str(path)[len(path.drive):] or path.drive.startswith("\\\\")):
        raise ValueError("Expected a local path with an allowed file extension")
    try:
        file = Path(os.path.abspath(path))
        chain = (*reversed(file.parents), file)
        if file.drive.startswith("\\\\") or os.name == "nt" and any(
                os.path.isreserved(entry) if hasattr(os.path, "isreserved") else PureWindowsPath(entry).is_reserved()
                for entry in chain):
            raise ValueError("Share or device path")
        # Walk top-down without resolving links: even a metadata lookup must
        # not follow a symlink or junction into a different directory.
        for entry in chain:
            try:
                info = entry.lstat()
            except FileNotFoundError:
                if new and entry == file:
                    return file
                raise
            if stat.S_ISLNK(info.st_mode) or (os.name == "nt" and
                                              info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT):
                raise ValueError("Linked path")
            if entry != file and not stat.S_ISDIR(info.st_mode):
                raise ValueError("Expected a directory")
    except OSError:
        raise ValueError("Expected an accessible local file or output directory") from None
    if new:
        raise ValueError("Output already exists")
    if not stat.S_ISREG(info.st_mode):
        raise ValueError("Expected a regular file")
    return file


def _local(path, root=None):
    page = local_path(path, (".htm", ".html"))
    folder, url, base = page.parent, _LOCAL + "index.html", _LOCAL
    if root is not None:
        # The page's own chain has no links, so a parent of it is a plain directory.
        folder, base = Path(os.path.abspath(root)), _HOST
        if folder not in page.parents:
            raise Refused("The page isn't in the --root folder, or in a folder below it."
                          if folder.drive.startswith("\\\\") or folder.is_dir() else
                          "There is no folder with the name that --root gives.")
        url = _HOST + quote(page.relative_to(folder).as_posix())

    def read(url, mime, limit):
        file = page
        if mime != "text/html":
            if not url.startswith(base):
                raise ValueError("Resource outside the HTML directory")
            relative = unquote(urlsplit(url).path[len(urlsplit(base).path):], errors="strict")
            if ("\\" in relative or ":" in relative
                    or any(not part or part.endswith((".", " ")) for part in relative.split("/"))):
                raise ValueError("Expected a contained file")
            file = local_path(folder / relative, _SUFFIXES[mime])
        with file.open("rb") as stream:
            return stream.read(limit + 1)

    return url, read


def too_large(size=0):
    """Say how large a page is, if that is known, and what to do about it."""
    limit, shown = HTML_LIMIT // 1024 ** 2, f"{size / 1024 ** 2:.1f}"
    size = f"{shown} MiB" if float(shown) > limit else f"over {limit} MiB"
    return ValueError(f"The page is {size}; the limit is {limit} MiB. To check one part, copy its element in the browser's inspector "
                      "(Copy > Copy element). Save it as an .html file in the page's folder, after a copy of the page's <head>.")


def _open(target, root):
    """Return the page's address and a reader for it and its files, or say the one thing that is wrong with it."""
    if target.lower().startswith("https:"):
        if root is not None:
            raise Refused("--root is for a page on this computer, not for an address.")
        try:
            home = _https(target)
        except ValueError:
            raise Refused("That address can't be opened. It has to be a public one, without a port, a user name or a password.") from None
        return home.geturl(), _remote(home)
    # A single letter before the colon is a drive.
    if re.match(r"[a-z][a-z0-9+.-]+:", target, re.I):
        raise Refused("An address has to start with https://. For a page on this computer, give the path of its file.")
    if Path(target).suffix.lower() not in (".htm", ".html"):
        raise Refused("Give the path of an .html or .htm file, or an address that starts with https://.")
    try:
        return _local(Path(target), root)
    except Refused:
        raise
    except (OSError, ValueError) as error:
        if isinstance(error.__context__, FileNotFoundError):
            raise Refused("There is no such file. Check its name and the folder you are in.") from None
        raise Refused("That path can't be opened, or it goes through a link, a share or a device. Copy the page to an ordinary "
                      "folder and give that path.") from None


def _source(target, root=None):
    url, read = _open(target, root)
    remote = url.startswith("https:") and not url.startswith(_HOST)
    try:
        body = read(url, "text/html", HTML_LIMIT)
        if len(body) <= HTML_LIMIT:
            return url, body.decode("utf-8"), read
    except Refused:
        raise
    except UnicodeDecodeError:
        raise Refused("The page isn't in UTF-8. Save it as UTF-8 and try again.") from None
    except socket.gaierror:
        raise Refused("There is no site at that address, or this computer is offline.") from None
    except ssl.SSLError:
        raise Refused("That site has no valid certificate, so this doesn't open it.") from None
    except (TimeoutError, FutureTimeout):
        raise Refused("The site didn't answer in time. Try again.") from None
    except _READ_ERRORS:
        raise Refused("The site can't be reached." if remote else "That file can't be read.") from None
    raise too_large(0 if remote else os.path.getsize(target))


def limits(targets, *, touch=False):
    """What findings.js judges against. examples/audit-frame.js repeats these values, and a test compares them."""
    shared = {key: policy.LIMITS[key] for key in ("text_ratio", "ui_ratio", "large_pt", "bold_pt", "bold_weight", "ink_max")}
    return shared | dict(target_px=policy.target_minimum(targets, touch=touch), screens=_SCREENS)


async def capture_pixel_runs(send, evaluate, screen, scheme, bounds, unstyled):
    """Sample rendered pixels behind text boxes whose backgrounds couldn't be resolved statically."""
    cands = screen.pop("pixel_candidates", None) or []
    if not cands:
        return []
    dpr = float(await evaluate("devicePixelRatio || 1"))
    need_fg = any(c.get("needs_fg_diff") for c in cands)
    fg_img = None
    if need_fg:
        shot = await send("Page.captureScreenshot", {"format": "png", "fromSurface": True})
        fg_img = pixelcheck.decode_png(base64.b64decode(shot["data"]))
    selectors = sorted({c["where"] for c in cands})
    hide_js = f"""(() => {{
        const saved = [];
        for (const sel of {json.dumps(selectors)}) {{
            const el = document.querySelector(sel);
            if (!el) continue;
            saved.push([el, el.getAttribute('style')]);
            const s = getComputedStyle(el);
            const c = s.color;
            for (const side of ['Top', 'Right', 'Bottom', 'Left']) {{
                const prop = 'border' + side + 'Color';
                if (s[prop] === c) {{
                    el.style.setProperty('border-' + side.toLowerCase() + '-color', c, 'important');
                }}
            }}
            el.style.setProperty('color', 'transparent', 'important');
            el.style.setProperty('-webkit-text-fill-color', 'transparent', 'important');
            el.style.setProperty('text-shadow', 'none', 'important');
        }}
        globalThis.__dvSavedInk = saved;
        return new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)));
    }})()"""
    restore_js = """(() => {
        for (const [el, orig] of (globalThis.__dvSavedInk || [])) {
            if (orig === null) el.removeAttribute('style');
            else el.setAttribute('style', orig);
        }
        delete globalThis.__dvSavedInk;
        return new Promise(r => requestAnimationFrame(r));
    })()"""
    await evaluate(hide_js)
    try:
        shot = await send("Page.captureScreenshot", {"format": "png", "fromSurface": True})
        bg_img = pixelcheck.decode_png(base64.b64decode(shot["data"]))
    finally:
        await evaluate(restore_js)
    resolved = []
    for cand in cands:
        res = pixelcheck.sample_box_contrast(
            bg_img,
            cand["foreground"],
            cand,
            dpr=dpr,
            fg_img=fg_img if cand.get("needs_fg_diff") else None,
        )
        if not res:
            continue
        floor = pixelcheck.contrast_floor(cand["text_px"], cand["weight"], bounds)
        resolved.append({
            "id": cand["id"],
            "where": cand["where"],
            "scheme": scheme,
            "foreground": cand["foreground"],
            "text_px": cand["text_px"],
            "weight": cand["weight"],
            "limit": floor,
            "review": cand.get("review"),
            "needs_fg_diff": cand.get("needs_fg_diff", False),
            "unstyled": unstyled,
            **res,
        })
    if resolved:
        screen["pixel_ids"] = [row["id"] for row in resolved]
    return resolved


def merge_pixel_runs(report, pixel_runs, bounds):
    """Attach resolved pixel-contrast observations and findings after _recheck() has verified flat runs."""
    if not pixel_runs:
        return
    dedup = {}
    for row in pixel_runs:
        dedup.setdefault((row["scheme"], row["id"]), row)
    report["observations"]["pixel_runs"] = list(dedup.values())
    for row in dedup.values():
        if row["min_ratio"] >= row["limit"]:
            continue
        status = "REVIEW" if (row["review"] or row["needs_fg_diff"] or row["unstyled"]) else "FAIL"
        shown = pixelcheck.shown_ratio(row["min_ratio"], bounds)
        med = pixelcheck.shown_ratio(row["median_ratio"], bounds)
        prefix = "dark scheme: " if row["scheme"] == "dark" else ""
        report["findings"].append({
            "status": status,
            "rule": "color-contrast",
            "audit": "pixel-contrast",
            "where": row["id"],
            "scheme": row["scheme"],
            "observed": f"{prefix}worst-case pixel {shown} (median {med} over {row['samples_n']} px)",
            "expected": f"at least {row['limit']:g}:1",
            "next": "Adjust the text or backing colour over the worst-case region of the gradient, image or effect.",
            "min_ratio": row["min_ratio"],
            "median_ratio": row["median_ratio"],
            "worst_bg": row["worst_bg"],
            "bg_spread": row["bg_spread"],
            "foreground": row["foreground"],
            "limit": row["limit"],
        })
        report["counts"][status] += 1


async def _observe(
    context,
    source,
    bounds,
    *,
    decompose,
    looks,
    pixels=False,
    ax=False,
    screenshot=False,
    full_page=False,
    max_shot_height=4800,
    shot_format="png",
    inject_css=None,
    inject_js_patch=None,
    inject_steps=None,
    keyboard=False,
    inject_result=None,
):
    """Return the samples from Chrome, what findings.js makes of them, any blueprint, the looks the page has and, for each
    colour scheme, the facts for lookcheck.js and what it makes of them. `looks` are the ones the design claims."""
    url, body, read = source
    steps = tuple(inject_steps) if inject_steps else ((inject_js_patch, inject_css),)
    world, sent, incomplete, unstyled, used, sources = None, False, False, False, {}, [body]

    async def serve(route):
        nonlocal sent, incomplete
        request = route.request
        if not sent and request.resource_type == "document":
            sent = True
            csp = ("sandbox allow-same-origin; default-src 'none'; base-uri 'none'; "
                   "form-action 'none'; style-src 'self' 'unsafe-inline'; font-src 'self' data:; img-src http: https:")
            await route.fulfill(body=body, content_type="text/html; charset=utf-8",
                                headers={"Content-Security-Policy": csp, "X-DNS-Prefetch-Control": "off"})
            return
        kind = request.resource_type
        if kind == "image":
            incomplete = True
            await route.fulfill(body=_NO_PICTURE, content_type="image/svg+xml", headers={"Access-Control-Allow-Origin": "*"})
            return
        count, mime, limit = _LIMITS.get(kind, (0, "", 0))
        if request.method == "GET" and used.get(kind, 0) < count:
            used[kind] = used.get(kind, 0) + 1
            try:
                data = read(request.url, mime, limit)
                if len(data) > limit:
                    data = None
                elif kind == "stylesheet":
                    data = data.decode("utf-8")
                    sources.append(data)
            except _READ_ERRORS:
                data = None
            if data is not None:
                await route.fulfill(body=data, content_type="text/css; charset=utf-8" if kind == "stylesheet" else "font/woff2")
                return
        failed(request)
        await route.abort()

    # The page's own policy also stops requests, such as those to other hosts, before `serve` sees them.
    def failed(request):
        nonlocal incomplete, unstyled
        if request.resource_type == "stylesheet":
            unstyled = True
        else:
            incomplete = True

    await context.route("**/*", serve)
    page = await context.new_page()
    page.on("requestfailed", failed)
    send = (await context.new_cdp_session(page)).send

    # No step has a time limit of its own. inspect_page stops the whole check.
    async def evaluate(expression):
        result = await send("Runtime.evaluate", dict(expression=expression, contextId=world, returnByValue=True))
        if "exceptionDetails" in result:
            raise ValueError("DesignVerify could not read this page, so nothing was measured. "
                             "The fault is in DesignVerify, not in the page.")
        return result["result"].get("value")

    async def evaluate_await(expression):
        result = await send("Runtime.evaluate", dict(expression=expression, contextId=world, returnByValue=True, awaitPromise=True))
        if "exceptionDetails" in result:
            raise ValueError("DesignVerify could not read this page, so nothing was measured. "
                             "The fault is in DesignVerify, not in the page.")
        return result["result"].get("value")

    async def sample(**options):
        return await evaluate(f"samplePage(globalThis, {json.dumps(options)})")

    # Fonts start loading only once layout needs them.
    async def settle():
        # On a busy computer a font can take a while. One that can't be had fails at once.
        deadline = monotonic() + 20
        await evaluate("scrollY")
        fonts = "Object.getOwnPropertyDescriptor(Document.prototype, 'fonts').get.call(document).status"
        while await evaluate(fonts) != "loaded" and monotonic() < deadline:
            await asyncio.sleep(0.05)

    async def look():
        """Read the whole page as it opens. Call it before anything scrolls."""
        facts = await evaluate("sampleLook(globalThis)")
        return facts | dict(unstyled=unstyled, unscripted=facts["scripts"] > 0)

    async def judge(facts, **options):
        options = json.dumps(options | dict(limits=policy.LIMITS))
        return await evaluate(f"judgeLook({json.dumps(facts)}, {options})")

    async def apply_patches():
        for index, (js_step, css_step) in enumerate(steps):
            if js_step:
                result = await evaluate(js_step)
                # The preview compares the last step to its immediately preceding DOM.
                if inject_result is not None and index == len(steps) - 1:
                    if not inject_result:
                        inject_result.update(result)
                    elif result.get("protected"):
                        # A shared edit can affect an inactive control in just one theme.
                        inject_result["protected"] = True
            if css_step:
                css_literal = json.dumps(css_step)
                await evaluate(
                    "(() => { const s = document.createElement('style');"
                    " s.setAttribute('data-dv-autofix', '1');"
                    f" s.textContent = {css_literal};"
                    " (document.head || document.documentElement).appendChild(s); })()"
                )

    async def visit():
        nonlocal sent, world
        sent = False
        used.clear()
        await page.goto(url, timeout=0)
        frame = (await send("Page.getFrameTree"))["frameTree"]["frame"]["id"]
        world = (await send("Page.createIsolatedWorld", {"frameId": frame}))["executionContextId"]
        await evaluate("\n".join(Path(__file__).with_name(name).read_text(encoding="utf-8") for name in _SCRIPTS))
        await apply_patches()
        await settle()

    async def screens(scheme="light", **options):
        found, late, pixel_runs = [], ["document", "fonts"], []
        while True:
            shot = await sample(floor=bounds["target_px"], pixels=pixels, **options)
            # Measuring can lay out more text, whose font only starts to load then. Look again, unless one can't be had at all.
            if late in shot["missing"] and not any(late in screen["missing"] for screen in found):
                await settle()
                shot = await sample(floor=bounds["target_px"], pixels=pixels, **options)
            if pixels:
                pixel_runs.extend(await capture_pixel_runs(send, evaluate, shot, scheme, bounds, unstyled))
            found.append(shot)
            if not await sample(advance=True):
                break
            if len(found) == _SCREENS:
                found[-1]["missing"].append(["document", "length"])
                break
            await settle()
        return found, pixel_runs

    await visit()
    day, night, asked = await look(), None, {}
    screenshot_b64 = None
    screenshot_size = None
    screenshot_mime = "image/webp" if shot_format == "webp" else "image/png"
    if screenshot:
        fmt = "webp" if shot_format == "webp" else "png"
        params = {"format": fmt, "fromSurface": True}
        if fmt == "webp":
            params["quality"] = 82
        if full_page:
            await evaluate("scrollTo({top: 0, behavior: 'instant'})")
            doc_h = await evaluate(
                "Math.max(document.documentElement ? document.documentElement.scrollHeight : 0, "
                "document.body ? document.body.scrollHeight : 0, 800)"
            )
            cap_h = max(800, min(int(doc_h + 0.9999), int(max_shot_height)))
            params["captureBeyondViewport"] = True
            params["clip"] = {"x": 0, "y": 0, "width": 1280, "height": cap_h, "scale": 1}
            screenshot_size = [1280, cap_h]
        else:
            screenshot_size = [1280, 800]
        shot = await send("Page.captureScreenshot", params)
        screenshot_b64 = shot.get("data")
    ax_data = await axcheck.inspect_ax_tree(send) if ax else None
    blueprint = await evaluate("extractBlueprint(globalThis)") if decompose else None
    light, pixel_runs = await screens("light")
    dark = None
    await evaluate("scrollTo({top: 0, behavior: 'instant'})")
    spacing = await sample(spacing=True)
    zoom = await sample(zoom=True)
    await page.set_viewport_size({"width": 320, "height": 800})
    await settle()
    reflow = await sample(reflow=True)
    await page.set_viewport_size({"width": 568, "height": 320})
    await settle()
    orientation = await sample(reflow=True)
    # The sampler can't see into a closed shadow root, or even tell that there is one.
    shadow = re.search(r"\bshadowrootmode\b", body, re.I)
    light[0]["missing"] += [["document", code] for code, lost in (
        ("styles", unstyled), ("resources", incomplete), ("shadow", shadow)) if lost]
    # Reload rather than switch in place: a colour transition would be sampled midway.
    await page.set_viewport_size({"width": 1280, "height": 800})
    keyboard_findings = []
    if keyboard:
        await evaluate("scrollTo({top: 0, behavior: 'instant'})")
        await settle()
        keyboard_findings = await live_probes._probe_keyboard(page, send, evaluate_await)
        await evaluate("document.activeElement && document.activeElement !== document.body && document.activeElement.blur()")
    for name, feature, value in _REQUESTS if "glass" in looks and day["layers"] else ():
        solid = day
        if any(feature in text for text in sources):
            await send("Emulation.setEmulatedMedia", dict(features=[dict(name=feature, value=value)]))
            await visit()
            solid = await look()
            await send("Emulation.setEmulatedMedia", dict(features=[]))
        asked[name] = dict(layers=solid["layers"])
    has_dark = any(_DARK.search(text) for text in sources)
    if not has_dark and (inject_steps or inject_js_patch or inject_css):
        # Guarded proposals install CSS inside a script. Check the parsed styles,
        # not the script's other data, on both the first attempt and replay.
        has_dark = await evaluate(f"""(() => {{
            for (const style of document.querySelectorAll('style[data-dv-autofix]'))
                for (const rule of style.sheet?.cssRules || [])
                    if (/{_DARK.pattern}/i.test(rule.cssText)) return true;
            return false;
        }})()""")
    if has_dark:
        await page.emulate_media(color_scheme="dark")
        await visit()
        night = await look()
        dark, dark_pixels = await screens("dark", captions=False)
        pixel_runs.extend(dark_pixels)
    # A page that can turn dark is judged as dark only then.
    faces = [(day, await judge(day, claims=[name for name in looks if name != "dark" or not night], asked=asked))]
    if night:
        faces.append((night, await judge(night, claims=looks)))
    has = await evaluate(f"pageLooks({', '.join(json.dumps(judged) for _, judged in faces)})")
    samples = dict(light=light, dark=dark, reflow=reflow, orientation=orientation, spacing=spacing, zoom=zoom, whole=bool(_WHOLE.search(body)))
    report = await evaluate(f"judgePage({json.dumps(samples)}, {json.dumps(bounds)})")
    places = sorted({place for found in (report, *(judged for _, judged in faces)) for row in found["findings"]
                     for place in row.get("places") or [row["where"]]}
                    | {place for row in keyboard_findings for place in row.get("places") or [row["where"]]}
                    | {row["id"] for row in pixel_runs})
    report["names"] = dict(zip(places, await sample(names=places)))
    return samples, report, blueprint, has, faces, pixel_runs, ax_data, screenshot_b64, screenshot_size, screenshot_mime, keyboard_findings


def _recheck(samples, report, bounds):
    """Judge the recorded samples again with exact arithmetic. Stop if findings.js gave any other answer."""
    ratios, expected, measured = {}, set(), {}
    gaps = {code for screen in samples["light"] for _, code in screen["missing"]}

    def text(_, run, floor, ratio):
        ratios[scheme, run["id"]] = ratio
        if ratio < floor:
            expected.add(("color-contrast", run["id"], scheme, "REVIEW" if run.get("review") or "styles" in gaps else "FAIL"))

    def criteria(run):
        floor = pixelcheck.contrast_floor(run["text_px"], run["weight"], bounds)
        return run["foreground"], run["background"], floor, None if "styles" in gaps else run.get("review")

    for scheme in ("light", "dark"):
        runs = {}
        for screen in samples[scheme] or ():
            for run in screen["runs"]:
                runs.setdefault(run["id"], run)
        measure.validate_layout({"items": [run for where, run in runs.items()
                                           if where not in measured or criteria(run) != criteria(measured[where])]},
                                inspect_item=text)
        measured = runs
    targets = {}
    for screen in samples["light"]:
        for target in screen["targets"]:
            if not targets.get(target["where"], {}).get("hit"):
                targets[target["where"]] = target
    for where, target in targets.items():
        if target.get("picture") or "w" not in target:
            continue
        excused = target.get("sentence") or target.get("square") or "styles" in gaps
        if min(target["w"], target["h"]) < bounds["target_px"] and not excused:
            expected.add(("state-target-size", where, None, "REVIEW"))
        if "label_bounds" in target and not gaps & {"styles", "fonts"} and measure.label_alignment(target)["status"] == "review":
            expected.add(("type-optical-centre", where, None, "REVIEW"))
    page, status, whole = samples["light"][0]["page"], "REVIEW" if "scripts" in gaps else "FAIL", samples.get("whole", True)
    if whole and not page["language"]:
        # A script could add a language, but one that is there and names none is wrong already.
        expected.add(("type-language", "html", None, "FAIL" if page["lang_given"] else status))
    if whole and not page["title"]:
        expected.add(("state-orientation", "document", None, status))
    # Of what the markup shows, only this is a sum.
    links = defaultdict(list)
    for fault in samples["light"][0].get("markup", ()):
        if fault["code"] == "link-in-text-block" and policy.contrast(fault["foreground"], *fault["background"]) < bounds["ui_ratio"]:
            links[(fault["foreground"], *fault["background"])].append(fault["where"])
    expected.update(("color-not-alone", places[0], None, "REVIEW" if "styles" in gaps else "FAIL") for places in links.values())

    given = {(row["rule"], row["where"], row.get("scheme"), row["status"]) for row in report["findings"]
             if row["status"] == "FAIL" and "audit" not in row or row.get("audit") in ("html-has-lang", "html-lang-valid", "document-title")
             or "ratio" in row or "offset_px" in row or "w" in row and "count" not in row}
    shown = {(row["scheme"], row["where"]): row["ratio"] for row in report["observations"]["text_runs"]}
    named = {row["rule"] for row in report["findings"]}
    if given != expected or not named <= RULES or shown.keys() != ratios.keys() or not all(
            isclose(ratio, ratios[key], rel_tol=1e-9) for key, ratio in shown.items()):
        raise ValueError(_DISAGREE)


def _hold_to_claims(report, faces, claimed):
    """Add what breaks the rules of the looks that the design claims. In a dark scheme, add only what is new."""
    def key(row):
        return row["rule"], row["where"], row["status"], row.get("ratio")

    known, tried = set(), Counter()
    for scheme, (_, judged) in zip(("light", "dark"), faces):
        new = [row for row in judged["findings"] if row["look"] in claimed and key(row) not in known]
        known.update(map(key, new))
        for row in new:
            if scheme == "dark":
                row |= dict(scheme=scheme, observed=f"dark scheme: {row['observed']}")
            report["findings"].append(row)
            report["counts"][row["status"]] += 1
            if row["status"] == "UNKNOWN":
                report["counts"]["complete"] = False
        for row in judged["looks"]:
            if row["claimed"]:
                tried.update(row["tried"])
    # Silence about a rule says something only if there was anything to try it on.
    report["counts"]["looks"] = {rid: count for rid, count in tried.items() if count}


async def _inspect(
    browser,
    source,
    bounds,
    *,
    touch=False,
    decompose=False,
    looks=(),
    pixels=False,
    ax=False,
    screenshot=False,
    full_page=False,
    max_shot_height=4800,
    shot_format="png",
    inject_css=None,
    inject_js_patch=None,
    inject_steps=None,
    keyboard=False,
    inject_result=None,
):
    context = await browser.new_context(offline=True, java_script_enabled=False, service_workers="block",
                                        accept_downloads=False, has_touch=touch, color_scheme="light",
                                        viewport={"width": 1280, "height": 800})
    try:
        observed = await _observe(
            context, source, bounds, decompose=decompose, looks=looks, pixels=pixels, ax=ax, screenshot=screenshot,
            full_page=full_page, max_shot_height=max_shot_height, shot_format=shot_format,
            inject_css=inject_css, inject_js_patch=inject_js_patch,
            inject_steps=inject_steps, keyboard=keyboard, inject_result=inject_result,
        )
    finally:
        await context.close()
    samples, report, blueprint, has, faces, pixel_runs, ax_data, screenshot_b64, screenshot_size, screenshot_mime, keyboard_findings = observed
    _recheck(samples, report, bounds)
    if inject_result is not None:
        # The report groups overlaps by involved controls. Preserve the actual
        # pairs privately for preview comparisons, even if the totals tie.
        inject_result["overlap_pairs"] = {
            tuple(sorted(pair)) for shot in samples["light"] for pair in shot.get("overlaps", ())
        }
    merge_pixel_runs(report, pixel_runs, bounds)
    if keyboard:
        report["findings"] = [
            f for f in report["findings"]
            if not (f.get("rule") == "state-focus-visible" and f.get("observed") == "keyboard interaction not exercised")
        ]
        report["findings"].extend(keyboard_findings)
        tally = Counter(f.get("status") for f in report["findings"])
        report["counts"]["FAIL"] = tally["FAIL"]
        report["counts"]["REVIEW"] = tally["REVIEW"]
        report["counts"]["UNKNOWN"] = tally["UNKNOWN"]
        report["counts"]["complete"] = (
            report["counts"]["text_unmeasured"] == 0
            and report["counts"]["targets_unmeasured"] == 0
            and report["counts"]["UNKNOWN"] == 0
        )
    if ax_data is not None:
        axcheck.merge_ax_findings(report, ax_data)
    if not all(lookcheck.agrees(*face) for face in faces):
        raise ValueError(_DISAGREE)
    _hold_to_claims(report, faces, looks)
    intent.annotate(report["findings"])
    pixel_note = " Composited pixel contrast was sampled where possible over gradients and effects. Images were not loaded." if pixels else ""
    ax_note = " CDP accessibility tree was inspected." if ax else ""
    action_note = (
        "Keyboard Tab/Shift+Tab focus visibility and order were exercised."
        if keyboard
        else "Nothing was clicked or typed."
    )
    scope = (f"The page without its scripts or pictures, in Chrome at 1280 × 800 ({'light and dark' if samples['dark'] else 'light'}, up to "
             f"{_SCREENS} screens), at increased text spacing, at 200% font size and at 320 × 800. Text on flat colours, "
             f"control boxes ({'touch' if touch else 'pointer'}, {bounds['target_px']} CSS px), button captions, ARIA names, "
             "autofill hints, clickable non-controls, fixed or sticky overlay occlusion, forced-colours control boundaries, "
             "media aspect ratios, overlapping controls, greyscale value hierarchy, dark-theme halation, "
             "keyboard scrollability, dead javascript: links, silent truncation, reading order, line height, measure, "
             "numeric table alignment, modal overscroll containment, "
             f"faults in the markup, language, title, phone viewport, overflow and looks.{pixel_note}{ax_note} "
             f"{action_note} Not compliance or release approval.")
    out = dict(scope=scope, looks=has, **report) | (dict(blueprint=blueprint) if decompose else {})
    if screenshot_b64:
        out["_screenshot"] = screenshot_b64
        out["_screenshot_size"] = screenshot_size
        out["_screenshot_mime"] = screenshot_mime
    return out


async def _visit(target, root, bounds, touch, decompose, looks, pixels=False, ax=False, screenshot=False,
                 full_page=False, max_shot_height=4800, shot_format="png"):
    from playwright.async_api import Error, async_playwright

    source = _source(target, root)
    playwright = await async_playwright().start()
    try:
        try:
            browser = await chrome.launch(playwright)
        except Error:
            raise ValueError("Google Chrome didn't start, so nothing was measured. Check that it is installed and opens.") from None
        return await _inspect(browser, source, bounds, touch=touch, decompose=decompose, looks=looks,
                              pixels=pixels, ax=ax, screenshot=screenshot,
                              full_page=full_page, max_shot_height=max_shot_height, shot_format=shot_format)
    finally:
        # This closes Chrome and waits until it has ended. On Windows that can take minutes, and `end` is quicker.
        if os.name != "nt":
            await playwright.stop()


def _answer(run, stack):
    from playwright.async_api import Error

    try:
        stack.enter_context(chrome.wait_for_turn())
        return dict(report=run())
    except ValueError as error:
        return dict(error=str(error))
    except (Error, OSError):
        return dict(error="Chrome stopped before it had finished, so nothing was measured. Try again. If it stops every time, "
                          "update Chrome or check a smaller part of the page.")


def _work():
    """Check one page for inspect_page, in a process that takes Chrome with it when it ends."""
    end = chrome.tie_children()
    # Chrome keeps its throwaway profile here.
    folder = mkdtemp(prefix="designverify-")
    os.environ.update(TEMP=folder, TMP=folder, TMPDIR=folder)
    loop = asyncio.new_event_loop()
    visit = loop.create_task(_visit(**json.loads(sys.stdin.readline())))

    def leave():
        # The caller closes this once it has its answer or has waited long enough. If it is killed, the system does.
        sys.stdin.read()
        if os.name == "nt":
            end()
        else:
            # Stopped early, the visit still closes Chrome, which would otherwise go on writing to its profile.
            # Playwright kills a Chrome that hasn't closed after 30 seconds.
            loop.call_soon_threadsafe(visit.cancel)
            main_thread().join(40)
        rmtree(folder, ignore_errors=True)
        os._exit(0)

    cleanup = Thread(target=leave)
    cleanup.start()
    with ExitStack() as stack:
        try:
            print(json.dumps(_answer(lambda: loop.run_until_complete(visit), stack)), flush=True)
        finally:
            # Something unexpected leaves no answer. Don't let the caller wait for one.
            os.close(1)
            if os.name == "nt":
                # Keep the owning thread and its place until leave() has ended Chrome.
                cleanup.join()


def inspect_page(target, profile, *, touch=False, decompose=False, root=None, looks=(), pixels=False, ax=False,
                 screenshot=False, full_page=False, max_shot_height=4800, shot_format="png"):
    request = dict(target=os.fspath(target), root=root and os.fspath(root), touch=touch, decompose=decompose,
                   looks=list(looks), pixels=bool(pixels), ax=bool(ax), screenshot=bool(screenshot),
                   full_page=bool(full_page), max_shot_height=int(max_shot_height), shot_format=str(shot_format),
                   bounds=limits(profile["targets"], touch=touch))
    try:
        if version("playwright") != "1.56.0":
            raise ValueError("Page checks require Playwright 1.56.0.")
    except PackageNotFoundError:
        raise ValueError("Page checks require Playwright 1.56.0 and Google Chrome.") from None
    worker = subprocess.Popen([sys.executable, *(["-B"] if sys.dont_write_bytecode else []), __file__],
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    answer = Future()

    def listen():
        with worker.stdout as lines:
            answer.set_result(lines.readline())
        worker.wait()

    listener = Thread(target=listen, daemon=True)
    listener.start()
    try:
        worker.stdin.write(json.dumps(request).encode() + b"\n")
        worker.stdin.flush()
        reply = json.loads(answer.result(timeout=_SECONDS) or '{"error": "The page check stopped without an answer."}')
    except FutureTimeout:
        raise ValueError(f"Chrome was still working on this page after {_SECONDS} seconds, so it was stopped and nothing was "
                         "measured. If the computer is busy, close other programs and try again. If not, the page is too "
                         "heavy: check a part of it.") from None
    finally:
        # This tells the worker to end Chrome. It finishes by itself, so don't hold up the answer for long.
        worker.stdin.close()
        listener.join(10)
    if "error" in reply:
        raise ValueError(reply["error"])
    return reply["report"]


if __name__ == "__main__":
    _work()
