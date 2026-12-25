"""Criteria shared by graph text, profile checks, briefs and measurements."""
import re

from primitives import number


LIMITS = {
    "angle_deg": 0.2,
    "step": 1.125,
    "stem_px": 1,
    "roles_min": 5,
    "roles_max": 7,
    "zoom_min": 1.2,
    "zoom_max": 1.3,
    "text_ratio": 4.5,
    "ui_ratio": 3,
    "large_pt": 18,
    "bold_pt": 14,
    "bold_weight": 700,
    "ink_min": 0.7,
    "ink_max": 0.9,
    "gap_ratio": 1.5,
    "pointer_px": 24,
    "touch_px": 44,
    "lag_ms": 50,
    "command_ms": 400,
    "card_tiers": 3,
    "accent_limit": 2,
    "dense_things": 80,
    "flash_count": 3,
    "flash_area_sr": 0.006,
    "extend_s": 20,
    "extensions": 10,
}


PROFILE_ISSUES = ("FAIL", "UNKNOWN")


def blocks_brief(level, status):
    return level == "must" and status in PROFILE_ISSUES


def target_minimum(targets, *, touch):
    """All pointers meet the pointer floors; touch adds, never replaces, its own."""
    if type(touch) is not bool:
        raise ValueError("touch must be a boolean")
    minimum = LIMITS["pointer_px"]
    if touch:
        minimum = max(minimum, LIMITS["touch_px"])
    if targets is None:
        return minimum
    if not isinstance(targets, dict):
        raise ValueError("targets must be a mapping")

    for key in (("pointer_min", "touch_min") if touch else ("pointer_min",)):
        if key in targets:
            minimum = max(minimum, number(targets[key], f"targets.{key}", positive=True))
    return minimum


def render(template):
    """Only named limits are allowed, not arbitrary Python format expressions."""
    def replace(match):
        key = match[1]
        if key not in LIMITS:
            raise ValueError(f"invalid policy placeholder {match[0]!r}")
        return f"{LIMITS[key]:g}"

    return re.sub(r"\{(\w+)(?::g)?\}|[{}]", replace, template)


def colour(value):
    return isinstance(value, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", value) is not None


def _linear(channel):
    c = channel / 255
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def luminance(hex_colour):
    """Relative luminance of opaque #RRGGBB or unrounded sRGB channels in [0, 255]."""
    if colour(hex_colour):
        r, g, b = bytes.fromhex(hex_colour[1:])
    elif (isinstance(hex_colour, (tuple, list)) and len(hex_colour) == 3
          and all(type(c) in (int, float) and 0 <= c <= 255 for c in hex_colour)):
        r, g, b = hex_colour
    else:
        raise ValueError("expected #RRGGBB or three sRGB channels in [0, 255]")
    return 0.2126 * _linear(r) + 0.7152 * _linear(g) + 0.0722 * _linear(b)


def luminance_ratio(a, b):
    return (max(a, b) + 0.05) / (min(a, b) + 0.05)


def contrast(a, b):
    return luminance_ratio(luminance(a), luminance(b))
