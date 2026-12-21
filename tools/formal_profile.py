"""Closed Lean inputs for profile calculations, not additional acceptance criteria."""
from fractions import Fraction
from itertools import pairwise


def _ids(values, ids):
    return [ids.setdefault(value, len(ids)) for value in values]


def _weights(face, requested):
    from formal_cases import _bool

    # Project only declared key domains. Missing optional tables supply no keys;
    # CSS validity, asset bytes and metrics remain the release font check's job.
    def keys(field):
        table = face.get(field)
        return [(type(w), w) for w in table] if isinstance(table, dict) else []

    used = [(type(w), w) for w in requested]
    assets, stems = keys("assets"), keys("stem")
    available = set(assets)
    ok = bool(available) and available == set(stems) and available.issuperset(used)
    ids = {}
    return f"weightDomain {_ids(used, ids)} {_ids(assets, ids)} {_ids(stems, ids)}", _bool(ok)


def cases(profile):
    import build
    import policy
    from formal_cases import _bool, _rat, _rational, _term

    def numbers(values):
        return "[" + ", ".join(map(_rat, values)) + "]"

    limits = policy.LIMITS
    roles = build.need(profile, "type_roles", build.mapping)
    sans = build.need(profile, "fonts.sans", build.mapping)
    mono = build.need(profile, "fonts.mono", build.mapping)
    px_deg = build.px_deg(profile)
    for caps, metric in ((False, "x_height"), (True, "cap_height")):
        status, _ = build.size_floor(profile, caps)
        sizes = (r["size"] for name, r in roles.items() if (r.get("case") == "upper" if caps else name == "body"))
        floor = _term("angularFloor", limits["angle_deg"], Fraction(px_deg), sans[metric])
        yield f"{floor} {numbers(sizes)}", _bool(status == "PASS")

    lo, hi = limits["roles_min"], limits["roles_max"]
    status, _ = build.role_count(profile)
    yield f"{_term('roleCountOK', lo, hi)} {_ids(roles, {})}", _bool(status == "PASS")

    status, _ = build.stem_floor(profile)
    stems = ", ".join(f"({_rat(r['size'])}, {_rat(sans['stem'][r['weight']])})" for r in roles.values())
    stem = _term("stemFloor", limits["stem_px"], profile["display"]["dpr_min"])
    yield f"{stem} [{stems}]", _bool(status == "PASS")
    yield _weights(sans, (r["weight"] for r in roles.values()))
    yield _weights(mono, ())  # The profile does not assign mono weights to type roles.

    # Compute exact values rather than parsing the rounded REVIEW descriptions.
    x, m = _rational(sans["x_height"]), _rational(build.need(mono, "x_height"))
    cap, ascent, descent = (_rational(build.need(sans, key)) for key in ("cap_height", "ascent", "descent"))
    factor = x / m
    offset = (cap - ascent + descent) / 2
    floors = build.zoom_floors(profile)
    slots = numbers(profile["zoom"]["slots"])
    for name, role in roles.items():
        size = _rational(role["size"])
        yield _term("inlineMono", size, x, m), _rat(size * factor)
        yield _term("capOffset", size, cap, ascent, descent), _rat(size * offset)
        slot = floors[name]
        yield f"firstAdequate {_rat(size)} {slots}", "none" if slot is None else f"some {_rat(slot)}"

    status, _ = build.polarity(profile)
    ink = Fraction(policy.luminance(profile["color"]["dark"]["ink"]))
    band = _rat(limits["ink_min"]), _rat(limits["ink_max"])
    yield f"withinBounds ({band[0]}, {band[1]}) {_rat(ink)}", _bool(status == "PASS")
    for theme in ("dark", "light"):
        surfaces = build.palette(profile, theme)["surfaces"]
        levels = (Fraction(policy.luminance(surfaces[key])) for key in build.SURFACE_LEVELS)
        for a, b in pairwise(levels):
            yield _term("axisGap", a, b), _rat(abs(a - b))

    status, _ = build.card_height(profile)
    cards = ", ".join(map(numbers, profile["card"]["anatomy"].values()))
    yield f"cardGrid {_rat(profile['grid']['unit'])} [{cards}]", _bool(status == "PASS")

    status, _ = build.z_order(profile)
    ids = {}
    required = _ids(build.Z_ORDER, ids)
    yield f"layerOrderOK {required} {_ids(profile['depth']['z_order'], ids)}", _bool(status == "PASS")

    status, _ = build.shortcuts(profile)
    keys = map(build.shortcut_key, profile["shortcuts"].values())
    yield f"distinctKeys {_ids(keys, {})}", _bool(status == "REVIEW")
