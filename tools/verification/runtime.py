"""Replay a pinned browser capture without a browser, or bind a native device observation."""
import math
from fractions import Fraction
import re
import struct
from urllib.parse import urlsplit
import zlib

import measure
from policy import LIMITS, contrast as colour_contrast, target_minimum
from .observations import artifact
from .scopecheck import digest, record, require, validate_device


PLAYWRIGHT_VERSION = "1.56.0"
CONTROLS = tuple("""button checkbox combobox disclosuretriangle grid gridcell link listbox menu menubar
                    menuitem menuitemcheckbox menuitemradio option popupbutton radio radiogroup scrollbar
                    searchbox slider spinbutton switch tab tablist textbox tree treegrid treeitem""".split())
_BOX = ("x", "y", "w", "h")
_RELATIONS = ("labels", "labelledby", "describedby", "controls")


def _control(role):
    return role is not None and role.casefold() in CONTROLS


def _pixel_scale(device):
    return measure.exact(device["dpr"]) * measure.exact(device["scale"])


def _pixel(point, scale):
    return math.floor(measure.exact(point["x"]) * scale), math.floor(measure.exact(point["y"]) * scale)


def sample_centres(samples, device):
    """Hit-test the physical pixels replay will use, even on a decimal boundary."""
    scale = _pixel_scale(device)

    def centre(point):
        x, y = _pixel(point, scale)
        return dict(x=float(Fraction(2*x + 1, 2) / scale), y=float(Fraction(2*y + 1, 2) / scale))

    return [dict(id=pair["id"], ink=centre(pair["ink"]), base=centre(pair["base"])) for pair in samples]


def _positions(pair, scale, used, label):
    ink, base = _pixel(pair["ink"], scale), _pixel(pair["base"], scale)
    pixels = frozenset((ink, base))
    require(len(pixels) == 2 and pixels not in used, f"{label}: need a distinct pair of screenshot pixels")
    used.add(pixels)
    return ink, base


def _sample_floor(pair, key, text):
    kind = pair.get("kind")
    require(kind in ("text", "ui") and (not text or kind == "text"), f"{key}: invalid sample kind")
    record(pair, f"{key} sample", "id kind", "ink base text_px weight" if kind == "text" else "ink base")
    return measure.contrast_floor(pair, pair["id"])


def _validate_samples(spec, key, device, text):
    samples = measure.records(spec, "samples")
    require(samples, f"{key}: samples must not be empty")
    scale, zoom = _pixel_scale(device), measure.exact(device["scale"])
    used = set()
    for pair in samples:
        _sample_floor(pair, key, text)
        label = f"{key} sample {pair['id']}"
        for side in ("ink", "base"):
            point = pair[side]
            record(point, f"{label} {side}", "rgb", "x y")
            require(re.fullmatch(r"#[0-9a-f]{6}", point["rgb"]), f"{label}: expected opaque #rrggbb")
            for axis, size in (("x", "w"), ("y", "h")):
                coordinate = measure.number(point[axis], f"{label} {side}.{axis}")
                require(0 <= measure.exact(coordinate) * zoom < device["viewport"][size],
                        f"{label}: {side} outside visual viewport")
        _positions(pair, scale, used, label)


