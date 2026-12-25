"""Describe supplied observations against graph/principles.yaml.

Inspect grouping, contrast, event timings, safeguards and study results
independently. No overall grade is calculated. A series with no observations
and no plan is n/a. A null response on a planned trial counts as a miss
(observed for legibility, expected for predictability). A malformed plan
or missing planned row is an error.
"""
from __future__ import annotations

import argparse
import json
import math
import re
import sys
from collections import Counter, defaultdict
from decimal import Decimal, InvalidOperation
from fractions import Fraction
from functools import lru_cache
from itertools import chain
from pathlib import Path
from textwrap import TextWrapper
from typing import NamedTuple

import yaml

sys.dont_write_bytecode = True
from policy import LIMITS, contrast as colour_contrast

YAML_LIMIT = 1024 * 1024
_TARGET_NOTE = ("measure.py does not check target sizes. To check supplied hit boxes, "
                "use uv run tools/design.py CONTEXT --layout FILE.json with a pointer or touch context.")


# ------------------------------------------------------------------- input
class UniqueLoader(yaml.SafeLoader):
    def compose_node(self, parent, index):
        # Nested aliases let a few hundred bytes stand for billions of values.
        if self.check_event(yaml.events.AliasEvent):
            raise yaml.composer.ComposerError(None, None, "aliases are not supported", self.peek_event().start_mark)
        return super().compose_node(parent, index)

    def construct_object(self, node, deep=False):
        try:
            value = super().construct_object(node, deep)
            if type(value) is float:
                return _decimal_float(self.construct_scalar(node), value)
            return value
        except (AttributeError, IndexError, KeyError, OverflowError, ValueError) as exc:
            # Explicit tags can bypass PyYAML's normal scalar syntax checks.
            if not isinstance(node, yaml.ScalarNode):
                raise
            kind = node.tag.rsplit(":", 1)[-1]
            raise yaml.constructor.ConstructorError(None, None, f"invalid {kind} value", node.start_mark) from exc

    def construct_mapping(self, node, deep=False):
        mapping = super().construct_mapping(node, deep)
        if len(mapping) != len(node.value):
            raise yaml.constructor.ConstructorError(None, None, "duplicate mapping key", node.start_mark)
        return mapping


def load_yaml(path: Path, loader=UniqueLoader):
    with path.open(encoding="utf-8") as stream:
        text = stream.read(YAML_LIMIT + 1)
    if len(text) > YAML_LIMIT:
        raise ValueError("YAML file larger than 1 MiB")
    source = loader(text)
    source.name = path.name  # so that an error says which file
    return source.get_single_data()


