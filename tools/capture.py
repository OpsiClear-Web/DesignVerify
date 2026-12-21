# /// script
# requires-python = ">=3.10"
# dependencies = ["pyyaml>=6", "playwright==1.56.0"]
# ///
"""Capture one approved browser case in a new Chromium session, without editing the page."""
import argparse
import base64
import json
import re
import sys
from collections import Counter
from datetime import datetime, timezone
from hashlib import sha256
from importlib.metadata import version
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

from playwright.sync_api import Error, sync_playwright

sys.dont_write_bytecode = True
from measure import nonblank, parse_json
from verification import runtime
from verification.scopecheck import inventory_cases, require, utc_time


def probe(send, targets, url, modal):
    # Keep the observer in an isolated world, not on the page's window.
    frame = send("Page.getFrameTree")["frameTree"]["frame"]["id"]
    world = send("Page.createIsolatedWorld", {"frameId": frame})["executionContextId"]

    def call(source, *args, **target):
        reply = send("Runtime.callFunctionOn", dict(functionDeclaration=source, awaitPromise=True,
                     arguments=[{"value": arg} for arg in args], **target))
        if "exceptionDetails" in reply:
            error = reply["exceptionDetails"]
            raise ValueError(error.get("exception", {}).get("description", error["text"]))
        return reply["result"]

    source = (Path(__file__).resolve().parent / "verification/surface.js").read_text(encoding="utf-8")
    handle = call(source, targets, url, list(runtime.CONTROLS), modal, executionContextId=world)["objectId"]

    def read(method, *args):
        return call("function (key, ...args) { return this[key](...args); }", method, *args,
                    objectId=handle, returnByValue=True)["value"]

    # Bind AX and fonts to the exact elements resolved by the probe, including
    # those in other documents and shadow trees. Never repeat a global query.
    def identity(index):
        node = call("function (i) { return this.node(i); }", index, objectId=handle)
        return send("DOM.describeNode", {"objectId": node["objectId"]})["node"]["backendNodeId"]

    identities = {target["id"]: identity(index) for index, target in enumerate(targets)}
    return read, identities, identity(None) if modal else None


def platform_fonts(send, root):
    # Chromium inspects only two layout levels. Include deeper rendered text
    # explicitly, including the browser's own editor inside native controls.
    families = {}
    stack = [(root, 0)]
    while stack:
        node, depth = stack.pop()
        if not depth or (depth > 2 and node["nodeType"] == 3):
            for font in send("CSS.getPlatformFontsForNode", {"nodeId": node["nodeId"]})["fonts"]:
                if font["glyphCount"]:
                    families[font["familyName"]] = None
        for field in ("children", "shadowRoots"):
            stack.extend((child, depth + 1) for child in node.get(field, ()))
    return list(families)


def inspect_nodes(send, identities, controls, rows=None, dialog=None):
    # DOM IDs are local to the document or author shadow root, not the page.
    root = send("DOM.getDocument", {"depth": -1, "pierce": True})["root"]
    targets, controlled = set(identities.values()), {identities[key] for key in controls}
    stack, nodes, options, frames = [(root, {}, False)], {}, set(), [{}]
    while stack:
        node, ids, in_select = stack.pop()
        identity, tag = node["backendNodeId"], node["localName"]
        if identity in targets:
            nodes[identity] = node, ids
        if rows is not None:
            attrs = node.get("attributes", ())
            for i in range(0, len(attrs), 2):
                if attrs[i] == "id":
                    name = attrs[i + 1]
                    ids[name] = None if name in ids else identity
        if tag == "iframe":
            require("contentDocument" in node and "frameId" in node, "inaccessible iframe")
            frames.append({"frameId": node["frameId"]})
            stack.append((node["contentDocument"], {}, False))
        for shadow in node.get("shadowRoots", ()):
            require(shadow["shadowRootType"] in ("user-agent", "open"), "closed shadow root")
            if shadow["shadowRootType"] == "open":
                stack.append((shadow, {}, False))
        # Options belong to the declared native select, not to arbitrary ARIA lists.
        if in_select and tag == "option":
            options.add(identity)
        in_select = (tag == "select" and identity in controlled) or (tag == "optgroup" and in_select)
        stack.extend((child, ids, in_select) for child in node.get("children", ()))
    require(nodes.keys() == targets, "target disappeared during capture")

    tree, semantics = {}, None
    for frame in frames:
        for ax in send("Accessibility.getFullAXTree", frame)["nodes"]:
            if ax["ignored"]:
                continue
            identity = ax.get("backendDOMNodeId")
            role = ax["role"]["value"].casefold()
            if dialog is not None and identity == dialog:
                name = ax.get("name", {}).get("value")
                require(role in ("dialog", "alertdialog") and nonblank(name), "expected a named accessible modal")
                semantics = dict(role=role, name=name)
            if role in runtime.CONTROLS and identity not in controlled:
                require(role == "option" and identity in options, f"undeclared accessibility control: {role}")
            if identity in targets:
                tree[identity] = ax
    require(controlled <= tree.keys(), "control missing from accessibility tree")
    require(dialog is None or semantics, "modal missing from accessibility tree")
    if rows is None:
        return None, semantics

    observed = {}
    for row in rows:
        key, state = row["item"]["id"], row["state"]
        identity = identities[key]
        node, ids = nodes[identity]
        ax = tree.get(identity, {})
        for relation in ("labelledby", "describedby", "controls"):
            refs = state[relation]
            if relation == "labelledby":
                refs = state["labels"] + refs
            resolved = [ids.get(ref) for ref in refs]
            related = [ref["backendDOMNodeId"] for prop in ax.get("properties", ()) if prop["name"] == relation
                       for ref in prop["value"].get("relatedNodes", ())]
            require(None not in resolved and resolved == related, f"{key}: unresolved or mismatched {relation}")
        observed[key] = dict(**state, role=ax.get("role", {}).get("value") or None,
                             name=ax.get("name", {}).get("value") or None,
                             description=ax.get("description", {}).get("value") or None,
                             fonts=platform_fonts(send, node))
    return observed, semantics


