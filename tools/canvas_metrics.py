"""Compare observed canvas text and boxes with declared identities, not pixels or intended labels."""
import re
from unicodedata import normalize

import measure
import primitives
from verification.scopecheck import require

_FIELDS = {"bounds", "initial_fit", "nodes", "minimap", "roles", "details", "quantities"}
_NODE_FIELDS = {"id", "x", "y", "w", "h", "kind", "rendered", "summary", "role", "slot_px"}
_TEXT_FIELDS = {"id", "expected", "rendered"}
_ROOM_FIELDS = {"required_px", "available_px"}

# Each series has its own rule, so its remedy is not replaced by another series' advice.
_TEXT_CHECKS = {
    "roles": ("shape-label-association",
              "Keep each compared side's name in a fixed label outside the zoomed canvas."),
    "details": ("space-responsive-priority",
                "Measure the free width before shortening a detail. Hide it only when it does not fit."),
    "quantities": ("state-data-quality",
                   "Keep the number and shorten the words around it, or move the label into free space."),
}
_MINIMAP_RULE = "state-reversible-canvas"
_MINIMAP_REMEDY = "Move the minimap to a corner clear of every visible card, or hide it."
_ZOOM_RULE = "type-zoom-floor"


def _plain(text):
    return " ".join(normalize("NFC", text).split())


def _blank(text):
    """An ellipsis alone names nothing."""
    return not text.replace("…", " ").strip(" .")


def _shows(rendered, expected):
    """Find the whole expected text. A cut or longer word or number is a different value."""
    rendered, expected = _plain(rendered), _plain(expected)
    before = after = ""
    if expected[0].isdigit():
        before = r"(?<!\d)(?<!\d[.,])(?<!(?<!\w)[-−.])"
    elif expected[0].isalnum():
        before = r"(?<!\w)"
    if expected[-1].isdigit():
        after = r"(?![\w%]|[.,]\d)"
    elif expected[-1].isalnum():
        after = r"(?!\w)"
    return re.search(f"{before}{re.escape(expected)}{after}(?!…|\\.\\.\\.)", rendered) is not None


def _rows(canvas, key, allowed, required):
    rows = primitives.records(canvas, key)
    for i, row in enumerate(rows):
        where = f"canvas.{key}[{i}]"
        require(required <= row.keys() <= allowed,
                f"{where} requires {', '.join(sorted(required))}; allowed fields are {', '.join(sorted(allowed))}")
        for field in ("rendered", "summary"):
            require(field not in row or isinstance(row[field], str), f"{where}.{field} must be observed text")
    return rows


def _box(rect, where):
    require(isinstance(rect, dict), f"{where} must be a rectangle")
    measure._rect_fields(rect, where)
    return measure.Box.from_item(rect)


def _intersects(a, b):
    return a.left < b.right and b.left < a.right and a.top < b.bottom and b.top < a.bottom


def _metric(check, rule, total, missing, unknown, text, **extra):
    measured = total - len(unknown)
    detail = f"{check}: {len(missing)}/{measured} measured {text}; {len(unknown)} of {total} unmeasured."
    return dict(rule=rule, check=check, total=total, measured=measured, missing=missing, unknown=unknown,
                **extra, detail=detail)


def _finding(check, rule, item, actual, expected, **extra):
    return dict(item=item, check=check, rule=rule, status="review", actual=actual, expected=expected, **extra)


def _visible_nodes(layout, canvas):
    """Keep only nodes that reach the canvas; an offscreen name does not help anyone read the view."""
    if "bounds" in canvas:
        bounds = _box(canvas["bounds"], "canvas.bounds")
    else:
        view = layout.get("viewport")
        require(isinstance(view, dict), "canvas.nodes requires a viewport or canvas.bounds")
        bounds = _box({"x": 0, "y": 0, "w": view.get("w"), "h": view.get("h")}, "viewport")
    visible = []
    rows = _rows(canvas, "nodes", _NODE_FIELDS, {"id", "x", "y", "w", "h"})
    for i, node in enumerate(rows):
        where = f"canvas.nodes[{i}]"
        box = _box(node, where)
        require(node.get("kind", "card") in ("card", "group"), f"{where}.kind must be card or group")
        require(("role" in node) == ("slot_px" in node), f"{where} needs role and slot_px together")
        if "role" in node:
            require(primitives.nonblank(node["role"]), f"{where}.role must name a profile type role")
            primitives.number(node["slot_px"], f"{where}.slot_px", positive=True)
        if _intersects(box, bounds):
            visible.append((node, box))
    return visible, len(rows) - len(visible)


def _identities(visible, offscreen, initial_fit, findings):
    missing, unknown = [], []
    for node, _ in visible:
        if not _blank(node.get("summary", "")) or not _blank(node.get("rendered", "")):
            continue
        (missing if "rendered" in node else unknown).append(node["id"])
    # A partly measured view may still show a name, so only complete evidence makes it blank.
    blank = initial_fit and len(missing) == len(visible)
    if blank:
        findings.append(_finding(
            "identities", _ZOOM_RULE, "canvas", f"opening view shows no names on {len(visible)} visible nodes",
            "a readable name or summary in the opening view"))
    else:
        findings.extend(_finding("identities", _ZOOM_RULE, name, "no visible name, no summary recorded",
                                 "a visible name or summary") for name in missing)
    return _metric("identities", _ZOOM_RULE, len(visible), missing, unknown,
                   "visible nodes lack a name or recorded summary",
                   initial_fit=initial_fit, blank=blank, offscreen=offscreen)