def unique_object(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError(f"duplicate JSON key {key!r}")
        obj[key] = value
    return obj


def number(value, field, *, positive=False):
    try:
        if type(value) in (int, float) and math.isfinite(value) and (not positive or value > 0):
            return value
    except OverflowError:
        pass
    raise ValueError(f"{field} must be a finite {'positive ' if positive else ''}number")


def _decimal_float(text, value):
    """Keep ordinary floats, but never let distinct submitted decimals collapse onto one."""
    number(value, "float")
    printed = str(value)
    if text != printed:
        try:
            original = Decimal(text)
        except InvalidOperation as exc:
            raise ValueError("invalid decimal") from exc
        if original != Decimal(printed):
            raise ValueError("decimal must round-trip through float without changing value")
    return value


def json_float(text):
    return _decimal_float(text, float(text))


def exact(value):
    """Recover an already validated number's decimal value; keep integer arithmetic cheap."""
    return Fraction(str(value)) if type(value) is float else value


def parse_json(data: bytes):
    try:
        return json.loads(data.decode("utf-8-sig"), object_pairs_hook=unique_object,
                          parse_float=json_float, parse_constant=json_float)
    except (RecursionError, OverflowError) as exc:
        raise ValueError("JSON exceeds nesting or numeric limits") from exc


def nonblank(value):
    return isinstance(value, str) and value.strip() != ""


def array(obj, key):
    rows = obj.get(key, [])
    if not isinstance(rows, list):
        raise ValueError(f"{key} must be an array")
    return rows


def records(layout, key, flags=()):
    rows = array(layout, key)
    ids = set()
    for i, row in enumerate(rows):
        if not isinstance(row, dict):
            raise ValueError(f"{key}[{i}] must be an object")
        if "id" in row:
            if not nonblank(row["id"]) or row["id"] in ids:
                raise ValueError(f"{key}[{i}].id must be a unique non-blank string")
            ids.add(row["id"])
        for flag in flags:
            if flag in row and not isinstance(row[flag], bool):
                raise ValueError(f"{key}[{i}].{flag} must be a boolean")
    return rows


def contrast_floor(item, index):
    if "text_px" in item:
        number(item["text_px"], f"items[{index}].text_px", positive=True)
    if "weight" in item and not 1 <= number(item["weight"], f"items[{index}].weight") <= 1000:
        raise ValueError(f"items[{index}].weight must be between 1 and 1000")
    size = item.get("text_px", 0)
    large = (size >= LIMITS["large_pt"] * 4 / 3 or
             size >= LIMITS["bold_pt"] * 4 / 3 and item.get("weight", 0) >= LIMITS["bold_weight"])
    if "large" in item and item["large"] is not large:
        raise ValueError(f"items[{index}].large contradicts text_px and weight")
    return LIMITS["ui_ratio" if large or "text_px" not in item else "text_ratio"]


def over(colour, base):
    """Source-over in sRGB channel units; do not quantise intermediate layers."""
    raw = bytes.fromhex(colour[1:])
    if len(raw) == 3 or raw[3] == 255:
        return tuple(raw[:3])
    return tuple(b + (c - b) * raw[3] / 255 for c, b in zip(raw, base))


@lru_cache
def composited_contrast(foreground, layers):
    background = None
    for layer in layers:
        background = over(layer, background)
    return colour_contrast(over(foreground, background), background)


def item_contrast(item):
    def colour(value):
        return isinstance(value, str) and re.fullmatch(r"#[0-9a-fA-F]{6}(?:[0-9a-fA-F]{2})?", value)

    if "contrast" in item:
        raise ValueError("supply foreground and background colours, not a contrast ratio")
    foreground = item.get("foreground")
    layers = item.get("background")
    if "foreground" in item and not colour(foreground):
        raise ValueError("foreground must be #RRGGBB or #RRGGBBAA")
    if "background" in item:
        if not (isinstance(layers, list) and layers and all(map(colour, layers))):
            raise ValueError("background must list #RRGGBB or #RRGGBBAA layers back to front")
        if len(layers[0]) == 9 and layers[0][-2:].lower() != "ff":
            raise ValueError("the first background layer must be opaque")
    if foreground is None or layers is None:
        return None
    return composited_contrast(foreground, tuple(layers))


def _rect_fields(rect, where):
    for key in ("x", "y", "w", "h"):
        number(rect.get(key), f"{where}.{key}", positive=key in ("w", "h"))


def validate_layout(layout, *, inspect_item=None, inspect_label=None):
    """Validate geometry and colours; optionally inspect each pair and declared label once."""
    if not isinstance(layout, dict):
        raise ValueError("expected a layout object")
    if layout.get("direction", "ltr") not in ("ltr", "rtl"):
        raise ValueError("direction must be ltr or rtl")
    if "viewport" in layout:
        view = layout["viewport"]
        if not isinstance(view, dict):
            raise ValueError("viewport must be an object")
        for key in ("w", "h"):
            number(view.get(key), f"viewport.{key}", positive=True)
    items = records(layout, "items", ("caps", "large", "interactive"))
    for i, item in enumerate(items):
        where = f"items[{i}]"
        if "label_bounds" in item:
            alignment = label_alignment(item, where=where)
            if inspect_label is not None:
                inspect_label(i, item, alignment)
        else:
            _rect_fields(item, where)
        for key in ("rank", "order"):
            if key in item:
                number(item[key], f"{where}.{key}")
        floor = contrast_floor(item, i)
        ratio = item_contrast(item)
        if "group" in item and not nonblank(item["group"]):
            raise ValueError(f"items[{i}].group must be a non-blank string")
        if "text_px" not in item and item.get("caps"):
            raise ValueError(f"items[{i}] needs text_px for caps")
        if inspect_item is not None:
            inspect_item(i, item, floor, ratio)
    edges = array(layout, "edges")
    if edges:
        ids = {it["id"] for it in items if "id" in it}
        for i, edge in enumerate(edges):
            if not (isinstance(edge, list) and len(edge) == 2 and edge[0] != edge[1]
                    and all(isinstance(end, str) and end in ids for end in edge)):
                raise ValueError(f"edges[{i}] must name two distinct items")


def inspect_items(layout, target_px, *, label_metrics=None):
    """Report colour, target size and declared single-line label issues.

    Supply the applicable CSS pixel minimum, or None for no pointer input.
    Empty findings do not establish coverage, hit geometry or conformance.
    """
    if target_px is not None:
        number(target_px, "target_px", positive=True)
    findings = []

    def check_label(i, item, alignment):
        name = alignment["item"] = item.get("id") or f"items[{i}]"
        if alignment["status"] == "review":
            findings.append(alignment.copy() if label_metrics is not None else alignment)
        if label_metrics is not None:
            alignment["detail"] = f"{name!r}: {alignment['actual']}; tolerance ±{alignment['tolerance_px']} CSS px."
            label_metrics.append(alignment)

    def check(i, item, floor, ratio):
        small = (target_px is not None and item.get("interactive")
                 and min(item["w"], item["h"]) < target_px)
        if ratio is not None and ratio >= floor and not small:
            return
        label = item.get("id") or f"items[{i}]"
        if ratio is None or ratio < floor:
            if ratio is None:
                actual = "missing " + " and ".join(k for k in ("foreground", "background") if k not in item)
            else:
                shown = round(ratio, 2)
                actual = f"{shown:g}:1" if shown < floor else f"<{floor}:1"
            findings.append(dict(item=label, rule="color-contrast", status="unknown" if ratio is None else "below",
                                 actual=actual, expected=f"at least {floor}:1"))
        if small:
            findings.append(dict(item=label, rule="state-target-size", status="below",
                                 actual=f"{item['w']} × {item['h']} CSS px",
                                 expected=f"at least {target_px} × {target_px} CSS px"))

    validate_layout(layout, inspect_item=check, inspect_label=check_label)
    return findings


def profile_number(profile, path):
    node = profile
    for key in path.split("."):
        if not isinstance(node, dict) or key not in node:
            return None
        node = node[key]
    return number(node, path, positive=True)


# ----------------------------------------------------------------- helpers
def px_deg(profile):
    """Visual angle of one CSS px at the profile's viewing distance, in degrees."""
    density = profile_number(profile, "viewing.css_px_per_inch")
    distance = profile_number(profile, "viewing.distance_cm")
    if density is None or distance is None:
        return None
    return math.degrees(2 * math.atan((2.54 / density) / (2 * distance)))


class Box(NamedTuple):
    left: int | Fraction
    top: int | Fraction
    right: int | Fraction
    bottom: int | Fraction

    @classmethod
    def from_rect(cls, x, y, w, h):
        x, y = exact(x), exact(y)
        return cls(x, y, x + exact(w), y + exact(h))

    @classmethod
    def from_item(cls, item):
        return cls.from_rect(item["x"], item["y"], item["w"], item["h"])

    def contains(self, other):
        return (self.left <= other.left and self.top <= other.top
                and self.right >= other.right and self.bottom >= other.bottom)

    def gaps(self, other):
        return (max(other.left - self.right, self.left - other.right, 0),
                max(other.top - self.bottom, self.top - other.bottom, 0))


def label_offsets(control, label, size):
    """Exact signed gaps and offset; positive offset is above, as for type-optical-centre."""
    top, bottom = label.top - control.top, control.bottom - label.bottom
    return top, bottom, Fraction(bottom - top, 2), max(1, Fraction(size, 8))


def _label_px(value, where):
    if abs(value) > sys.float_info.max:
        raise ValueError(f"{where} distance must be finite")
    if value.denominator == 1:
        return value.numerator
    shown = float(value)
    if not shown:
        raise ValueError(f"{where} distance is too small to represent")
    return shown


def label_alignment(item, *, where="item"):
    """Inspect an explicitly supplied single-line label rectangle, not inferred glyph ink."""
    bounds = item.get("label_bounds")
    if not isinstance(bounds, dict) or bounds.keys() != {"x", "y", "w", "h"}:
        raise ValueError(f"{where}.label_bounds requires exactly x, y, w and h")
    _rect_fields(item, where)
    _rect_fields(bounds, f"{where}.label_bounds")
    size = number(item.get("text_px", bounds["h"]), f"{where}.text_px", positive=True)
    control, label = Box.from_item(item), Box.from_item(bounds)
    if max(control.right, control.bottom, label.right, label.bottom) > sys.float_info.max:
        raise ValueError(f"{where} control and label_bounds edges must be finite")

    top, bottom, offset, tolerance = label_offsets(control, label, exact(size))
    contained = control.contains(label)
    displaced = abs(offset) > tolerance
    status = "review" if displaced or not contained else "within"
    offset_px, tolerance_px = _label_px(offset, where), _label_px(tolerance, where)
    actual = f"label centre offset {offset_px:+} CSS px (positive above)"
    if displaced:
        actual += ", too high" if offset > 0 else ", too low"
    if not contained:
        actual += "; label extends outside control (check clipping)"
    return dict(rule="type-optical-centre", grade="heuristic", status=status, contained=contained,
                top_gap_px=_label_px(top, where), bottom_gap_px=_label_px(bottom, where),
                offset_px=offset_px, tolerance_px=tolerance_px, actual=actual,
                expected=f"label inside control and vertical centre offset within ±{tolerance_px} CSS px")


def gap(a, b):
    """Edge-to-edge distance in CSS px; compare squared distances before rounding."""
    return math.hypot(*Box.from_item(a).gaps(Box.from_item(b)))


def wilson(k, n, z=1.96):
    p = k / n
    centre = (p + z * z / (2 * n)) / (1 + z * z / n)
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return max(0.0, centre - half), min(1.0, centre + half)


def _wilson_text(hits, total):
    """Keep each bound distinct from the other and from any endpoint it excludes."""
    lo, hi = wilson(hits, total)
    gap = hi - lo
    if 0 < hits < total:
        gap = min(gap, lo, 1 - hi)
    places = max(2, math.ceil(-math.log10(gap)))
    return f"Wilson 95% interval {lo:.{places}f}-{hi:.{places}f}"


def _share_text(score):
    """Rounding must not turn a rare hit or miss into an endpoint."""
    if score is None:
        return "n/a"
    rounded = f"{score:.2f}"
    if 0 < score < 1 and rounded in ("0.00", "1.00"):
        return (">" if rounded == "0.00" else "<") + rounded
    return rounded


# ---------------------------------------------------------------- measures
# Each takes (layout, profile) and returns (score or None, note).
def proximity(layout, profile):
    items = [it for it in layout.get("items", []) if "group" in it]
    groups = Counter(it["group"] for it in items)
    if len(groups) < 2 or min(groups.values()) < 2:
        return None, "needs at least two groups, each with at least two items"

    boxes = [Box.from_item(item) for item in items]
    peer = [math.inf] * len(items)
    outsider = [math.inf] * len(items)
    for i, a in enumerate(boxes):
        for j in range(i):
            nearest = peer if items[i]["group"] == items[j]["group"] else outsider
            dx, dy = a.gaps(boxes[j])
            squared = dx * dx + dy * dy
            nearest[i] = min(nearest[i], squared)
            nearest[j] = min(nearest[j], squared)
    closer = ties = 0
    for a, b in zip(peer, outsider):
        closer += a < b
        ties += a == b
    return closer / len(items), f"{closer} of {len(items)} grouped items nearer a peer; ties: {ties}"


def contrast(layout, profile):
    items = records(layout, "items")
    hits = measured = 0
    for i, item in enumerate(items):
        floor = contrast_floor(item, i)
        ratio = item_contrast(item)
        if ratio is not None:
            measured += 1
            hits += ratio >= floor
    if not measured or measured != len(items):
        need = "needs foreground and background for every item"
        return None, f"{need} ({measured} of {len(items)} pairs supplied)" if items else need
    return hits / measured, f"{hits} of {measured} items at or above their contrast minimum"


def milliseconds(row, key, where):
    ms = number(row.get(key), f"{where}.{key}")
    if ms < 0:
        raise ValueError(f"{where}.{key} must not be negative")
    return ms


_EVENT_KINDS = ("command", "frame", "input")


def event_series(layout, profile, command_misses, *, kinds=None, expected_ids=None):
    """Count once per event. A kind without a usable budget has a total but no hit count."""
    ids = defaultdict(set)
    frame_ms = None
    hits, totals = Counter(), Counter()
    failed = unfinished = 0
    for i, event in enumerate(array(layout, "events")):
        if (not isinstance(event, dict) or event.get("kind") not in _EVENT_KINDS
                or not event.keys() <= {"id", "kind", "ms", "outcome"}):
            raise ValueError(f"events[{i}] needs kind (command, frame or input), ms, optional id and outcome only for commands")
        kind = event["kind"]
        if kind == "command":
            outcome = event.get("outcome")
            if outcome not in ("completed", "failed", "unfinished"):
                raise ValueError(f"events[{i}].outcome must be completed, failed or unfinished")
        elif "outcome" in event:
            raise ValueError(f"events[{i}].outcome is only valid for commands")
        if expected_ids is not None or "id" in event:
            name = event.get("id")
            if not nonblank(name) or name in ids[kind]:
                raise ValueError(f"events[{i}].id must be nonblank and unique within {kind}")
            ids[kind].add(name)
        ms = milliseconds(event, "ms", f"events[{i}]")
        if kinds is not None and kind not in kinds:
            continue
        if kind == "frame":
            if kind not in totals:
                hz = profile_number(profile, "display.refresh_hz")
                if hz is not None:
                    frame_ms = number(1000 / hz, "frame period", positive=True)
            if frame_ms is not None:
                hits[kind] += ms <= frame_ms
        elif kind == "input":
            hits[kind] += ms < LIMITS["lag_ms"]
        else:
            hits[kind] += outcome == "completed" and ms <= LIMITS["command_ms"]
            failed += outcome == "failed"
            unfinished += outcome == "unfinished"
        totals[kind] += 1
    if expected_ids is not None:
        for kind, observed in ids.items():
            if observed != set(expected_ids.get(kind, ())):
                raise ValueError(f"{kind} events do not match the approved IDs")
    if command_misses is not None and "command" in totals:
        late = totals["command"] - hits["command"] - failed - unfinished
        command_misses.update(late=late, failed=failed, unfinished=unfinished)
    counts = None
    if totals and (not kinds or kinds <= totals.keys()) and totals.keys() == hits.keys():
        counts = hits.total(), totals.total()
    return counts, hits, totals


def command_summary(misses):
    return (f"command misses: late completions {misses['late']}, failed {misses['failed']}, "
            f"unfinished {misses['unfinished']}")


def feedback(layout, profile):
    misses = {}
    counts, hits, totals = event_series(layout, profile, misses)
    if not totals:
        return None, "needs logged events"
    summary = f"; {command_summary(misses)}" if misses else ""
    if counts is not None and len(totals) == 1:
        kind = next(iter(totals))
        passed, total = counts
        return passed / total, (f"{passed} of {total} {kind} events on time; "
                                f"{_wilson_text(passed, total)}{summary}")

    details = []
    for kind in _EVENT_KINDS:
        if kind not in totals:
            details.append(f"{kind}: n/a")
        elif kind not in hits:
            details.append(f"{kind}: n/a ({totals[kind]} logged; needs display.refresh_hz)")
        else:
            details.append(f"{kind}: {hits[kind]}/{totals[kind]}")
    breakdown = "; ".join(details) + summary
    if counts is None:
        return None, f"events on time by kind: {breakdown}"
    passed, total = counts
    return passed / total, f"{passed} of {total} events on time ({breakdown})"


_MISSING = object()


def _difference(a, b):
    """First mismatch only. Build its path while unwinding, not for every matching field."""
    if type(a) is type(b):
        if isinstance(a, dict):
            for key, value in a.items():
                if diff := _difference(value, b.get(key, _MISSING)):
                    diff[0].append(key)
                    return diff
            if len(a) == len(b):
                return None
            key = next(k for k in b if k not in a)
            return [key], _MISSING, b[key]
        if isinstance(a, list):
            if len(a) == len(b):
                for index, (x, y) in enumerate(zip(a, b)):
                    if diff := _difference(x, y):
                        diff[0].append(index)
                        return diff
                return None
        elif a == b:
            return None
    return [], a, b


def same_state(a, b):
    """JSON object order is immaterial, but true is not the number 1."""
    return _difference(a, b) is None


_CONFIRM_DETAILS = ("target", "loss", "control")
_CONFIRM_MODE = {"mode", *_CONFIRM_DETAILS}
_CONFIRM_TEXT = (*_CONFIRM_DETAILS, "confirmation", "intent", "committed_target")
_CONCURRENT_FIELDS = {"id", "before", "after", "concurrent", "local", "remote", "restored", "reloaded"}
_RESOLUTION_TIMES = ("conflict_ms", "activated_ms", "committed_ms", "reloaded_ms")
_ACTION_FIELDS = {
    "undo": {"id", "before", "after", "restored"},
    "confirm": {"id", "before", "after", *_CONFIRM_TEXT, "confirmed_ms", "committed_ms"},
    "concurrent": _CONCURRENT_FIELDS,
    "resolve": {*_CONCURRENT_FIELDS, "blocked", "shown_local", "shown_remote", "control", "intent",
                *_RESOLUTION_TIMES},
}


def _edit_units(mode, action=None):
    """Index approved paths. At capture, join each writer's successive values at the same leaf."""
    resolve = mode["mode"] == "resolve"
    fields = {"mode", "local", "remote"}
    if resolve:
        fields.update(("control", "resolved"))
        if not nonblank(mode.get("control")) or not isinstance(mode.get("resolved"), dict):
            raise ValueError("conflict resolution needs an approved control and resolved state")
    if mode.keys() != fields:
        raise ValueError("concurrent undo needs exactly the approved write plan fields")

    tree, local, remote = {}, set(), set()
    for writer, touched in (("local", local), ("remote", remote)):
        plan = mode[writer]
        if not isinstance(plan, list) or not plan:
            raise ValueError(f"expected a nonempty {writer} write plan")
        if action is not None and (not isinstance(action[writer], list) or len(action[writer]) != len(plan)):
            raise ValueError(f"{writer} writes must cover the approved history exactly")
        for i, spec in enumerate(plan):
            if not isinstance(spec, dict) or spec.keys() != {"path", "unit"}:
                raise ValueError("each approved write needs path and conflict unit")
            path, unit = spec["path"], spec["unit"]
            if not (nonblank(unit) and isinstance(path, list) and path and all(map(nonblank, path))):
                raise ValueError("write paths need nonblank object keys and a nonblank conflict unit")
            touched.add(unit)
            branch = tree
            for key in path[:-1]:
                branch = branch.setdefault(key, {})
                if not isinstance(branch, dict):
                    raise ValueError("conflicting parent and child paths; approve the whole parent")
            leaf = branch.setdefault(path[-1], (unit, {}))
            if isinstance(leaf, dict) or leaf[0] != unit:
                raise ValueError("conflicting path or unit; approve one unit per atomic path")
            if action is None:
                continue
            row = action[writer][i]
            if (not isinstance(row, dict) or row.get("path") != path
                    or not row.keys() <= {"path", "before", "after"}):
                raise ValueError(f"{writer} write {i} must match the approved path in order")
            old, new = row.get("before", _MISSING), row.get("after", _MISSING)
            history = leaf[1]
            prior = history.get(writer)
            if same_state(old, new) or (prior and not same_state(prior[1], old)):
                raise ValueError(f"{writer} write {i} needs a real, continuous state change")
            history[writer] = (prior[0] if prior else old, new)
    conflicts = local & remote
    if bool(conflicts) != resolve:
        raise ValueError("shared conflict units require explicit resolution; independent edits require ordinary concurrent undo")
    return tree, conflicts


def valid_action_mode(mode):
    if not isinstance(mode, dict):
        return mode == "undo"
    if mode.get("mode") in ("concurrent", "resolve"):
        try:
            _edit_units(mode)
        except ValueError:
            return False
        return True
    return (mode.keys() == _CONFIRM_MODE and mode["mode"] == "confirm"
            and all(nonblank(mode[key]) for key in _CONFIRM_DETAILS) and mode["target"] != mode["loss"])


def _wording_error(text, target, loss):
    """Require separate literal mentions, in either order, even if one phrase contains the other."""
    if target == loss:
        return "target and loss use identical wording"
    obj, effect = (re.compile(rf"(?<!\w){re.escape(term)}(?!\w)") for term in (target, loss))
    name, cost = obj.search(text), effect.search(text)
    if not name and not cost:
        return "confirmation is missing both the target and loss"
    if not name or not cost:
        return "confirmation is missing the exact " + ("target" if not name else "loss")
    if not (effect.search(text, name.end()) or obj.search(text, cost.end())):
        return "target and loss overlap instead of appearing separately"


def _undo_field(before, after, concurrent):
    """The atomic endpoint rule only. It cannot establish write independence."""
    if same_state(before, after):
        return concurrent,
    if same_state(after, concurrent):
        return before,
    return None


def _concurrent_difference(before, after, concurrent, restored, tree, conflicts, where):
    if not isinstance(tree, dict):
        unit, writes = tree or (None, {})
        for writer, start, end in (("local", before, after), ("remote", after, concurrent)):
            change = writes.get(writer)
            if change is None:
                if not same_state(start, end):
                    raise ValueError(f"{where} has an unrecorded {writer} change")
            elif not same_state(start, change[0]) or not same_state(end, change[1]):
                raise ValueError(f"{where} {writer} history disagrees with snapshots")
        if unit in conflicts:
            return None  # Checked against the independently approved resolution, not a fieldwise merge.
        choice = _undo_field(before, after, concurrent)
        if choice is None:
            raise ValueError(f"{where} has an unresolved conflict")
        return _difference(choice[0], restored)

    if not (isinstance(before, dict) and isinstance(after, dict) and isinstance(concurrent, dict)):
        raise ValueError(f"{where} write paths must descend through common objects only")
    first = None
    if not isinstance(restored, dict):
        first = ([], before, restored)
        restored = {}
    for key in dict.fromkeys(chain(before, after, concurrent, restored, tree)):
        # Validate every history even when an earlier restoration already failed.
        diff = _concurrent_difference(before.get(key, _MISSING), after.get(key, _MISSING),
                                      concurrent.get(key, _MISSING), restored.get(key, _MISSING),
                                      tree.get(key), conflicts, where)
        if diff and not first:
            diff[0].append(key)
            first = diff
    return first


def _resolved(action, mode, where):
    """Both versions stayed and were shown until someone activated the approved control, then its outcome was saved."""
    if not nonblank(action["control"]) or not nonblank(action["intent"]):
        raise ValueError(f"{where} needs a resolution control and intent")
    shown, activated, committed, reloaded = (milliseconds(action, key, where) for key in _RESOLUTION_TIMES)
    return (same_state(action["blocked"], action["concurrent"]) and same_state(action["shown_local"], action["after"])
            and same_state(action["shown_remote"], action["concurrent"])
            and action["control"] == mode["control"] and action["intent"] == "activate"
            and shown < activated < committed < reloaded and same_state(action["restored"], mode["resolved"]))


def _shape(value):
    """Show structure, never snapshot text, numbers or individual collection entries."""
    if value is _MISSING:
        return "missing"
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, list):
        return f"array ({len(value)} {'entry' if len(value) == 1 else 'entries'})"
    if isinstance(value, dict):
        return "object"
    if isinstance(value, str):
        return "string"
    return "integer" if isinstance(value, int) else "float"


