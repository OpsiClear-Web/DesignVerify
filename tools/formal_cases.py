"""Finite Python/Lean agreement checks, not proofs of Python, perception or submitted evidence."""
from datetime import date
from fractions import Fraction
from itertools import chain, combinations, product

import build
import layout_metrics
import measure
import policy
from decisions import _CONTEXT, _STYLES, context_from, select


# Bind the model to adopted rules, not to an arbitrary catalog of the same size.
_BINDINGS = {
    "space-grid": ("must", "auto", None),
    "space-no-overlap": ("must", "auto", None),
    "type-box-height": ("must", "auto", None),
    "color-contrast": ("must", "auto", None),
    "shape-anchor-inset": ("should", "auto", "graph"),
    "state-undo-over-confirm": ("must", "review", None),
    "time-command-speed": ("should", "auto", None),
    "state-keyboard": ("must", "review", None),
    "state-focus-visible": ("must", "visual", None),
    "type-stem-floor": ("must", "auto", None),
    "space-soft-keyboard": ("must", "visual", None),
    "space-zones": ("should", "review", "platform:desktop"),
    "type-families": ("must", "review", "style:utility"),
    "type-mono-scale": ("should", "auto", "style:utility"),
    "type-role-count": ("should", "review", "style:utility"),
    "type-card-tiers": ("should", "review", "style:utility"),
    "color-accent-budget": ("should", "visual", "style:utility"),
}


def _bool(value):
    return "true" if value else "false"


def _partition(rules, decisions):
    ids = sorted(rid for rid, rule in rules.items() if build.adopted(rule))
    if not ids or not decisions:
        raise ValueError("expected a nonempty catalog and decision partition")
    keys = {rid: n for n, rid in enumerate(ids)}
    owned = []
    for row in decisions:
        refs = row.get("rules") if isinstance(row, dict) else None
        if not isinstance(refs, list) or not refs:
            raise ValueError("expected a nonempty list of adopted decision rules")
        if len(owned) + len(refs) > len(ids):
            raise ValueError("more decision references than adopted rules")
        for rid in refs:
            if not build.text(rid) or rid not in keys:
                raise ValueError("unknown or unadopted decision rule")
            owned.append(keys[rid])
    # The graph loader requires a partition. Independently check all references
    # in Lean, before the selector dictionary can hide duplicate owners.
    owned.sort()
    yield f"partitionOK {list(keys.values())} {owned}", "true"


def _selection(rules, decisions):
    def scopes(rows):
        return {rid: d.get("when") for d in rows for rid in d["rules"]}

    owners = scopes(decisions)
    for rid, binding in _BINDINGS.items():
        rule = rules.get(rid, {})
        if (not build.adopted(rule) or rid not in owners
                or (rule.get("level"), rule.get("check"), owners[rid]) != binding):
            raise ValueError(f"{rid}: expected adopted (level, check, scope) {binding}")

    # Only the closed selector vocabulary supplies Lean literals, never authored text.
    platforms = _CONTEXT["platform"]
    terms = {None: ".universal"}
    for field, names in (("platform", platforms), ("style", _STYLES)):
        for name in names:
            terms[f"{field}:{name}"] = f'(.{field} "{name}")'
    for platform, style in product(platforms, (None, *_STYLES)):
        context = dict(platform=platform, product="reader", density="regular", audience="general",
                       input=["keyboard"], theme="light")
        if style is not None:
            context["style"] = style
        selected = select(context_from({"context": context}, decisions), decisions)
        if scopes(selected) != owners:
            raise ValueError("selection changed the rule partition or selectors")
        option = "none" if style is None else f'(some "{style}")'
        for row in selected:
            when = row.get("when")
            if when is not None and ":" not in when:  # Feature and input selectors aren't modeled.
                continue
            if when not in terms or row["status"] not in ("active", "conditional", "outside"):
                raise ValueError("unmodeled platform/style selection")
            yield f'selectScope {terms[when]} "{platform}" {option}', "." + row["status"]


