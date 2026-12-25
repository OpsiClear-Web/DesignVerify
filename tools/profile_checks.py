"""Profile parameter validation and rule checks extracted from tools/build.py."""
from __future__ import annotations

from bisect import bisect_left
from collections import defaultdict
from fractions import Fraction
from itertools import chain, pairwise
import math
import sys

from primitives import exact, nonblank as text, px_deg
from policy import LIMITS, colour, luminance, luminance_ratio

MISSING = object()


def lookup(profile, dotted):
    node = profile
    for key in dotted.split("."):
        if not isinstance(node, dict) or key not in node:
            return MISSING
        node = node[key]
    return node


def adopted(rule):
    return rule.get("status", "adopted") == "adopted"


class UnknownInput(ValueError):
    """A profile value needed for a comparison is unavailable or invalid."""


def positive(value):
    return type(value) in (int, float) and 0 < value <= sys.float_info.max


def nonnegative(value):
    return type(value) in (int, float) and 0 <= value <= sys.float_info.max


def mapping(value):
    return isinstance(value, dict) and bool(value)


def numbers(value):
    return isinstance(value, list) and bool(value) and all(map(positive, value))


def interval(value):
    return numbers(value) and len(value) == 2 and value[0] <= value[1]


def need(profile, path, valid=positive):
    value = lookup(profile, path)
    if not valid(value):
        raise UnknownInput(f"missing or invalid {path}")
    return value


def settings(p, section, keys):
    values = need(p, section, mapping)
    if values.keys() != keys:
        raise UnknownInput(f"{section} needs exactly: {', '.join(sorted(keys))}")
    return values


def compare(condition, detail):
    return ("PASS" if condition else "FAIL"), detail


def type_roles(p):
    for name, role in need(p, "type_roles", mapping).items():
        if not text(name) or not mapping(role):
            raise UnknownInput("type_roles needs named records")
        if not positive(role.get("size")):
            raise UnknownInput(f"type_roles.{name}.size must be one positive number in CSS px")
        if role.get("case", "mixed") not in ("mixed", "upper"):
            raise UnknownInput(f"invalid case for {name}")
        yield name, role


def size_floor(p, caps=False):
    distance = need(p, "viewing.distance_cm")
    need(p, "viewing.css_px_per_inch")
    metric = "cap_height" if caps else "x_height"
    degrees = px_deg(p)
    if not positive(degrees):
        raise UnknownInput(f"cannot compute {metric} angle")
    angle = Fraction(degrees) * exact(need(p, f"fonts.sans.{metric}"))
    target = LIMITS["angle_deg"]
    floor = exact(target) / angle
    sizes = {name: role["size"] for name, role in type_roles(p)
             if (role.get("case") == "upper" if caps else name == "body")}
    if not sizes:
        raise UnknownInput("no uppercase role to compare" if caps else "missing type_roles.body")
    actual = ", ".join(f"{name} {size} px" for name, size in sizes.items())
    hits = sum(exact(size) >= floor for size in sizes.values())
    return compare(hits == len(sizes), f"Roles meeting the floor: {hits} of {len(sizes)} ({actual}); "
                   f"CSS size ≥ {target:g}° / (degrees per CSS px × {metric}). "
                   f"Floor ≈ {_exact_amount(round(floor, 3))} px at {distance} cm; compare before rounding.")


def role_count(p):
    count = sum(1 for _ in type_roles(p))
    lo, hi = LIMITS["roles_min"], LIMITS["roles_max"]
    return compare(lo <= count <= hi, f"{count} named type roles (local advisory range {lo}–{hi}). "
                   "Check distinct purposes and consistent use for content of equal priority")


def scale_step(p):
    groups = defaultdict(list)
    for name, role in type_roles(p):
        groups[need(role, "weight"), role.get("case", "mixed")].append((role["size"], name))
    closest = math.inf
    minimum = LIMITS["step"]
    hits = total = 0
    for group in groups.values():
        group.sort()
        for (a, left), (b, right) in pairwise(group):
            ratio = b / a
            total += 1
            hits += ratio >= minimum
            if ratio < closest:
                closest, pair = ratio, f"{left} to {right}"
    if closest == math.inf:
        raise UnknownInput("need two type roles of the same weight and case")
    return compare(closest >= minimum, f"Adjacent same-weight, same-case steps meeting the minimum: {hits} of {total}; "
                   f"smallest: {pair}, {closest:.3f}x (minimum {minimum:g}x)")