def _undo_finding(diff):
    path, expected, actual = diff
    # State objects can also be keyed by arbitrary user data. Show simple field names only.
    field = ""
    for key in reversed(path):
        if isinstance(key, int):
            field += f"[{key}]"
        elif re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,31}", key):
            field += ("." if field else "") + key
        else:
            field += "[private key]"
    want, got = _shape(expected), _shape(actual)
    if want == got:
        got = f"different {got}"
    if expected is _MISSING:
        remedy = f"Remove {field} on undo rather than leaving a value, even null."
    elif isinstance(expected, list):
        remedy = f"Restore all original {field} entries in order, including removed entries."
    else:
        remedy = f"Keep the original value and type of {field} in the undo record and restore both."
    return dict(expected=f"{field} after undo: {want} (from before)", actual=f"{field}: {got}", remedy=remedy,
                retry=f"Repeat the operation on a copy, undo once and compare {field} with the original.")


def safe_action(action, i, mode=_MISSING, *, findings=None):
    where = f"actions[{i}]"
    if mode is _MISSING:  # Only standalone diagnostics lack an approved inventory.
        if "concurrent" in action:
            raise ValueError(f"{where} concurrent undo requires independently approved conflict units and write history")
        kind = "undo" if "restored" in action else "confirm"
    elif isinstance(mode, dict) and mode.get("mode") in ("concurrent", "resolve"):
        kind = mode["mode"]  # _edit_units validates the plan and capture together.
    elif valid_action_mode(mode):
        kind = mode["mode"] if isinstance(mode, dict) else mode
    else:
        raise ValueError(f"{where} needs an approved action ID and mode")
    if action.keys() != _ACTION_FIELDS[kind]:
        raise ValueError(f"{where} needs exactly the fields for {kind} proof")
    for key in ("before", "after", "concurrent", "restored", "reloaded", "blocked", "shown_local", "shown_remote"):
        if key in action and not isinstance(action[key], dict):
            raise ValueError(f"{where}.{key} must be a state object")
    before, after = action["before"], action["after"]
    if same_state(before, after):
        raise ValueError(f"{where} must show a state change")
    if kind != "confirm":
        if kind != "undo":  # Only approved cases, which need no explanation here.
            tree, conflicts = _edit_units(mode, action)
            diff = _concurrent_difference(before, after, action["concurrent"], action["restored"],
                                          tree, conflicts, where)
            settled = kind != "resolve" or _resolved(action, mode, where)
            return not diff and settled and same_state(action["restored"], action["reloaded"])
        diff = _difference(before, action["restored"])
        if findings is None or not diff:
            return not diff
        detail = _undo_finding(diff)
    else:
        for key in _CONFIRM_TEXT:
            if not nonblank(action[key]):
                raise ValueError(f"{where}.{key} must be a nonblank string")
        confirmed = milliseconds(action, "confirmed_ms", where)
        committed = milliseconds(action, "committed_ms", where)
        errors = []
        if confirmed >= committed:
            errors.append("commit preceded confirmation" if committed < confirmed
                          else "commit and confirmation were simultaneous")
        if action["intent"] != "activate":
            errors.append("no explicit activation of the affirmative control")
        if action["committed_target"] != action["target"]:
            errors.append("committed target differs from the confirmation target")
        if mode is not _MISSING:
            errors.extend(f"{key} differs from approval" for key in _CONFIRM_DETAILS if action[key] != mode[key])
        if wording := _wording_error(action["confirmation"], action["target"], action["loss"]):
            errors.append(wording)
        if not errors or findings is None:
            return not errors
        detail = dict(expected="separate target and loss wording; affirmative activation before commit to that target",
                      actual="; ".join(errors),
                      remedy="Name the exact target and loss separately. Commit only to that target on explicit activation.",
                      retry="On a copy, dismiss first (no change). Then check the wording, activate and verify target and order.")
    findings.append(dict(action=action["id"], rule="state-undo-over-confirm", status="failed", **detail))
    return False