def _policy(rules):
    import release

    today = date(2026, 1, 1)
    approval = dict(reason="documented deviation", reviewer="reviewer", expires=today.isoformat())
    inventory = {"case": {"expected": dict(items={}, actions={}, events={})}}
    for rid in ("space-grid", "shape-anchor-inset"):
        level = rules[rid]["level"]
        for status, issue in (("FAIL", True), ("UNKNOWN", True), ("PASS", False), ("REVIEW", False)):
            yield f"blocksBrief .{level} {_bool(issue)}", _bool(policy.blocks_brief(level, status))

        key = "case", rid
        catalog = {rid: dict(level=level, method=rules[rid]["check"])}
        base = dict(exclude={}, exceptions={}, studies={}, outcomes={}, assertions={rid: {"met": True}})
        for requested in (False, True):
            spec = dict(base, exceptions={rid: approval}) if requested else base
            try:
                applicable = release.applicability({"case": spec}, inventory, catalog, today)
            except ValueError as exc:
                if not (requested and level == "must" and "cannot waive a must" in str(exc)):
                    raise
                # The guard rejected this request. Compare both Lean flags to the
                # validated unwaived must; never hand assess a forged approval.
                spec = base
            else:
                if key not in applicable or (requested and level == "must"):
                    raise ValueError(f"{rid}: obligation dropped or must exception accepted")
            for evidence, reviewer, passed in (
                ("missing", None, None), ("invalid", "PASS", None), ("invalid", "FAIL", None),
                ("passed", "PASS", True), ("failed", "PASS", False),
                ("failed", "FAIL", True), ("failed", "FAIL", False),
            ):
                row = None if reviewer is None else {"result": reviewer}
                verdict = None if passed is None else {"score": None}
                errors = []
                status = release.assess(key, spec, row, passed, verdict, errors)
                ok = status in ("PASS", "EXCEPTION") and not errors
                yield f"sufficient .{level} .{evidence} {_bool(requested)}", _bool(ok)


def _rational(value):
    # Use round-tripping decimals for profile numbers; never approximate a
    # denominator to fit the kernel input bound.
    if not isinstance(value, Fraction):
        value = Fraction(str(measure.number(value, "formal input")))
    if max(value.numerator.bit_length(), value.denominator.bit_length()) > 128:
        raise ValueError("formal input exceeds 128-bit rational components")
    return value


def _rat(value):
    n, d = _rational(value).as_integer_ratio()
    return str(n) if d == 1 and n >= 0 else f"({n} / {d})"


def _term(name, *values):
    return name + " " + " ".join(map(_rat, values))


def _grid(unit, scale):
    # Isolate device integrality from token alignment. For fractional units,
    # absorb the unit denominator into the reduced scale passed to onGrid.
    step, scale = _rational(unit), _rational(scale)
    factor = _rational(scale / step.denominator)
    ok = build.whole_device_step(step, scale)
    return f"onGrid {step.numerator} {factor.numerator} {factor.denominator}", _bool(ok)


def case_grids(profiles):
    """Project the checked device factors, not just the profile's supported scales."""
    return _examples(_grid(build.need(p, "grid.unit"), scale)
                     for p in profiles.values() for scale in build.grid_factors(p))


def _band(fg, lo, hi):
    # Closest background, including an interior match. Preserve the exact
    # binary luminances returned by policy, not their displayed precision.
    nearest = min(hi, max(lo, fg))
    ok = (0 <= fg <= 1 and 0 <= lo <= hi <= 1
          and policy.luminance_ratio(fg, nearest) >= policy.LIMITS["text_ratio"])
    return _term("contrastBand", Fraction(fg), Fraction(lo), Fraction(hi)), _bool(ok)


def _inside(width, height, rect):
    width, height = _rational(width), _rational(height)
    rect = tuple(map(_rational, rect))
    ok = measure.Box(0, 0, width, height).contains(measure.Box.from_rect(*rect))
    return _term("insideBox", width, height, *rect), _bool(ok)


def _peers(a, b):
    a, b = tuple(map(_rational, a)), tuple(map(_rational, b))
    result = layout_metrics._overlap("pair", (measure.Box.from_rect(*a), measure.Box.from_rect(*b)))
    if result["intersections"] is not None:  # Nested pairs are excluded, not disjoint.
        yield _term("peerOverlap", *a, *b), _bool(result["intersections"])


