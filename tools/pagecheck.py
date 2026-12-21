"""Read one static HTML rendering. Never give Chrome a file URL or network access."""
from __future__ import annotations

from concurrent.futures import Future, TimeoutError as FutureTimeout
from http.client import HTTPException, HTTPSConnection
from importlib.metadata import PackageNotFoundError, version
from ipaddress import ip_address
import os
from pathlib import Path, PureWindowsPath
import re
import socket
import ssl
import stat
from threading import Thread
from time import monotonic
from urllib.parse import unquote, urlsplit

import measure
import policy


HTML_LIMIT = 4 * 1024 * 1024
_CSS_LIMIT = 512 * 1024
_LOCAL = "https://designverify.invalid/files/"
_READ_ERRORS = (OSError, HTTPException, ValueError, FutureTimeout)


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
                or ip.version == 6 and (ip.ipv4_mapped or ip.sixtofour or ip.teredo)):
            raise ValueError("Expected a public address")
    family, _, _, _, address = min(answers, key=lambda row: row[0] != socket.AF_INET)
    return family, address


def _remote(home):
    endpoint = None
    tls = ssl.create_default_context()
    deadline = monotonic() + 15

    def read(url, mime, limit):
        dest = _https(url)
        if dest.netloc != home.netloc:
            raise ValueError("Stylesheets must be same-origin")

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
                        if (response.status != 200 or response.headers.get_content_type() != mime
                                or response.getheader("Content-Encoding", "identity") != "identity"):
                            raise ValueError("Expected a direct, uncompressed HTML or CSS response")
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


def _local(path):
    page = local_path(path, (".htm", ".html"))

    def read(url, mime, limit):
        file = page
        if mime == "text/css":
            if not url.startswith(_LOCAL):
                raise ValueError("Stylesheet outside the HTML directory")
            relative = unquote(urlsplit(url).path[len("/files/"):], errors="strict")
            if ("\\" in relative or ":" in relative
                    or any(not part or part.endswith((".", " ")) for part in relative.split("/"))):
                raise ValueError("Expected a contained CSS file")
            file = local_path(page.parent / relative, (".css",))
        with file.open("rb") as stream:
            return stream.read(limit + 1)

    return read


def _source(target):
    try:
        if target.lower().startswith("https:"):
            home = _https(target)
            url, read = home.geturl(), _remote(home)
        else:
            url, read = _LOCAL + "index.html", _local(Path(target))
        body = read(url, "text/html", HTML_LIMIT)
        if len(body) > HTML_LIMIT:
            raise ValueError("HTML too large")
        return url, body.decode("utf-8"), read
    except _READ_ERRORS:
        raise ValueError("Use a readable local .html/.htm file or a direct public HTTPS HTML URL "
                         "(port 443, no credentials or redirects, up to 4 MiB).") from None


def _observe(browser, source, touch, decompose):
    url, body, read = source
    context = browser.new_context(offline=True, java_script_enabled=False, service_workers="block",
                                  accept_downloads=False, has_touch=touch, color_scheme="light",
                                  viewport={"width": 1280, "height": 800})
    sent, incomplete, styles = False, False, 0

    def serve(route):
        nonlocal sent, incomplete, styles
        request = route.request
        if not sent and request.resource_type == "document":
            sent = True
            csp = ("sandbox allow-same-origin; default-src 'none'; base-uri 'none'; "
                   "form-action 'none'; style-src 'self' 'unsafe-inline'")
            route.fulfill(body=body, content_type="text/html; charset=utf-8",
                          headers={"Content-Security-Policy": csp, "X-DNS-Prefetch-Control": "off"})
            return
        if request.resource_type == "stylesheet" and request.method == "GET" and styles < 8:
            styles += 1
            try:
                data = read(request.url, "text/css", _CSS_LIMIT)
                css = data.decode("utf-8") if len(data) <= _CSS_LIMIT else None
            except _READ_ERRORS:
                css = None
            if css is not None:
                route.fulfill(body=css, content_type="text/css; charset=utf-8")
                return
        incomplete = True
        route.abort()

    def failed(request):
        nonlocal incomplete
        incomplete = True

    context.route("**/*", serve)
    page = context.new_page()
    page.on("requestfailed", failed)
    page.goto(url, timeout=20000)
    send = context.new_cdp_session(page).send
    frame = send("Page.getFrameTree")["frameTree"]["frame"]["id"]
    world = send("Page.createIsolatedWorld", {"frameId": frame})["executionContextId"]

    def evaluate(expression):
        result = send("Runtime.evaluate", dict(expression=expression, contextId=world,
                                               returnByValue=True, timeout=3000))
        if "exceptionDetails" in result:
            raise ValueError("Chrome could not read this static document.")
        return result["result"]["value"]

    def sample(filename):
        function = Path(__file__).with_name(filename).read_text(encoding="utf-8")
        return evaluate(f"({function})(globalThis)")

    snapshot = sample("pagecheck.js")
    if decompose:
        snapshot["blueprint"] = sample("blueprint.js")
    page.set_viewport_size({"width": 320, "height": 800})
    snapshot["overflow"] = evaluate("document.scrollingElement.scrollWidth - document.scrollingElement.clientWidth")
    snapshot["incomplete"] = incomplete
    return snapshot