def _check_actions(layout, modes=None, findings=None):
    actions = records(layout, "actions")
    if modes is not None and (not isinstance(modes, dict) or len(actions) != len(modes)):
        raise ValueError("actions must cover exactly the approved IDs")
    if not actions:
        return None, "needs logged actions"
    try:
        hits = sum(safe_action(a, i, _MISSING if modes is None else modes.get(a.get("id")), findings=findings)
                   for i, a in enumerate(actions))
    except RecursionError as exc:
        raise ValueError("action states exceed nesting limit") from exc
    return hits / len(actions), f"{hits} of {len(actions)} logged actions with a safeguard"


def forgiveness(layout, profile, *, modes=None):
    return _check_actions(layout, modes)


def inspect_actions(layout):
    """Report failed supplied safeguards, not coverage or approval of the action inventory."""
    findings = []
    _check_actions(layout, findings=findings)
    return findings


def action_lines(finding):
    yield f"  Action {finding['action']!r} [{finding['status']} {finding['rule']}]"
    yield f"    Expected: {finding['expected']}. Actual: {finding['actual']}."
    yield f"    Remedy: {finding['remedy']}"
    yield f"    Retry: {finding['retry']}"


def trial_ids(values):
    if not isinstance(values, list) or not values or not all(map(nonblank, values)):
        raise ValueError("planned trial ids must be a non-empty list of non-blank strings")
    ids = set(values)
    if len(ids) != len(values):
        raise ValueError("duplicate planned trial id")
    return ids