def validate_recipe(case):
    recipe = case["browser"]
    if recipe is None:
        return
    modal = isinstance(recipe, dict) and "modal" in recipe
    record(recipe, "browser", "", "elements focus peers" + (" modal" if modal else ""))
    elements, focus, peers = (recipe[k] for k in ("elements", "focus", "peers"))
    items = case["expected"]["items"]
    require(isinstance(elements, dict) and elements and elements.keys() == items.keys(),
            "browser elements must cover exactly the expected contrast items")

    def ids(values):
        return (isinstance(values, list) and all(isinstance(v, str) and v in elements for v in values)
                and len(set(values)) == len(values))

    require(ids(focus), "browser focus must be an ordered list of distinct element IDs")
    if modal:
        dialog = recipe["modal"]
        record(dialog, "browser modal", "id name opener initial")
        require(dialog["id"] != dialog["opener"] and all(re.fullmatch(r"\S+", dialog[k]) for k in ("id", "opener")),
                "modal and opener need distinct HTML IDs")
        initial = dialog["initial"]
        require(focus and initial in elements and (initial not in focus or initial == focus[-1]),
                "modal needs an approved initial element and a complete Tab cycle starting after it")
    require(isinstance(peers, list) and all(ids(pair) and len(pair) == 2 for pair in peers)
            and len(set(map(frozenset, peers))) == len(peers), "browser peers need unique pairs of distinct IDs")
    selectors = set()
    for key, spec in elements.items():
        fields = "role name font description labels labelledby describedby controls"
        record(spec, key, "selector", fields + (" samples" if isinstance(spec, dict) and "samples" in spec else ""))
        selector = tuple(part.strip() for part in spec["selector"].split(">>>"))
        require(all(selector) and selector not in selectors, f"{key}: empty selector segment or duplicate selector")
        selectors.add(selector)
        if "samples" in spec:
            _validate_samples(spec, key, case["device"], items[key] == "text")
        require(all(spec[k] is None or measure.nonblank(spec[k]) for k in ("role", "name", "font", "description")),
                f"{key}: expected nonblank role, name, font and description or null where inapplicable")
        for relation in _RELATIONS:
            refs = spec[relation]
            require(isinstance(refs, list) and all(isinstance(v, str) and re.fullmatch(r"\S+", v) for v in refs)
                    and len(set(refs)) == len(refs), f"{key}: {relation} needs distinct DOM IDs")
        require(not (spec["labels"] or spec["labelledby"]) or spec["name"], f"{key}: approve the label text")
        require(not spec["describedby"] or spec["description"], f"{key}: approve the description")
        require((spec["font"] is not None) == (items[key] == "text"), f"{key}: specify a font only for text")
        if key in focus or _control(spec["role"]):
            require(spec["role"] and spec["name"], f"{key}: controls need an approved role and accessible name")


def validate_url(value):
    message = "expected an absolute HTTP(S) or local file URL without credentials, query or fragment"
    # Check the original spelling: urlsplit drops empty delimiters and some control characters.
    require(measure.nonblank(value) and not re.search(r"[\s\x00-\x1f\x7f\\?#]", value), message)
    url = urlsplit(value)
    if url.scheme == "file":
        require(url.netloc in ("", "localhost") and url.path.startswith("/") and not url.path.startswith("//"), message)
    else:
        require(url.scheme in ("http", "https") and url.hostname and url.username is None
                and "%" not in url.netloc and not url.netloc.endswith(":") and url.port != 0, message)


def validate_delivery(entry):
    record(entry, "delivery", "url browser_version playwright_version", "resources")
    require(entry["playwright_version"] == PLAYWRIGHT_VERSION, f"expected Playwright {PLAYWRIGHT_VERSION}")
    require(re.fullmatch(r"[0-9]+(?:\.[0-9]+){3}", entry["browser_version"]), "expected exact Chromium version")
    resources = entry["resources"]
    require(isinstance(resources, dict) and entry["url"] in resources, "delivery must include the document")
    for url, checksum in resources.items():
        validate_url(url)
        require(isinstance(checksum, str) and re.fullmatch(r"[0-9a-f]{64}", checksum),
                "expected lowercase SHA-256 for each resource")


def touch_input(case):
    # Keep context emulation and target sizing on the same token boundary.
    return re.search(r"(?:^|[\s,+/])touch(?=$|[\s,+/])", case["conditions"]["input"], re.I) is not None


def validate_touch(points, touch):
    require(type(points) is int and 0 <= points < 2**31 and (points > 0) == touch,
            "navigator.maxTouchPoints must be a nonnegative integer matching the approved touch capability")


def _device(observed, approved, browser):
    validate_device(observed)
    for key, expected in approved.items():
        if observed[key] != expected:
            # Chromium can expose the requested decimal at single precision.
            require(browser and key in ("dpr", "scale") and observed[key] == struct.unpack("f", struct.pack("f", expected))[0],
                    f"observed device {key} differs from inventory")