def stem_floor(p):
    dpr = exact(need(p, "display.dpr_min"))
    stems = need(p, "fonts.sans.stem", mapping)
    minimum = exact(LIMITS["stem_px"])
    smallest = math.inf
    thin = []
    for name, role in type_roles(p):
        weight = need(role, "weight")
        ratio = stems.get(weight)
        if not positive(ratio):
            raise UnknownInput(f"{name}: no valid stem metric for weight {weight}")
        width = exact(role["size"]) * exact(ratio) * dpr
        smallest = min(smallest, width)
        if width < minimum:
            thin.append(f"{name} at {role['size']} px, weight {weight}: {_exact_amount(width)} device px")
    total = len(p["type_roles"])
    detail = (f"{total - len(thin)} of {total} roles meet the minimum; "
              f"smallest estimated stem at {_exact_amount(dpr)}x: {_exact_amount(smallest)} device px "
              f"(minimum {_exact_amount(minimum)})")
    return compare(not thin, detail + ("; below minimum: " + "; ".join(thin) if thin else ""))


def spacing(p):
    bounds = need(p, "spacing.inner_pad", interval) + need(p, "spacing.outer_gap", interval)
    scale = need(p, "spacing.scale", mapping)
    if not all(text(name) and positive(value) for name, value in scale.items()):
        raise UnknownInput("spacing.scale needs nonempty token names and positive pixel values")
    return bounds, scale.values()


def grid_factors(p):
    def valid(values):
        return (isinstance(values, list) and values
                and all(positive(s) or isinstance(s, Fraction) and s > 0 for s in values))

    return need(p, "display.scale_factors", valid)


def whole_device_step(unit, scale):
    return (exact(unit) * exact(scale)).denominator == 1


def _exact_amount(value):
    if isinstance(value, Fraction) and value.denominator != 1 and value <= sys.float_info.max:
        decimal = float(value)
        if exact(decimal) == value:
            return str(decimal)
    return str(value)


def grid(p):
    unit = need(p, "grid.unit")
    step = exact(unit)
    bounds, tokens = spacing(p)
    factors = grid_factors(p)
    off = [v for v in chain(bounds, tokens) if exact(v) % step]
    fractional = [s for s in factors if not whole_device_step(step, s)]
    total = len(bounds) + len(tokens)

    def scales(values):
        return "[" + ", ".join(map(_exact_amount, values)) + "]"

    return compare(not off and not fractional, f"{total - len(off)} of {total} spacing bounds and tokens "
                   f"on the {unit} px grid; off-grid: {off}. Whole device steps at "
                   f"{len(factors) - len(fractional)} of {len(factors)} scales {scales(factors)}; "
                   f"fractional at {scales(fractional)}")


def spacing_scale(p):
    bounds, tokens = spacing(p)
    missing = [v for v in bounds if v not in tokens]
    return compare(not missing, f"{len(bounds) - len(missing)} of {len(bounds)} padding and gap bounds "
                   f"{bounds} px have a named token; missing: {missing}")


def card_height(p):
    unit = need(p, "grid.unit")
    step = exact(unit)
    aligned, details = True, []
    for name, rows in need(p, "card.anatomy", mapping).items():
        if not text(name) or not numbers(rows):
            raise UnknownInput(f"{name}: invalid card name or row heights")
        total, off = 0, []
        for row in rows:
            height = exact(row)
            total += height
            if height % step:
                off.append(row)
        if off:
            aligned = False
        details.append(f"{name}: {_exact_amount(total)} px, off-grid parts: {off}")
    return compare(aligned, f"{unit} px grid; " + "; ".join(details))


def proximity(p):
    ratio = need(p, "spacing.outer_gap", interval)[0] / need(p, "spacing.inner_pad", interval)[1]
    minimum = LIMITS["gap_ratio"]
    return compare(ratio >= minimum, f"smallest outer gap / largest inner padding = {ratio:.3f}x (minimum {minimum:g}x). "
                   "This compares extremes across the whole profile, which is stricter than the rule’s check of each group.")