def trial_counts(layout, key, *, expected_ids=None):
    """Return exact matches, trials, all-correct participants and distinct participants."""
    trials, plan = layout.get("trials", {}), layout.get("trial_plan", {})
    for field, data in (("trials", trials), ("trial_plan", plan)):
        if not isinstance(data, dict) or data.keys() - {"legibility", "predictability"}:
            raise ValueError(f"{field} must be an object keyed by legibility or predictability")
    rows = array(trials, key)
    if not rows and key not in plan:
        return None
    if not nonblank(layout.get("study")):
        raise ValueError("trials need a non-blank study")
    remaining = trial_ids(plan.get(key))
    if expected_ids is not None and remaining != expected_ids:
        raise ValueError(f"{key} does not match the approved trial ids")
    fields = {"id", "participant", "expected", "observed"}
    timing = ("predicted_ms", "acted_ms", "outcome_ms")
    if key == "predictability":
        fields.update(timing)
    hits = 0
    all_correct = {}
    for i, row in enumerate(rows):
        where = f"trials.{key}[{i}]"
        if not (isinstance(row, dict) and row.keys() == fields and nonblank(row["participant"])):
            raise ValueError(f"{where} needs a participant and fields {sorted(fields)}")
        if not nonblank(row["id"]) or row["id"] not in remaining:
            raise ValueError(f"{where} has a duplicate or unplanned id")
        remaining.remove(row["id"])
        truth, response = row["expected"], row["observed"]
        if key == "predictability":
            predicted, acted, outcome = (milliseconds(row, k, where) for k in timing)
            if not predicted < acted <= outcome:
                raise ValueError(f"{where} needs predicted_ms < acted_ms <= outcome_ms")
            truth, response = response, truth
        if not nonblank(truth) or (response is not None and not nonblank(response)):
            raise ValueError(f"{where} needs non-blank labels; use null only for a missing response")
        matched = truth == response
        hits += matched
        participant = row["participant"]
        all_correct[participant] = matched and all_correct.get(participant, True)
    if remaining:
        raise ValueError(f"trials.{key} is missing planned observations")
    return hits, len(rows), sum(all_correct.values()), len(all_correct)