def screenshot(send):
    image = send("Page.captureScreenshot", {"format": "png", "optimizeForSpeed": True})
    return base64.b64decode(image["data"], validate=True)


def traverse(page, send, read, expected, root, audit, modal):
    def press(key, chord="Tab"):
        page.keyboard.press(chord)
        row = read("tab", chord)
        require(row["id"] == key, f"{chord} expected {key}, reached {row['id']}")
        require(row["visible"] and not row["occluded"], f"{key}: need a clear, opaque solid focus outline")
        return row

    focus = []
    for index, key in enumerate(expected, 1):
        row = press(key)
        row["screenshot"] = store(root, f"focus-{index}.png", screenshot(send))
        audit()
        focus.append(row)
    # Do not accept a matching prefix. Only an approved open modal may wrap.
    if modal is not None:
        modal["wrap"] = press(expected[0])["id"]
        audit()
        modal["backward"] = []
        for key in reversed(expected):
            modal["backward"].append(press(key, "Shift+Tab")["id"])
            audit()
        page.keyboard.press("Escape")
        result = read("finish")
        modal["escape"] = result.pop("escape")
    else:
        page.keyboard.press("Tab")
        result = read("finish")
        audit()
    return dict(focus=focus, **result)


def monitor(context, page, delivery):
    approved, origin = delivery["resources"], urlsplit(delivery["url"])[:2]
    requests, finished, navigations, unsupported = [], [], [], []
    # Playwright stores wrapper metadata on callbacks; built-in list methods can't hold it.
    context.on("request", lambda request: requests.append(request))
    context.on("requestfinished", lambda request: finished.append(request))
    context.on("page", lambda tab: unsupported.append(tab))
    page.on("framenavigated", lambda frame: navigations.append(frame))
    for event in ("framedetached", "websocket", "worker"):
        page.on(event, lambda item: unsupported.append(item))

    def route_request(route):
        request = route.request
        if request.url in approved and (not request.is_navigation_request() or urlsplit(request.url)[:2] == origin):
            route.continue_()
        else:
            route.abort()

    context.route("**/*", route_request)

    def resources():
        # Hash each completed response, including repeated loads of the same URL.
        count = len(requests)
        require(len(finished) == count, "failed or unfinished request")
        observed, documents = {}, Counter()
        for i in range(count):
            request = finished[i]
            response = request.response()
            require(request.url in approved and not request.redirected_from and response and response.ok
                    and response.url == request.url, "unexpected, redirected or unsuccessful response")
            value = sha256(response.body()).hexdigest()
            require(value == approved[request.url], f"delivered bytes differ for {request.url}")
            observed[request.url] = value
            if request.is_navigation_request():
                documents[request.url] += 1
        require(len(requests) == count and observed.keys() == approved.keys(), "delivery resource set mismatch")
        frames = page.frames
        require(not unsupported and Counter(navigations) == Counter(frames)
                and documents == Counter(frame.url for frame in frames)
                and (len(frames) == 1 or origin[0] in ("http", "https")),
                "expected one pinned navigation per same-origin frame and no other contexts")
        return observed

    return resources


