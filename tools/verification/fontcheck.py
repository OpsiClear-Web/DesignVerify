"""Verify the profile's static TrueType faces against the shipped bytes at release."""
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from struct import error as StructError
from zlib import error as ZlibError

from fontTools.ttLib import TTFont, TTLibError
from fontTools.ttLib.tables._g_l_y_f import flagOnCurve


def _stroke(glyf, name):
    # getCoordinates expands components (e.g. the dot and stem of i).
    points, ends, flags = glyf[name].getCoordinates(glyf)
    cuts = []
    start = 0
    for end in ends:
        previous = end  # include the closing edge
        for index in range(start, end + 1):
            x0, y0 = points[previous]
            x1, y1 = points[index]
            if min(y0, y1) <= 256 < max(y0, y1):
                # A control polygon is not an outline. Require straight upright
                # edges at the sample instead of estimating curved/oblique cuts.
                if x0 != x1 or not (flags[previous] & flags[index] & flagOnCurve):
                    raise ValueError(f"{name}: nonvertical or curved edge at y=256")
                cuts.append(x0)
            previous = index
        start = end + 1
    if not cuts or len(cuts) % 2:
        raise ValueError(f"{name}: no measurable vertical strokes at y=256")
    cuts.sort()
    return min(cuts[i + 1] - cuts[i] for i in range(0, len(cuts), 2))


def _measure(data, weight):
    with TTFont(BytesIO(data), lazy=True) as font:
        metrics = font["OS/2"]
        if "fvar" in font or metrics.usWeightClass != weight:
            raise ValueError(f"expected a static face of weight {weight}")
        em = font["head"].unitsPerEm
        glyf, cmap = font["glyf"], font.getBestCmap()
        stem = min(_stroke(glyf, cmap[ord(c)]) for c in "Hil")
        return {"x_height": metrics.sxHeight / em, "cap_height": metrics.sCapHeight / em,
                "ascent": metrics.sTypoAscender / em, "descent": -metrics.sTypoDescender / em,
                "stem": stem / em}


def _record(parent, key):
    value = parent.get(key) if isinstance(parent, dict) else None
    if not isinstance(value, dict) or not value:
        raise ValueError(f"expected a nonempty font input record at {key!r}")
    return value


def _verify_asset(directory, asset, weight, face):
    name = asset.get("file")
    if not isinstance(name, str) or not name.strip() or any(c in name for c in "/\\:\x00"):
        raise ValueError(f"expected a font filename for weight {weight}")
    path = directory / name
    try:
        if path.is_symlink() or not path.is_file():
            raise ValueError("expected a regular file in the shipped font directory")
        data = path.read_bytes()
        if sha256(data).hexdigest() != asset.get("sha256"):
            raise ValueError("SHA-256 mismatch")
        measured = _measure(data, weight)
    # Malformed tables can fail during lazy decoding, outside TTLibError.
    except (OSError, TTLibError, ValueError, StructError, ZlibError, EOFError, LookupError,
            TypeError, AttributeError, AssertionError, ArithmeticError, RecursionError) as exc:
        raise ValueError(f"{name}: {exc}") from exc
    for key, actual in measured.items():
        expected = face["stem"][weight] if key == "stem" else face.get(key)
        if type(expected) not in (int, float) or actual <= 0 or expected != actual:
            raise ValueError(f"{name}: measured {key} {actual}, profile has {expected!r}")


def verify_fonts(profile, directory: Path):
    """Reject missing coverage, changed files and stale metrics for either family."""
    fonts = _record(profile, "fonts")
    roles = _record(profile, "type_roles")
    for family in ("sans", "mono"):
        face = _record(fonts, family)
        assets, stems = _record(face, "assets"), _record(face, "stem")
        if assets.keys() != stems.keys() or any(
            type(w) is not int or not 1 <= w <= 1000 for table in (assets, stems) for w in table
        ):
            raise ValueError(f"{family}: assets and stems must cover the same CSS weights")
        if family == "sans":
            for role in roles:
                weight = _record(roles, role).get("weight")
                if type(weight) is not int or weight not in assets:
                    raise ValueError(f"{role}: no sans asset for weight {weight!r}")
        for weight in assets:
            _verify_asset(directory, _record(assets, weight), weight, face)