def trial_share(layout, key):
    counts = trial_counts(layout, key)
    if counts is None:
        return None, f"needs trials.{key}"
    hits, total, successes, participants = counts
    return hits / total, (f"{hits} of {total} planned trials exact; {_share_text(successes / participants)}  "
                          f"{successes} of {participants} participants all correct "
                          f"(participant {_wilson_text(successes, participants)})")


def legibility(layout, profile):
    return trial_share(layout, "legibility")


def predictability(layout, profile):
    return trial_share(layout, "predictability")


MEASURES = {f.__name__: f for f in (proximity, contrast, feedback, forgiveness, legibility, predictability)}

# One mapping for diagnostic rule links and the evidence recomputed from raw observations.
TRIALS = {"type-glyph-distinct": "legibility", "state-action-labels": "predictability"}
TIMING = {"time-command-speed": {"command"}, "time-direct-manipulation": {"frame", "input"}}
INVENTORIES = {"color-contrast": "items", "state-undo-over-confirm": "actions"}
MEASURED = frozenset((*TRIALS, *TIMING, *INVENTORIES))


# ------------------------------------------------- descriptive task study
_TASK_OUTCOMES = ("unaided", "assisted", "delegated", "failed", "abandoned", "unobserved")


def experience_summary(layout):
    """One opportunity per assignment. Keep elapsed effort within its outcome, never in a score."""
    if "experience" not in layout:
        return None
    if not nonblank(layout.get("study")):
        raise ValueError("experience needs a non-blank study")
    study = layout["experience"]
    labels = ("goal", "cohort", "window")
    if not isinstance(study, dict) or study.keys() != {*labels, "planned", "attempts"}:
        raise ValueError("experience needs exactly goal, cohort, window, planned and attempts")
    summary = {key: study[key] for key in labels}
    if not all(map(nonblank, summary.values())):
        raise ValueError("experience goal, cohort and window must be non-blank strings")
    try:
        planned = trial_ids(study["planned"])
        rows = records(study, "attempts")
    except ValueError as exc:
        raise ValueError(f"experience: {exc}") from exc
    if len(rows) != len(planned):
        raise ValueError("experience.attempts must cover every planned id exactly once")

    def empty_ratings():
        return dict(responses=0, frequencies=dict.fromkeys("12345", 0))

    outcomes = {key: dict(count=0, timed=0, total_ms=None, satisfaction=empty_ratings()) for key in _TASK_OUTCOMES}
    satisfaction = empty_ratings()
    fields = {"id", "outcome", "ms", "satisfaction"}
    for i, row in enumerate(rows):
        where = f"experience.attempts[{i}]"
        if row.keys() != fields or row["id"] not in planned:
            raise ValueError(f"{where} needs exactly a planned id, outcome, ms and satisfaction")
        outcome, rating = row["outcome"], row["satisfaction"]
        if outcome not in _TASK_OUTCOMES:
            raise ValueError(f"{where}.outcome must be one of {', '.join(_TASK_OUTCOMES)}")
        if outcome == "unobserved" and (row["ms"] is not None or rating is not None):
            raise ValueError(f"{where} is unobserved; ms and satisfaction must both be null")
        group = outcomes[outcome]
        group["count"] += 1
        if row["ms"] is not None:
            ms = milliseconds(row, "ms", where)
            if type(ms) is not int:
                raise ValueError(f"{where}.ms must be an integer or null")
            group["timed"] += 1
            group["total_ms"] = (group["total_ms"] or 0) + ms
        if rating is not None:
            if type(rating) is not int or not 1 <= rating <= 5:
                raise ValueError(f"{where}.satisfaction must be an integer from 1 to 5 or null")
            level = str(rating)
            for tally in (group["satisfaction"], satisfaction):
                tally["responses"] += 1
                tally["frequencies"][level] += 1
    summary.update(planned=len(planned), outcomes=outcomes, satisfaction=satisfaction)
    return summary


