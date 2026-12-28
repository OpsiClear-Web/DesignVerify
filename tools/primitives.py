"""Layer-0 pure IO, JSON/YAML, numeric, statistical, and state-comparison primitives (0 internal imports)."""
from __future__ import annotations

from decimal import Decimal, InvalidOperation
from fractions import Fraction
import json
import math
from pathlib import Path

import yaml


YAML_LIMIT = 1024 * 1024
MEASURE_NAMES = frozenset({"proximity", "contrast", "feedback", "forgiveness", "legibility", "predictability"})
_MISSING = object()
_CONFIRM_DETAILS = ("target", "loss", "control")
_CONFIRM_MODE = {"mode", *_CONFIRM_DETAILS}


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


def milliseconds(row, key, where):
    ms = number(row.get(key), f"{where}.{key}")
    if ms < 0:
        raise ValueError(f"{where}.{key} must not be negative")
    return ms


def profile_number(profile, path):
    node = profile
    for key in path.split("."):
        if not isinstance(node, dict) or key not in node:
            return None
        node = node[key]
    return number(node, path, positive=True)


def px_deg(profile):
    """Visual angle of one CSS px at the profile's viewing distance, in degrees."""
    density = profile_number(profile, "viewing.css_px_per_inch")
    distance = profile_number(profile, "viewing.distance_cm")
    if density is None or distance is None:
        return None
    return math.degrees(2 * math.atan((2.54 / density) / (2 * distance)))


def wilson(k, n, z=1.96):
    p = k / n
    centre = (p + z * z / (2 * n)) / (1 + z * z / n)
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return max(0.0, centre - half), min(1.0, centre + half)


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