def _report(snapshot, minimum, touch):
    runs, targets = snapshot["runs"], snapshot["targets"]
    findings = []

    def add(status, rule, where, observed, expected, step):
        findings.append(dict(status=status, rule=rule, where=where, observed=observed, expected=expected, next=step))

    observations = dict(text_runs=[], targets=[])

    def text_run(index, run, floor, ratio):
        where, review = run["id"], run.get("review")
        criterion = "large_text" if floor == policy.LIMITS["ui_ratio"] else "text"
        observations["text_runs"].append(dict(
            where=where, x=run["x"], y=run["y"], w=run["w"], h=run["h"],
            foreground=run["foreground"], background=run["background"],
            text_px=run["text_px"], weight=run["weight"], ratio=ratio,
            criterion="unclassified" if review else criterion, minimum_ratio=None if review else floor))
        if review == "aria-disabled":
            add("REVIEW", "color-contrast", where, f"about {ratio:.3g}:1; aria-disabled, operability untested",
                "the inactive-component exception requires actual inactivity",
                "Test keyboard and pointer operation. If active, check its text and essential non-text cues.")
        elif review == "symbol":
            add("REVIEW", "color-contrast", where, f"about {ratio:.3g}:1; possible control symbol",
                f"at least {floor}:1 for text of this size or {policy.LIMITS['ui_ratio']}:1 for essential non-text cues",
                "Determine whether the glyph is language, an essential symbol or decoration. "
                "Check essential symbols against adjacent colours.")
        elif ratio < floor:
            shown = round(ratio, 2)
            actual = f"{shown:g}:1" if shown < floor else f"<{floor}:1"
            add("FAIL", "color-contrast", where, actual, f"at least {floor}:1",
                "Adjust the text or backing colour and remeasure this run in each state.")

    measure.validate_layout({"items": runs}, inspect_item=text_run)
    expected = f"hit area at least {minimum} × {minimum} CSS px"
    for target in targets:
        w, h = target["w"], target["h"]
        observations["targets"].append(dict(where=target["where"], x=target["x"], y=target["y"],
                                            w=w, h=h, minimum_px=minimum, hit=target["hit"]))
        if min(w, h) < minimum:
            add("REVIEW", "state-target-size", target["where"], f"box {w} × {h} CSS px", expected,
                "Check the actual hit region, neighbours and applicable exceptions; enlarge it if needed.")
        if not target["hit"]:
            add("UNKNOWN", "state-target-size", target["where"], "clipped, covered or fragmented target", expected,
                "Inspect the usable hit region on the actual device, including overlays.")
        if target.get("purposeIssue"):
            add("REVIEW", "state-forms", target["where"], target["purposeIssue"],
                "a machine-readable purpose for listed fields about the person filling in the form",
                "Check whose data the label requests and whether it has a single purpose. "
                "If applicable, expose that purpose, for example with a matching autocomplete token.")

    def unknown(where, reason):
        add("UNKNOWN", "color-contrast", where, reason, "stable visible text on a known background",
            "Inspect the live rendering with its resources loaded; verify actual ink and background samples.")

    for where, reason in snapshot["missing"]:
        unknown(where, reason)
    if snapshot["incomplete"]:
        unknown("document", "resource blocked or unavailable")
    elif not runs and not snapshot["missing"]:
        unknown("document", "no visible text samples")
    if snapshot["overflow"] > 0:
        add("REVIEW", "type-user-scaling", "320 × 800 viewport", f"{snapshot['overflow']} CSS px horizontal overflow",
            "no loss or two-axis scrolling for ordinary content",
            "Find the overflowing item; check whether two dimensions are essential and reflow surrounding content.")
    if targets:
        add("REVIEW", "state-focus-visible", "document", "keyboard interaction not exercised",
            "visible focus clear of overlays", "Tab and Shift+Tab through the live page; check each stop and its contrast.")
    counts = dict(text_runs=len(runs), targets=len(targets), FAIL=0, REVIEW=0, UNKNOWN=0)
    for finding in findings:
        counts[finding["status"]] += 1
    mode = "touch" if touch else "pointer"
    scope = (f"Static HTML + CSS, Chrome light 1280 × 800, {mode} ({minimum} CSS px minimum); "
             "first visible flat text fragments, control boxes, email/tel/password purpose hints and "
             "document overflow at 320 × 800. A hit means one fully on-screen box with a centre hit, "
             "not a verified hit region. No page scripts or interaction; not compliance or release approval.")
    return dict(scope=scope, counts=counts, observations=observations, findings=findings)


def inspect_page(target, profile, *, touch=False, decompose=False):
    if type(decompose) is not bool:
        raise ValueError("decompose must be a boolean")
    minimum = policy.target_minimum(profile["targets"], touch=touch)
    try:
        from playwright.sync_api import Error, sync_playwright
        if version("playwright") != "1.56.0":
            raise ValueError("Page checks require Playwright 1.56.0.")
    except (ImportError, PackageNotFoundError):
        raise ValueError("Page checks require Playwright 1.56.0 and Google Chrome.") from None
    source = _source(os.fspath(target))
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(channel="chrome", chromium_sandbox=True,
                                                 args=["--host-resolver-rules=MAP * ~NOTFOUND"])
            try:
                snapshot = _observe(browser, source, touch, decompose)
            finally:
                browser.close()
    except (Error, OSError):
        raise ValueError("Could not inspect the static page. Check Google Chrome and the page's availability.") from None
    report = _report(snapshot, minimum, touch)
    if decompose:
        report["blueprint"] = snapshot["blueprint"]
    return report