def observe(browser, case, delivery, root):
    url = delivery["url"]
    installed = version("playwright")
    require(installed == runtime.PLAYWRIGHT_VERSION, "Playwright version mismatch")
    require(browser.version == delivery["browser_version"], "browser version mismatch")
    recipe, device = case["browser"], case["device"]
    targets = []
    for key, spec in recipe["elements"].items():
        target = dict(id=key, selector=spec["selector"], kind=case["expected"]["items"][key])
        if "samples" in spec:
            target["samples"] = runtime.sample_centres(spec["samples"], device)
        targets.append(target)
    view, touch = device["viewport"], runtime.touch_input(case)
    context = browser.new_context(service_workers="block", has_touch=touch,
                                  viewport={"width": view["w"], "height": view["h"]},
                                  device_scale_factor=device["dpr"], locale=case["conditions"]["language"],
                                  forced_colors="active" if device["forced_colors"] else "none",
                                  reduced_motion="reduce" if device["reduced_motion"] else "no-preference")
    page = context.new_page()
    resources = monitor(context, page, delivery)
    response = page.goto(url)
    require(response and response.ok and response.url == url and not response.request.redirected_from,
            "unexpected navigation or redirect")
    send = context.new_cdp_session(page).send
    send("Emulation.setPageScaleFactor", {"pageScaleFactor": device["scale"]})
    for domain in ("Runtime", "DOM", "CSS", "Accessibility"):
        send(f"{domain}.enable")
    read, identities, dialog = probe(send, targets, url, recipe.get("modal"))
    report = read("snapshot")
    runtime.validate_touch(report["max_touch_points"], touch)
    data = screenshot(send)
    elements, semantics = inspect_nodes(send, identities, report["controls"], report["rows"], dialog)
    require(report == read("snapshot"), "page changed during screenshot")
    modal = report.get("modal")
    if dialog is not None:
        require(semantics["name"] == recipe["modal"]["name"], "modal accessible name mismatch")
        modal.update(semantics)

    def audit():
        _, current = inspect_nodes(send, identities, report["controls"], dialog=dialog)
        require(current == semantics, "modal semantics changed during traversal")
    rows = report.pop("rows")
    actual = report["device"]
    actual["refresh_hz"] = device["refresh_hz"]  # External setup, NOT observed by JavaScript.
    report.update(elements=elements, contrast=dict(viewport=actual["viewport"], items=[r["item"] for r in rows]))
    report.update(traverse(page, send, read, recipe["focus"], root, audit, modal))
    report["delivery"] = dict(url=report["url"], resources=resources(), browser_version=browser.version,
                              playwright_version=installed)
    return report, data


def store(root, name, value):
    if not isinstance(value, bytes):
        value = (json.dumps(value, ensure_ascii=False, allow_nan=False, indent=2) + "\n").encode()
    (root / name).write_bytes(value)
    return dict(artifact=name, sha256=sha256(value).hexdigest())


def capture(args):
    inventory = parse_json(args.inventory.read_bytes())
    hashes = inventory_cases(inventory)
    require(utc_time(inventory["built_at"]) <= datetime.now(timezone.utc), "inventory build is in the future")
    require(nonblank(args.capture_id), "need a nonblank --capture-id")
    require(re.fullmatch("[0-9a-f]{64}", args.plan_sha256), "need a lowercase SHA-256 for --plan-sha256")
    require(args.scope in hashes, f"unknown scope {args.scope}")
    case = inventory["cases"][args.scope]
    require(case["browser"] is not None, "scope has no browser recipe")
    delivery = inventory["delivery"][args.scope]
    require(args.url == delivery["url"], "entry URL differs from approved delivery")
    args.out.mkdir(parents=True, exist_ok=True)
    require(not any(args.out.iterdir()), "use a fresh output directory")
    binding = dict(build=inventory["build"], scope=args.scope, case_sha256=hashes[args.scope],
                   capture_id=args.capture_id, plan_sha256=args.plan_sha256)
    with TemporaryDirectory(dir=args.out) as folder:
        root = Path(folder).resolve()
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(channel=args.channel)
            try:
                report, data = observe(browser, case, delivery, root)
            finally:
                browser.close()
        runtime.sample_pixels(data, report, case)
        report.update(binding, screenshot=store(root, "screenshot.png", data))
        pin = store(root, "capture.json", report)
        observed = {args.scope: dict(device=report["device"], **pin)}
        run = dict(build=binding["build"], capture_id=args.capture_id, plan_sha256=args.plan_sha256, runtime=observed)
        runtime.verify_runtime(case, args.scope, run, root, delivery=delivery)
        for row in report["focus"]:
            name = row["screenshot"]["artifact"]
            (root / name).replace(args.out / name)
        for name in ("screenshot.png", "capture.json"):
            (root / name).replace(args.out / name)
    return dict(runtime=observed)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inventory", type=Path)
    parser.add_argument("scope")
    parser.add_argument("url")
    parser.add_argument("out", type=Path)
    parser.add_argument("--capture-id", required=True)
    parser.add_argument("--plan-sha256", required=True)
    parser.add_argument("--channel", default="chrome")
    args = parser.parse_args()
    try:
        print(json.dumps(capture(args), sort_keys=True))
    except (Error, OSError, ValueError, OverflowError, RecursionError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