def targets(p):
    values = settings(p, "targets", {"pointer_min", "touch_min"})
    pointer, touch = need(values, "pointer_min"), need(values, "touch_min")
    pointer_min, touch_min = LIMITS["pointer_px"], LIMITS["touch_px"]
    return compare(pointer >= pointer_min and touch >= touch_min,
                   f"configured minima: pointer {pointer} px vs {pointer_min:g}, touch {touch} px vs {touch_min:g}")


EASINGS = ("ease", "ease-in", "ease-out", "ease-in-out", "linear", "step-start", "step-end")


def _token_map(p, path, valid, expected):
    tokens = lookup(p, path)
    if not mapping(tokens):
        raise UnknownInput(f"{path} needs a nonempty map of named tokens")
    for name, value in tokens.items():
        if not text(name):
            raise UnknownInput(f"{path} needs nonblank token names")
        if not valid(value):
            raise UnknownInput(f"{path}.{name} must be {expected}")


def shape_tokens(profile):
    shape = settings(profile, "shape", {"radius", "stroke"})
    _token_map(profile, "shape.radius", nonnegative, "a finite nonnegative number in CSS px")
    _token_map(profile, "shape.stroke", positive, "a finite positive number in CSS px")
    return shape


def motion_tokens(profile):
    motion = settings(profile, "motion", {"duration_ms", "easing"})
    _token_map(profile, "motion.duration_ms", nonnegative, "a finite nonnegative number in ms")
    _token_map(profile, "motion.easing", lambda value: value in EASINGS, "one of " + ", ".join(EASINGS))
    return motion


def shape_scale(p):
    shape = shape_tokens(p)
    return "PASS", (f"Configured CSS px: radius {shape['radius']}, stroke {shape['stroke']}. "
                    "Check rendered corners and strokes separately.")


def motion_scale(p):
    motion = motion_tokens(p)
    return "PASS", (f"Configured durations (ms) {motion['duration_ms']}, easing {motion['easing']}. "
                    "Check playback and reduced motion separately.")


SURFACE_LEVELS = ("canvas", "group", "card", "selected")
CUE_LIMITS = {"ink": "text_ratio", "border": "ui_ratio", "focus": "ui_ratio"}


def palette(p, theme):
    path = f"color.{theme}"
    colors = need(p, path, mapping)
    for role in CUE_LIMITS:
        need(p, f"{path}.{role}", colour)
    surfaces = need(p, f"{path}.surfaces", mapping)
    for name in SURFACE_LEVELS:
        if name not in surfaces:
            raise UnknownInput(f"missing {path}.surfaces.{name}")
    for name, value in surfaces.items():
        if not text(name) or not colour(value):
            raise UnknownInput(f"invalid {path}.surfaces.{name}; expected a named #RRGGBB surface")
    return colors


def theme_parity(p):
    dark, light = palette(p, "dark"), palette(p, "light")
    roles = dark.keys() ^ light.keys()
    levels = dark["surfaces"].keys() ^ light["surfaces"].keys()
    return compare(not roles and not levels, "dark and light themes: "
                   f"unmatched roles: {sorted(map(str, roles))}; unmatched surfaces: {sorted(levels)}")


def theme_contrast(p):
    weakest, failed = {}, []
    total = 0
    for theme in ("dark", "light"):
        colors = palette(p, theme)
        cues = {role: luminance(colors[role]) for role in CUE_LIMITS}
        total += len(cues) * len(colors["surfaces"])
        for name, surface in colors["surfaces"].items():
            background = luminance(surface)
            for role, cue in cues.items():
                ratio = luminance_ratio(cue, background)
                if role not in weakest or ratio < weakest[role][0]:
                    weakest[role] = ratio, f"{theme}.{name}"
                if ratio < LIMITS[CUE_LIMITS[role]]:
                    failed.append(f"{role} on {theme}.{name} {ratio:.3f}:1")
    detail = f"{total - len(failed)} of {total} configured cue/surface pairs meet their minima; weakest: " + "; ".join(
        f"{role} on {where} {ratio:.3f}:1 (minimum {LIMITS[CUE_LIMITS[role]]:g}:1)"
        for role, (ratio, where) in weakest.items())
    return compare(not failed, detail + ("; below minimum: " + ", ".join(failed) if failed else ""))