def _profile(profile):
    unit = build.need(profile, "grid.unit")
    for scale in build.grid_factors(profile):
        yield _grid(unit, scale)

    for theme in ("dark", "light"):
        palette = build.palette(profile, theme)
        fg = policy.luminance(palette["ink"])
        for surface in palette["surfaces"].values():
            bg = policy.luminance(surface)
            yield _band(fg, bg, bg)  # Discrete surfaces do not declare a gradient.

    # Probe the exact minimum and the box obtained by omitting descent.
    # Neither establishes actual glyph clearance or assigns a face to a role.
    lo = _rational(build.need(profile, "spacing.inner_pad", build.interval)[0])
    sizes = sorted({_rational(role["size"]) for _, role in build.type_roles(profile)})
    for family in ("sans", "mono"):
        face = build.need(profile, f"fonts.{family}", build.mapping)
        if family == "mono" and "ascent" not in face and "descent" not in face:
            continue  # A mono x-height alone cannot supply a line box.
        ascent, descent = (_rational(build.need(face, key)) for key in ("ascent", "descent"))
        for size in sizes:
            short = size * ascent + 2 * lo
            yield _term("fitsLine", size, ascent, descent, lo, short + size * descent), "true"
            yield _term("fitsLine", size, ascent, descent, lo, short), "false"

    # A single grid square: coincident, touching, crossing and nested.
    step = _rational(unit)
    square = (0, 0, step, step)
    for rect in (square, (step, 0, step, step), (step / 2, 0, step, step), (0, 0, step / 2, step / 2)):
        yield _inside(step, step, rect)
        yield from _peers(square, rect)


def _quantities():
    # Dyadic sample shares are exact in Python. No observations is not a zero score.
    on_time = dict(kind="command", outcome="completed", ms=policy.LIMITS["command_ms"])
    misses = (dict(on_time, ms=on_time["ms"] + 1), dict(on_time, outcome="failed", ms=50),
              dict(on_time, outcome="unfinished"))
    for total in (0, 1, 2, 4):
        for hits in range(total + 1):
            events = [on_time if i < hits else misses[(i - hits) % len(misses)] for i in range(total)]
            score, _ = measure.feedback({"events": events}, {})
            value = "none"
            if score is not None:
                n, d = score.as_integer_ratio()
                value = f"some ({n} / {d})"
            yield f"share {hits} {total}", value

    # Normalized luminances only. The last pairs straddle and include 4.5:1.
    for a, b, d in ((0, 1, 1), (1, 1, 1), (0, 179, 1024), (0, 180, 1024),
                    (187, 1024, 1024), (188, 1024, 1024), (3999, 500, 10000),
                    (4000, 500, 10000), (4001, 500, 10000), (500, 4000, 10000)):
        ok = policy.luminance_ratio(a / d, b / d) >= policy.LIMITS["text_ratio"]
        yield f"contrastAA ({a} / {d}) ({b} / {d})", _bool(ok)

    # Both endpoints pass for 23/128, but the continuous band contains the ink.
    for fg, lo, hi in ((0, 1/4, 1), (1, 0, 1/8), (23/128, 0, 1), (0, 1, 0),
                       (-1, 0, 1), (1, -1, 0), (0, 1, 2)):
        yield _band(fg, lo, hi)

    for unit, scale in chain(product((1, 2, 4), (1, 1.5, 1.25)), ((0.8, 1.25), (1.2, 1.6666666666666667))):
        yield _grid(unit, scale)


def _undo():
    # The theorem covers atomic endpoints, not approval, history or resolution.
    states = (measure._MISSING, None, 1)
    for b, a, c in product(range(len(states)), repeat=3):
        choice = measure._undo_field(states[b], states[a], states[c])
        result = "none" if choice is None else f"some {states.index(choice[0])}"
        yield f"undoField ({b} : Nat) {a} {c}", result


def _examples(observations):
    """Check every observed result, emitting each distinct Lean input once."""
    seen = {}
    for term, result in observations:
        if term in seen:
            if seen[term] != result:
                raise ValueError(f"inconsistent Python results for {term}")
            continue
        seen[term] = result
        # Rat operations need kernel transparency. Native evaluation would add a trusted axiom.
        yield f"example : {term} = {result} := by decide +kernel"


def cases(rules, decisions, profile):
    import formal_profile
    import formal_target

    return _examples(chain(_partition(rules, decisions), _selection(rules, decisions),
                           _policy(rules), _profile(profile), formal_target.cases(profile),
                           formal_profile.cases(profile), _quantities(), _undo()))


def layout_cases(layout):
    """Optional diagnostic parity on a supplied layout, never a release input."""
    measure.validate_layout(layout)
    layout_metrics.summarize(layout, None, ())  # Validate peer declarations and extents.
    return _examples(layout_observations(layout))


def layout_observations(layout):
    """Project geometry after item and peer validation, including in design --verify."""
    view = layout.get("viewport")
    peers = layout.get("peers", [])
    boxes = {}
    for item in layout.get("items", []):
        rect = item["x"], item["y"], item["w"], item["h"]
        if peers and "id" in item:
            boxes[item["id"]] = rect
        if view:
            yield _inside(view["w"], view["h"], rect)
    for peer in peers:
        for a, b in combinations(peer["items"], 2):
            yield from _peers(boxes[a], boxes[b])