def _png_data(data, device):
    """Accept only opaque 8-bit RGB(A) Chromium screenshots, bounded by the approved viewport."""
    require(data.startswith(b"\x89PNG\r\n\x1a\n"), "expected a PNG screenshot")
    view = memoryview(data)
    pos, parts = 8, []
    while pos + 12 <= len(data):
        size, kind = struct.unpack_from(">I4s", view, pos)
        end = pos + 8 + size
        require(end + 4 <= len(data) and zlib.crc32(view[pos + 4:end]) == struct.unpack_from(">I", view, end)[0],
                "invalid screenshot chunk or CRC")
        chunk = view[pos + 8:end]
        if pos == 8:
            require(kind == b"IHDR" and size == 13, "invalid PNG header")
            w, h, depth, colour, compression, filtering, interlace = struct.unpack(">IIBBBBB", chunk)
            expected = tuple(math.floor(device["viewport"][k] * device["dpr"] + 0.5) for k in ("w", "h"))
            require((w, h) == expected and w and h, "screenshot dimensions differ from device viewport and DPR")
            require(depth == 8 and colour in (2, 6) and not (compression or filtering or interlace),
                    "expected a non-interlaced RGB or RGBA PNG")
        elif kind == b"IDAT":
            parts.append(chunk)
        elif kind == b"IEND":
            require(not size and end + 4 == len(data), "invalid PNG ending")
            break
        else:
            require(kind in (b"sRGB", b"gAMA", b"cHRM", b"pHYs", b"iCCP", b"tEXt"), "unsupported PNG chunk")
        pos = end + 4
    else:
        raise ValueError("incomplete PNG screenshot")
    channels = 3 if colour == 2 else 4
    stride = 1 + channels * w
    stream = zlib.decompressobj()
    try:
        raw = stream.decompress(parts[0] if len(parts) == 1 else b"".join(parts), stride * h + 1)
    except zlib.error as exc:
        raise ValueError("invalid compressed screenshot") from exc
    require(stream.eof and not stream.unused_data and len(raw) == stride * h, "invalid PNG raster length")
    return memoryview(raw), stride, channels


def png_rows(data, device):
    """Yield unfiltered, opaque RGB scanlines in screenshot coordinates."""
    raw, stride, channels = _png_data(data, device)
    previous = bytes(stride - 1)
    for start in range(0, len(raw), stride):
        code = raw[start]
        require(code <= 4, "invalid PNG filter")
        row = raw[start + 1:start + stride]
        if code:
            row = bytearray(row)
            for i, delta in enumerate(row):
                left = row[i - channels] if i >= channels else 0
                above = previous[i]
                if code == 4:  # Paeth: nearest of left, above and upper-left, in that order.
                    corner = previous[i - channels] if i >= channels else 0
                    a, b, c = abs(above - corner), abs(left - corner), abs(left + above - 2 * corner)
                    predictor = left if a <= b and a <= c else above if b <= c else corner
                else:
                    predictor = left if code == 1 else above if code == 2 else (left + above) // 2
                row[i] = (delta + predictor) & 255
        previous = row
        if channels == 4:
            require(all(alpha == 255 for alpha in row[3::4]), "transparent screenshot")
            row = bytearray(row)
            del row[3::4]
        yield row