def figure_ground(p):
    for theme in ("dark", "light"):
        palette(p, theme)
    return "REVIEW", ("In both rendered themes, check separation between canvas, group, card and selected card. "
                      "Check that background detail does not mask foreground content.")


Z_ORDER = ["grid", "groups", "guides", "edges", "nodes", "nodes_active", "decorations"]


def z_order(p):
    layers = need(p, "depth.z_order", lambda value: isinstance(value, list))
    if len(layers) != len(Z_ORDER) or not all(name in layers for name in Z_ORDER):
        raise UnknownInput("depth.z_order needs each layer exactly once: " + ", ".join(Z_ORDER))
    detail = "configured back to front: " + " → ".join(layers)
    if layers != Z_ORDER:
        detail += "; expected " + " → ".join(Z_ORDER)
    return compare(layers == Z_ORDER, detail)


def shortcut_key(key):
    return "".join(key.casefold().split())


def shortcuts(p):
    bindings = need(p, "shortcuts", mapping)
    actions = defaultdict(list)
    for action, key in bindings.items():
        if not text(action) or not text(key):
            raise UnknownInput("shortcuts needs nonempty action names and bindings")
        actions[shortcut_key(key)].append(action)
    duplicates = [f"{key}: {', '.join(names)}" for key, names in actions.items() if len(names) > 1]
    if duplicates:
        return "FAIL", "duplicate bindings ignoring case and spaces: " + "; ".join(duplicates)
    detail = ", ".join(f"{action}: {key}" for action, key in bindings.items())
    return "REVIEW", f"Check gestures and these shortcuts for conflicts with host conventions: {detail}"


def minimap_threshold(p):
    graph = settings(p, "graph", {"minimap_min_nodes"})
    count = need(graph, "minimap_min_nodes", lambda n: type(n) is int and n > 0)
    return "REVIEW", (f"Check when the minimap appears just below and at {count} nodes; "
                      "exercise reset and fit selection. In editable layouts, also check snap guides.")


def polarity(p):
    palette(p, "light")
    ink = palette(p, "dark")["ink"]
    level = luminance(ink)
    lo, hi = LIMITS["ink_min"], LIMITS["ink_max"]
    return compare(lo <= level <= hi, f"dark-theme ink {ink}: relative luminance {level:.3f} (target {lo:g}–{hi:g})")


def _zoom_scale(p):
    slots = settings(p, "zoom", {"slots"})["slots"]
    if not numbers(slots) or len(slots) < 2 or any(b <= a for a, b in pairwise(slots)):
        raise UnknownInput("zoom.slots needs at least two strictly increasing, finite positive sizes in CSS px")
    return slots


def zoom_floors(profile):
    """First canvas detail slot meeting each role's minimum, or None if unreachable."""
    slots = _zoom_scale(profile)
    floors = {}
    for name, role in type_roles(profile):
        index = bisect_left(slots, role["size"])
        floors[name] = slots[index] if index < len(slots) else None
    return floors


def zoom_floor(p):
    floors = zoom_floors(p)
    reachable = sum(slot is not None for slot in floors.values())
    detail = f"{reachable} of {len(floors)} roles reachable. Role minimum → first detail slot (CSS px): " + ", ".join(
        f"{name} {p['type_roles'][name]['size']} → {slot if slot is not None else 'no slot'}"
        for name, slot in floors.items())
    if reachable != len(floors):
        return "FAIL", f"{detail}. Extend zoom.slots beyond {p['zoom']['slots'][-1]} px to cover every role."
    return "REVIEW", (f"{detail}. Check the rendered canvas: summary below each slot, detail at and above it, "
                      "and access to detail by selection or zoom.")