def experience_lines(summary):
    def ratings_text(ratings, assigned):
        responses = ratings["responses"]
        coverage = f"Satisfaction (ratings/assignments): {responses}/{assigned}; {assigned - responses} unrated"
        return coverage, ", ".join(f"{k}: {n}" for k, n in ratings["frequencies"].items())

    planned = summary["planned"]
    yield f"  Experience (descriptive only): {summary['goal']!r}"
    yield f"    Cohort: {summary['cohort']!r}; window: {summary['window']!r}; assigned: {planned}"
    for outcome, group in summary["outcomes"].items():
        count, timed = group["count"], group["timed"]
        detail = f"    {outcome}: {count}/{planned}"
        if not count:
            yield detail
            continue
        elapsed = f"{group['total_ms']} ms" if timed else "n/a"
        yield f"{detail}; total elapsed {elapsed} ({timed}/{count} timed)"
        coverage, frequencies = ratings_text(group["satisfaction"], count)
        yield f"      {coverage}; frequencies: {frequencies}"
    coverage, frequencies = ratings_text(summary["satisfaction"], planned)
    yield f"    {coverage} (1 very dissatisfied to 5 very satisfied)"
    yield f"      Frequencies: {frequencies}"


# -------------------------------------------------------------------- main
def score_layout(layout, profile, *, action_findings=None):
    validate_layout(layout)
    results = {}
    for pid, fn in MEASURES.items():
        if fn is forgiveness and action_findings is not None:
            results[pid] = _check_actions(layout, findings=action_findings)
        else:
            results[pid] = fn(layout, profile)
    return results