def _sample(rows, regions, channels, label, *, solid=False):
    # Allow a channel rounding step for CSS alpha compositing, but never infer
    # missing ink by extrapolating from antialiased pixels.
    r, g, b = map(round, channels)
    nearest = None
    for left, top, right, bottom in regions:
        for y in range(max(0, top), min(len(rows), bottom)):
            row = rows[y]
            for i in range(3 * max(0, left), min(len(row), 3 * right), 3):
                error = max(abs(row[i] - r), abs(row[i + 1] - g), abs(row[i + 2] - b))
                if solid and error > 1:
                    raise ValueError(f"{label}: inconsistent solid UI fill")
                if (not solid and not error) or (error <= 1 and nearest is None):
                    nearest = dict(x=i // 3, y=y, rgb="#" + row[i:i + 3].hex())
                    if not solid and not error:
                        return nearest
    require(nearest, f"{label}: no matching solid screenshot pixel")
    return nearest


def _css_pair(rows, item, box, scale, key, outline):
    """Find actual text-range ink and base, or a solid UI fill and its adjacent base."""
    x, y, w, h = (measure.exact(box[k]) * scale for k in _BOX)
    x2, y2 = x + w, y + h
    l, t, r, b = math.ceil(x), math.ceil(y), math.floor(x2), math.floor(y2)
    inside = [(l, t, r, b)]
    base = inside
    if "text_px" not in item:
        # The outline can cover the entire strip immediately outside a UI fill.
        # Use the gap when a full pixel fits there, otherwise step past the outline.
        gap, extent = outline
        left, top = math.floor(x), math.floor(y)
        right, bottom = math.ceil(x2), math.ceil(y2)
        if extent:
            if left - 1 < x - gap:
                left = math.floor(x - extent)
            if top - 1 < y - gap:
                top = math.floor(y - extent)
            if right + 1 > x2 + gap:
                right = math.ceil(x2 + extent)
            if bottom + 1 > y2 + gap:
                bottom = math.ceil(y2 + extent)
        base = [(l, top - 1, r, top), (l, bottom, r, bottom + 1),
                (left - 1, t, left, b), (right, t, right + 1, b)]
    colour = None
    for layer in item["background"]:
        colour = measure.over(layer, colour)
    ink = _sample(rows, inside, measure.over(item["foreground"], colour), f"{key} ink",
                  solid="text_px" not in item)
    return ink, _sample(rows, base, colour, f"{key} base")


def _region_pixel(rows, position, expected, box, scale, label):
    # Require the whole physical pixel, not just the CSS point, inside the approved surface.
    x, y = position
    left, top, width, height = (measure.exact(box[k]) * scale for k in _BOX)
    require(0 <= y < len(rows) and 0 <= x < len(rows[y]) // 3
            and left <= x and x + 1 <= left + width and top <= y and y + 1 <= top + height,
            f"{label}: pixel outside visible region")
    rgb = "#" + rows[y][3 * x:3 * x + 3].hex()
    require(rgb == expected, f"{label}: screenshot colour differs from approved {expected}")
    return dict(x=x, y=y, rgb=rgb)


def _region_pair(rows, samples, element, scale, key, item):
    """An approved pair is not a search window. Check every named point at its exact position."""
    used = set()
    weakest = None
    text = "text_px" in item
    for pair in samples:
        floor = _sample_floor(pair, key, text)
        label = f"{key} sample {pair['id']}"
        if text:
            require(pair["text_px"] == item["text_px"] and pair["weight"] == item["weight"],
                    f"{label}: rendered text size or weight differs from approval")
        a, b = _positions(pair, scale, used, label)
        ink = _region_pixel(rows, a, pair["ink"]["rgb"], element["paint"], scale, f"{label} ink")
        base = _region_pixel(rows, b, pair["base"]["rgb"], element["box"], scale, f"{label} base")
        ratio = colour_contrast(ink["rgb"], base["rgb"])
        require(ratio >= floor, f"{label}: insufficient screenshot contrast")
        if weakest is None or ratio < weakest[0]:
            weakest = ratio, ink, base
    require(weakest, f"{key}: samples must not be empty")
    return weakest[1], weakest[2]


def _rendered_pair(rows, item, element, spec, scale, key, *, outline=(0, 0)):
    if "samples" in spec:
        return _region_pair(rows, spec["samples"], element, scale, key, item)
    ink, base = _css_pair(rows, item, element["paint"], scale, key, outline)
    require(colour_contrast(ink["rgb"], base["rgb"]) >= measure.contrast_floor(item, key),
            f"{key}: insufficient screenshot contrast")
    return ink, base


def _samples(rows, report, case, *, capture):
    scale, approved = _pixel_scale(report["device"]), _pixel_scale(case["device"])
    for item in report["contrast"]["items"]:
        key = item["id"]
        element = report["elements"][key]
        spec = case["browser"]["elements"][key]
        if scale != approved and "samples" in spec:
            require(all(_pixel(pair[k], scale) == _pixel(pair[k], approved)
                        for pair in spec["samples"] for k in ("ink", "base")),
                    f"{key}: observed scale maps samples to different pixels")
        ink, base = _rendered_pair(rows, item, element, spec, scale, key)
        if "samples" in spec:
            if capture:
                item.update(foreground=ink["rgb"], background=[base["rgb"]])
            else:
                require(item["foreground"] == ink["rgb"] and item["background"] == [base["rgb"]],
                        f"{key}: contrast must use the weakest approved screenshot pair")
        if capture:
            element.update(ink=ink, base=base)
        else:
            require(measure.same_state(element["ink"], ink) and measure.same_state(element["base"], base),
                    f"{key}: screenshot sample mismatch")


def sample_pixels(data, report, case):
    """Populate raw capture observations from the baseline screenshot."""
    _samples(list(png_rows(data, report["device"])), report, case, capture=True)


def _contrast_item(item, key, spec, text, *, focused=False):
    fields = set() if focused else {"id", *_BOX}
    if not focused or "samples" not in spec:
        fields.update(("foreground", "background"))
    if text:
        fields.update(("text_px", "weight"))
    require(isinstance(item, dict) and item.keys() == fields, f"{key}: incorrect raw contrast fields")
    floor = measure.contrast_floor(item, key)
    if "samples" not in spec:
        require(measure.item_contrast(item) >= floor, f"{key}: insufficient CSS contrast")


def _contrast(proof, case):
    record(proof, "browser contrast", "", "items viewport")
    measure.validate_layout(proof)
    expected, device = case["expected"]["items"], case["device"]
    require(measure.same_state(proof["viewport"], device["viewport"]), "contrast viewport mismatch")
    require(len(proof["items"]) == len(expected), "incomplete browser contrast items")
    for item in proof["items"]:
        key = item.get("id")
        require(key in expected, "unexpected or missing browser contrast ID")
        _contrast_item(item, key, case["browser"]["elements"][key], expected[key] == "text")


def _inside(box, outer, label):
    record(box, label, "", "x y w h")
    for axis, dimension in (("x", "w"), ("y", "h")):
        start = measure.exact(measure.number(box[axis], label))
        size = measure.exact(measure.number(box[dimension], label, positive=True))
        origin = measure.exact(outer[axis])
        require(origin <= start and start + size <= origin + measure.exact(outer[dimension]),
                f"{label}: outside visible bounds")


def _elements(report, case, targets):
    recipe, device = case["browser"], report["device"]
    elements = report["elements"]
    require(isinstance(elements, dict) and elements.keys() == recipe["elements"].keys(), "browser element IDs mismatch")
    # Discovery is in DOM order; the approved Tab order can differ (e.g. tabindex).
    focus = set(recipe["focus"])
    expected = focus | {k for k, spec in recipe["elements"].items() if _control(spec["role"])}
    controls = measure.array(report, "controls")
    require(len(controls) == len(expected) and all(map(measure.nonblank, controls)) and set(controls) == expected,
            "discovered controls differ from approved controls")
    require(report["focusable"] == [k for k in controls if k in focus],
            "discovered keyboard targets differ from approved focus list")
    viewport = dict(x=0, y=0, **{k: Fraction(n) / measure.exact(device["scale"])
                                 for k, n in device["viewport"].items()})
    touch = touch_input(case)
    validate_touch(report["max_touch_points"], touch)
    kind = "touch" if touch else "pointer"
    minimum = target_minimum(targets, touch=touch)
    for item in report["contrast"]["items"]:
        key = item["id"]
        actual, approved = elements[key], recipe["elements"][key]
        record(actual, key, "", "box paint visible clipped overflow occluded role name fonts ink base "
               "description labels labelledby describedby controls")
        require(actual["visible"] is True and all(actual[k] is False for k in ("clipped", "overflow", "occluded")),
                f"{key}: invisible, clipped, overflowing or occluded")
        box, paint = actual["box"], actual["paint"]
        require(measure.same_state(box, {k: item[k] for k in _BOX}), f"{key}: contrast box differs from layout")
        _inside(box, viewport, key)
        _inside(paint, box, f"{key} paint")
        for field in ("role", "name"):
            value = actual[field]
            require((value is None or measure.nonblank(value)) and (approved[field] is None or value == approved[field]),
                    f"{key}: accessible {field} mismatch")
        for field in ("description", *_RELATIONS):
            require(actual[field] == approved[field], f"{key}: accessible {field} mismatch")
        if _control(actual["role"]) or key in focus:
            require(approved["role"] and approved["name"], f"{key}: unapproved control role or name")
            require(min(box["w"], box["h"]) >= minimum, f"{key}: {kind} target smaller than {minimum:g} CSS px")
        font = approved["font"]
        require(actual["fonts"] == ([font] if font else []), f"{key}: rendered font mismatch")
        require(font or measure.same_state(paint, box), f"{key}: UI fill must cover the element box")
    for a, b in recipe["peers"]:
        first, second = elements[a]["box"], elements[b]["box"]
        require(any(measure.exact(left[k]) + measure.exact(left[d]) <= measure.exact(right[k])
                    for k, d in (("x", "w"), ("y", "h")) for left, right in ((first, second), (second, first))),
                f"{a} and {b}: overlapping peers")
    return expected, touch, minimum


def _outline(row, device, baseline, data, spec):
    """Replay both the indicator and the control's current paint, not its unfocused colours."""
    key, marker = row["id"], row["marker"]
    require(re.fullmatch(r"#[0-9a-f]{6}", marker), f"{key}: need an opaque focus colour")
    width = measure.exact(measure.number(row["width"], "outline width", positive=True))
    offset = measure.exact(measure.number(row["offset"], "outline offset"))
    x, y, w, h = (measure.exact(row["box"][k]) for k in _BOX)
    view, zoom = device["viewport"], measure.exact(device["scale"])
    extent = offset + width
    require(0 <= offset and extent <= min(x, y) and (x+w+extent)*zoom <= view["w"]
            and (y+h+extent)*zoom <= view["h"], f"{key}: focus outline outside visible bounds")
    scale = _pixel_scale(device)
    gap, outset = offset * scale, extent * scale

    def side(edge, direction, limit):
        inner = edge * scale + direction * gap
        outer = edge * scale + direction * outset
        centre = (inner + outer) // 2
        adjacent = math.floor(outer) - 1 if direction < 0 else math.ceil(outer)
        # At the viewport edge only the inward neighbour can be observed.
        if not 0 <= adjacent < limit:
            adjacent = math.ceil(inner) if direction < 0 else math.floor(inner) - 1
        require(0 <= centre < limit and 0 <= adjacent < limit, f"{key}: missing adjacent focus pixel")
        return centre, adjacent

    cx, cy = (2*x + w)*scale // 2, (2*y + h)*scale // 2
    cols, lines = len(baseline[0]) // 3, len(baseline)
    points = {}
    for edge, direction in ((x, -1), (x+w, 1)):
        a, b = side(edge, direction, cols)
        points[a, cy] = b, cy
    for edge, direction in ((y, -1), (y+h, 1)):
        a, b = side(edge, direction, lines)
        points[cx, a] = cx, b
    require(len(points) == 4, f"{key}: indistinct focus outline samples")
    # Validate the entire PNG, but retain only the control, its outline and the
    # neighbouring pixel strip. Preserve viewport row numbers for sample replay.
    top, bottom = math.floor(y * scale - outset) - 1, math.ceil((y + h) * scale + outset)
    image = [line if top <= i <= bottom else b"" for i, line in enumerate(png_rows(data, device))]
    for (mx, my), (ax, ay) in points.items():
        require("#" + image[my][3*mx:3*mx+3].hex() == marker, f"{key}: focus outline not rendered on all sides")
        require(colour_contrast(marker, "#" + baseline[my][3*mx:3*mx+3].hex()) >= LIMITS["ui_ratio"],
                f"{key}: insufficient visible change on keyboard focus")
        require(colour_contrast(marker, "#" + image[ay][3*ax:3*ax+3].hex()) >= LIMITS["ui_ratio"],
                f"{key}: insufficient adjacent focus contrast")

    text = spec["font"] is not None
    _inside(row["paint"], row["box"], f"{key} focused paint")
    require(text or measure.same_state(row["paint"], row["box"]), f"{key}: focused UI fill must cover the box")
    _contrast_item(row["contrast"], key, spec, text, focused=True)
    _rendered_pair(image, row["contrast"], row, spec, scale, key, outline=(gap, outset))


def _traversal(report, recipe, baseline, screenshot):
    focus = measure.records(report, "focus")
    order = recipe["focus"]
    require([row.get("id") for row in focus] == order, "Tab order mismatch")
    initial = previous = None
    if "modal" in recipe:
        approved, modal = recipe["modal"], report["modal"]
        record(modal, "modal observation", "id name role mode initial wrap", "backward escape")
        require(modal["mode"] in ("native", "aria") and modal["role"] in ("dialog", "alertdialog")
                and all(modal[k] == approved[k] for k in ("id", "name", "initial")),
                "expected the named modal with focus on the approved initial element")
        initial = modal["initial"]
        require(order and modal["wrap"] == order[0], "Tab did not wrap inside the modal")
        require(modal["backward"] == order[::-1], "Shift+Tab did not cycle inside the modal")
        escape = modal["escape"]
        record(escape, "Escape observation", "focus", "open")
        require(escape["open"] == [] and escape["focus"] == approved["opener"],
                "Escape must close the modal and return focus to the approved opener")
    seen = set()
    for row in focus:
        record(row, "Tab target", "id marker", "box paint contrast visible occluded width offset screenshot")
        key = row["id"]
        require(row["visible"] is True and row["occluded"] is False, f"{key}: focus is not visible")
        require(measure.same_state(row["box"], report["elements"][key]["box"]), f"{key}: focus geometry shifted")
        data = screenshot(row["screenshot"])
        checksum = row["screenshot"]["sha256"]
        require(checksum not in seen, f"{key}: reused focus screenshot")
        seen.add(checksum)
        # The opening screenshot can already show the initial stop's ring. The
        # preceding verified stop shows those pixels without that stop focused.
        before = baseline
        if key == initial and previous is not None:
            before = list(png_rows(previous, report["device"]))
        _outline(row, report["device"], before, data, recipe["elements"][key])
        if initial is not None:
            previous = data
    for shift in measure.array(report, "shifts"):
        require(measure.number(shift, "layout shift") == 0, "observed layout shift")


def verify_runtime(case, scope, run, root, *, targets=None, delivery=None, certificates=None):
    """Return the verified raw contrast proof for scoring; native cases have none."""
    browser = case["browser"] is not None
    runtime = run.get("runtime")
    require(isinstance(runtime, dict) and scope in runtime, f"{scope}: missing runtime observation")
    row = runtime[scope]
    record(row, scope, "artifact sha256" if browser else "", "device")
    _device(row["device"], case["device"], browser)
    if not browser:
        require(delivery is None, f"{scope}: unexpected delivery for a native case")
        return None
    validate_delivery(delivery)
    report = measure.parse_json(artifact(root, row))
    record(report, scope, "build scope case_sha256 plan_sha256 capture_id url locale",
           "delivery device max_touch_points screenshot contrast elements controls focusable focus shifts"
           + (" modal" if "modal" in case["browser"] else ""))
    require(re.fullmatch(r"[0-9a-f]{64}", report["plan_sha256"]), f"{scope}: invalid capture plan_sha256")
    for key, expected in (("build", run["build"]), ("scope", scope), ("capture_id", run["capture_id"]),
                          ("plan_sha256", run.get("plan_sha256")), ("case_sha256", digest(case)),
                          ("locale", case["conditions"]["language"])):
        require(report[key] == expected, f"{scope}: capture {key} mismatch")
    require(report["url"] == delivery["url"] and report["delivery"] == delivery, f"{scope}: delivery mismatch")
    validate_device(report["device"])
    require(report["device"] == row["device"], f"{scope}: conflicting observed device")
    _contrast(report["contrast"], case)
    approved, touch, minimum = _elements(report, case, targets)

    # The capture directory is relocatable as a unit under the run root.
    prefix = row["artifact"][:row["artifact"].rfind("/") + 1]

    def screenshot(pin):
        record(pin, "screenshot", "artifact sha256")
        return artifact(root, dict(pin, artifact=prefix + pin["artifact"]))

    baseline = list(png_rows(screenshot(report["screenshot"]), report["device"]))
    _samples(baseline, report, case, capture=False)
    _traversal(report, case["browser"], baseline, screenshot)
    if certificates is not None:
        from formal_browser import cases
        from formal_cases import _examples

        certificates.extend(_examples(cases(case["browser"], report, approved, targets, touch=touch, minimum=minimum)))
    return report["contrast"]