def zoom_slots(p):
    slots = _zoom_scale(p)
    steps = [b / a for a, b in pairwise(slots)]
    lo, hi = min(steps), max(steps)
    lower, upper = LIMITS["zoom_min"], LIMITS["zoom_max"]
    hits = sum(lower <= step <= upper for step in steps)
    return compare(lower <= lo and hi <= upper, f"zoom.slots {slots}: {hits} of {len(steps)} steps in range; "
                   f"{lo:.3f}x to {hi:.3f}x (target {lower:g}–{upper:g})")


def optical_centre(p):
    offset = (need(p, "fonts.sans.cap_height") - need(p, "fonts.sans.ascent") + need(p, "fonts.sans.descent")) / 2
    return "REVIEW", (f"Estimated cap centre relative to box centre: {offset:+.3f} em (positive above). "
                      "Check the ink alignment of rendered labels and icons.")


def mono_scale(p, *, shared_slots=()):
    from decimal import Decimal

    sans = Decimal(str(need(p, "fonts.sans.x_height")))
    mono = Decimal(str(need(p, "fonts.mono.x_height")))
    delta = mono - sans
    if shared_slots:
        differences = ", ".join(f"{slot} → {Decimal(str(slot)) * delta:+.6g}" for slot in shared_slots)
        return "REVIEW", ("If inline identifiers share the surrounding role’s first detail slot, compare "
                          f"modelled x-heights (slot → mono minus sans, CSS px): {differences}. "
                          "Keep both runs on slots at or above the role minimum. Check actual fonts and ID recognition.")
    return "REVIEW", (f"Unconstrained x-height match ≈ {sans / mono:.6g}× the sans size, not a size token. "
                      f"At equal sizes, mono minus sans x-height ≈ {delta:+.6g} em. "
                      "Respect stroke minima and keep canvas text on slots at or above the role minimum. "
                      "Check the actual runs and record any difference in CSS px.")


def frame_period(p):
    hz = need(p, "display.refresh_hz")
    return "REVIEW", ("For drag, pan and zoom, check frame time ≤ 1000 / refresh_hz ms before rounding "
                      f"(≈ {1000 / hz:.1f} ms at {hz} Hz). Check input-to-display lag below {LIMITS['lag_ms']:g} ms.")


PROFILE_CHECKS = {
    "type-body-size": size_floor,
    "type-caps-size": lambda p: size_floor(p, caps=True),
    "type-role-count": role_count,
    "type-scale-step": scale_step,
    "type-stem-floor": stem_floor,
    "space-grid": grid,
    "space-scale": spacing_scale,
    "space-card-height": card_height,
    "space-proximity-ratio": proximity,
    "shape-radius-stroke": shape_scale,
    "state-target-size": targets,
    "state-platform-conventions": shortcuts,
    "state-reversible-canvas": minimap_threshold,
    "depth-z-order": z_order,
    "depth-figure-ground": figure_ground,
    "color-contrast": theme_contrast,
    "color-light-theme": theme_parity,
    "color-polarity": polarity,
    "type-zoom-slots": zoom_slots,
    "type-zoom-floor": zoom_floor,
    "type-optical-centre": optical_centre,
    "type-mono-scale": mono_scale,
    "time-direct-manipulation": frame_period,
    "time-motion": motion_scale,
}


def check_profile(p, rules=None):
    """One scoped result per adopted rule with profile parameters."""
    out = []
    for rid in PROFILE_CHECKS if rules is None else rules:
        if rules is not None:
            rule = rules[rid]
            if not adopted(rule) or not rule.get("params"):
                continue
            missing = [path for path in rule["params"] if lookup(p, path) in (MISSING, None)]
            if missing:
                out.append(("UNKNOWN", rid, "missing or null: " + ", ".join(missing)))
                continue
            if rid not in PROFILE_CHECKS:
                out.append(("UNKNOWN", rid, "no profile check for " + ", ".join(rule["params"])))
                continue
        try:
            status, detail = PROFILE_CHECKS[rid](p)
        except UnknownInput as exc:
            status, detail = "UNKNOWN", str(exc)
        if status == "PASS" and rules is not None and rule["check"] != "auto":
            status, detail = "REVIEW", f"{detail}; {rule['check']} check still required"
        out.append((status, rid, detail))
    return out