def _rule_links():
    inventory = {key: rid for rid, key in INVENTORIES.items()}
    return {
        "contrast": inventory["items"],
        "forgiveness": inventory["actions"],
        "feedback": "; ".join(f"{rid} (requires {' + '.join(sorted(kinds))})"
                              for rid, kinds in TIMING.items()),
        **{series: rid for rid, series in TRIALS.items()},
    }


def main(argv=None):
    from build import catalog

    parser = argparse.ArgumentParser(description=__doc__, epilog=_TARGET_NOTE)
    parser.add_argument("layouts", nargs="+", type=Path)
    parser.add_argument("--profile", default="default")
    parser.add_argument("--json", action="store_true", help="output structured JSON results")
    args = parser.parse_args(argv)
    results = {}
    details = {}
    path = "Catalog"
    try:
        profile, _, principles, evidence, _, _ = catalog(args.profile)
        for path in args.layouts:
            if path.stem in results:
                raise ValueError(f"duplicate layout name {path.stem!r}")
            layout = parse_json(path.read_bytes())
            findings = []
            results[path.stem] = score_layout(layout, profile, action_findings=findings)
            experience = experience_summary(layout)
            if findings or experience:
                details[path.stem] = findings, experience
    except (OSError, ValueError, ArithmeticError, yaml.YAMLError) as exc:
        if args.json:
            print(json.dumps({"error": str(exc), "input": str(path)}, sort_keys=True), file=sys.stderr)
        else:
            print(f"{path}: {exc}", file=sys.stderr)
        return 1

    links = _rule_links()
    if args.json:
        payload = {
            "profile": profile["name"],
            "diagnostic": True,
            "measures": {
                pid: {
                    "name": p["measure"]["name"],
                    "grade": p["measure"]["grade"],
                    "threshold": p["measure"]["threshold"],
                    "rules": links.get(pid),
                    "results": {
                        name: {"score": score, "note": note}
                        for name, result in results.items()
                        for score, note in (result[pid],)
                    },
                }
                for pid, p in principles.items()
                if "measure" in p
            },
            "details": {
                name: {"failed_safeguards": findings, "experience": experience}
                for name, (findings, experience) in details.items()
            },
        }
        print(json.dumps(payload, indent=2, sort_keys=True))
        return 0
    width = max(map(len, results))
    explain = TextWrapper(width=104, initial_indent="  ", subsequent_indent="  ")
    print(f"Profile: {profile['name']}. Shares [0, 1] use supplied observations only. No overall grade or ranking.")
    print("Grades describe measures, not layouts. Target - = no standalone target; n/a = insufficient data.")
    print("Rule links are not verdicts. Limits: views/principles.md. Source IDs: graph/evidence.yaml.")
    print(_TARGET_NOTE)
    for pid, p in principles.items():
        if "measure" not in p:
            continue
        m = p["measure"]
        target = "-" if m["threshold"] is None else _share_text(m["threshold"])
        print(f"\n{p['name']}: {m['name']} [{m['grade']}; target {target}]")
        if pid == "proximity":
            print("  Spacing proxy only: not space-proximity-ratio or a prediction of perceived grouping.")
        else:
            print(f"  Rules: {links[pid]}")
        for name, result in results.items():
            score, note = result[pid]
            print(f"  {name:<{width}}  {_share_text(score):>5}  {note}")
        print(explain.fill(m["formula"]))
        print(explain.fill("Assumes: " + m["assumes"]))
        if "threshold_basis" in m:
            print(f"  {m['threshold_basis']}")
        if m.get("evidence"):
            refs = ", ".join(ref + (" [verify]" if "verify" in evidence[ref] else "") for ref in m["evidence"])
            print(f"  Sources: {refs}")
    for name, (findings, experience) in details.items():
        if findings:
            print(f"\n{name}: failed safeguards")
            for finding in findings:
                for line in action_lines(finding):
                    print(line)
        if experience:
            print(f"\n{name}:")
            for line in experience_lines(experience):
                print(line)
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(errors="backslashreplace")
    sys.exit(main())