def _zoom(visible, floors, findings):
    rows = [node for node, _ in visible if "role" in node]
    missing, unknown = [], []
    for node in rows:
        name, role, slot = node["id"], node["role"], node["slot_px"]
        if floors is None:
            unknown.append(name)
            continue
        require(role in floors, f"canvas node {name!r} names unknown type role {role!r}")
        floor = floors[role]
        detail = floor is not None and primitives.exact(slot) >= primitives.exact(floor)
        shrunk = not detail and not _blank(node.get("rendered", ""))
        field = "rendered" if detail else "summary"
        if shrunk:
            actual = f"detail text shown at {slot} CSS px"
        elif field not in node:
            unknown.append(name)
            continue
        elif _blank(node[field]):
            actual = f"no {'detail' if detail else 'summary'} at {slot} CSS px"
        else:
            continue
        missing.append(name)
        wanted = "detail" if detail else "a summary instead of detail"
        limit = "no slot reaches this role" if floor is None else f"{role} detail starts at {floor} CSS px"
        findings.append(_finding("zoom", _ZOOM_RULE, name, actual, f"{wanted}; {limit}"))
    return _metric("zoom", _ZOOM_RULE, len(rows), missing, unknown, "nodes show the wrong level of detail")


def _minimap(canvas, visible, findings):
    cards = [(node["id"], box) for node, box in visible if node.get("kind", "card") == "card"]
    hidden = canvas["minimap"] is None
    covered = []
    if not hidden:
        minimap = _box(canvas["minimap"], "canvas.minimap")
        covered = [name for name, box in cards if _intersects(minimap, box)]
    findings.extend(_finding("minimap", _MINIMAP_RULE, name, "covered by the minimap", "clear of the minimap",
                             remedy=_MINIMAP_REMEDY) for name in covered)
    return _metric("minimap", _MINIMAP_RULE, len(cards), covered, [], "visible cards are covered", hidden=hidden)


def _text_series(canvas, check, findings):
    rule, remedy = _TEXT_CHECKS[check]
    room = _ROOM_FIELDS if check == "details" else set()
    rows = _rows(canvas, check, _TEXT_FIELDS | room, {"id", "expected"})
    missing, unknown, avoidable = [], [], []
    for i, row in enumerate(rows):
        where = f"canvas.{check}[{i}]"
        require(primitives.nonblank(row["expected"]), f"{where}.expected must be nonblank text")
        sized = room & row.keys()
        require(not sized or sized == room, f"{where} needs required_px and available_px together")
        if sized:
            primitives.number(row["required_px"], f"{where}.required_px", positive=True)
            require(primitives.number(row["available_px"], f"{where}.available_px") >= 0,
                    f"{where}.available_px must be nonnegative")
        if "rendered" not in row:
            unknown.append(row["id"])
            continue
        if _shows(row["rendered"], row["expected"]):
            continue
        missing.append(row["id"])
        actual = f"shows {row['rendered']!r}" if row["rendered"].strip() else "shows nothing"
        if sized:
            if primitives.exact(row["required_px"]) > primitives.exact(row["available_px"]):
                continue  # Shortening is expected here; the metric still records the loss.
            avoidable.append(row["id"])
            actual += f" with {row['available_px']} CSS px free for {row['required_px']}"
        elif room:
            actual += "; free width not measured"
        findings.append(_finding(check, rule, row["id"], actual, repr(row["expected"]), remedy=remedy))
    extra = {"avoidable": avoidable} if room else {}
    return _metric(check, rule, len(rows), missing, unknown, "lose their expected text", **extra)


def inspect(layout, floors=None):
    """Return (metrics, findings) for the supplied series only; an omitted observation stays unknown.

    floors maps each type role to its first detail slot in CSS px, as build.zoom_floors returns.
    """
    if "canvas" not in layout:
        return [], []
    canvas = layout["canvas"]
    require(isinstance(canvas, dict) and canvas.keys() <= _FIELDS,
            f"canvas allows only {', '.join(sorted(_FIELDS))}")
    initial_fit = canvas.get("initial_fit", False)
    require(isinstance(initial_fit, bool), "canvas.initial_fit must be a boolean")
    require("nodes" in canvas or not initial_fit and "minimap" not in canvas,
            "canvas.initial_fit and canvas.minimap require canvas.nodes")

    metrics, findings = [], []
    if "nodes" in canvas:
        visible, offscreen = _visible_nodes(layout, canvas)
        metrics.append(_identities(visible, offscreen, initial_fit, findings))
        if any("role" in node for node, _ in visible):
            metrics.append(_zoom(visible, floors, findings))
        if "minimap" in canvas:
            metrics.append(_minimap(canvas, visible, findings))
    metrics.extend(_text_series(canvas, check, findings) for check in _TEXT_CHECKS if check in canvas)
    return metrics, findings
