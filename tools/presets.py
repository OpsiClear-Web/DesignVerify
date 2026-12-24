"""Optional measurable utility presets for automated design replacement generation.

These presets are strictly opt-in composition choices for `designverify compose`,
never universal audit rules. Every preset enforces Tier-0/1 safety invariants
(WCAG AA contrast >= 4.5:1, dark-mode ink luminance <= 0.9, zero small red/blue
chromostereopsis pairs) and reports explicit descriptive telemetry.
"""
from __future__ import annotations

from statistics import median

import policy


SCALES: dict[str, float | None] = {
    "preserve": None,
    "minor-third": 1.2,
    "major-third": 1.25,
    "perfect-fourth": 1.333,
    "augmented-fourth": 1.414,
    "golden": 1.618,
}

COMPOSITIONS: tuple[str, ...] = ("flow", "thirds", "golden", "symmetric")

HARMONIES: dict[str, dict[str, str] | None] = {
    "preserve": None,
    "monochrome": {
        "canvas": "#f8fafc",
        "surface": "#ffffff",
        "ink": "#0f172a",
        "muted": "#334155",
        "action_bg": "#1e293b",
        "action_ink": "#e2e8f0",
        "border": "#cbd5e1",
    },
    "complementary": {
        "canvas": "#ffffff",
        "surface": "#fff7ed",
        "ink": "#1e293b",
        "muted": "#475569",
        "action_bg": "#1d4ed8",
        "action_ink": "#ffffff",
        "border": "#9a3412",
    },
    "analogous": {
        "canvas": "#f8fafc",
        "surface": "#eff6ff",
        "ink": "#0f172a",
        "muted": "#334155",
        "action_bg": "#1e40af",
        "action_ink": "#ffffff",
        "border": "#0f766e",
    },
    "triadic": {
        "canvas": "#ffffff",
        "surface": "#f5f3ff",
        "ink": "#1e1b4b",
        "muted": "#374151",
        "action_bg": "#155e75",
        "action_ink": "#ffffff",
        "border": "#92400e",
    },
    "dark-safe": {
        "canvas": "#121212",
        "surface": "#1e1e1e",
        "ink": "#e2e8f0",
        "muted": "#cbd5e1",
        "action_bg": "#93c5fd",
        "action_ink": "#0f172a",
        "border": "#475569",
    },
}

PRESETS: dict[str, dict[str, str | None]] = {
    "editorial-golden": {
        "scale": "golden",
        "composition": "thirds",
        "harmony": "analogous",
        "heading_font": "serif",
        "body_font": "sans",
    },
    "swiss-symmetric": {
        "scale": "major-third",
        "composition": "symmetric",
        "harmony": "monochrome",
        "heading_font": "sans",
        "body_font": "sans",
    },
    "high-contrast-dark": {
        "scale": "perfect-fourth",
        "composition": "flow",
        "harmony": "dark-safe",
        "heading_font": "sans",
        "body_font": "sans",
    },
    "balanced-complementary": {
        "scale": "major-third",
        "composition": "golden",
        "harmony": "complementary",
        "heading_font": "sans",
        "body_font": "sans",
    },
}


def resolve(
    *,
    preset: str | None = None,
    scale: str | None = None,
    composition: str | None = None,
    harmony: str | None = None,
) -> dict | None:
    """Resolve optional preset/override flags, returning None for reference-preserving mode."""
    if preset is None and scale is None and composition is None and harmony is None:
        return None
    if preset is not None and preset not in PRESETS:
        raise ValueError(f"Unknown preset {preset!r}. Valid choices: {', '.join(sorted(PRESETS))}")
    if scale is not None and scale not in SCALES:
        raise ValueError(f"Unknown scale {scale!r}. Valid choices: {', '.join(SCALES)}")
    if composition is not None and composition not in COMPOSITIONS:
        raise ValueError(f"Unknown composition {composition!r}. Valid choices: {', '.join(COMPOSITIONS)}")
    if harmony is not None and harmony not in HARMONIES:
        raise ValueError(f"Unknown harmony {harmony!r}. Valid choices: {', '.join(HARMONIES)}")

    base = dict(PRESETS[preset]) if preset is not None else {
        "scale": "preserve",
        "composition": "flow",
        "harmony": "preserve",
        "heading_font": None,
        "body_font": None,
    }
    if scale is not None:
        base["scale"] = scale
    if composition is not None:
        base["composition"] = composition
    if harmony is not None:
        base["harmony"] = harmony
    base["name"] = preset or "custom"
    return base


def composition_css(mode: str) -> str:
    """Responsive layout CSS for optional composition presets; never overflows narrow viewports."""
    if mode == "flow":
        return ""
    if mode == "thirds":
        return (
            "@media (min-width: 48rem) { "
            ".page .row { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 2fr); align-items: start; } "
            "}"
        )
    if mode == "golden":
        return (
            "@media (min-width: 48rem) { "
            ".page .row { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1.618fr); align-items: start; } "
            "}"
        )
    if mode == "symmetric":
        return ".page main { max-inline-size: 64rem; margin-inline: auto; }\n.page .grid { justify-items: stretch; }"
    raise ValueError(f"Unknown composition {mode!r}")


def _rgb(hex_colour: str) -> tuple[int, int, int]:
    raw = bytes.fromhex(hex_colour.lstrip("#"))
    return raw[0], raw[1], raw[2]


def _is_chromo_pair(fg_hex: str, bg_hex: str, size_px: float) -> bool:
    if size_px >= 18:
        return False
    fr, fg, fb = _rgb(fg_hex)
    br, bg, bb = _rgb(bg_hex)
    sat_red = lambda r, g, b: r >= 200 and g <= 60 and b <= 60
    sat_blue = lambda r, g, b: b >= 200 and r <= 60 and g <= 60
    return (sat_red(fr, fg, fb) and sat_blue(br, bg, bb)) or (sat_blue(fr, fg, fb) and sat_red(br, bg, bb))


def measure_utility(
    nodes: list[dict],
    kinds: list[str],
    sizes: list[float],
    rendered_pairs: list[tuple[str, str, float]],
    spec: dict,
) -> dict:
    """Compute bounded descriptive utility telemetry (never a pass/fail compliance score)."""
    body_sizes = [sizes[i] for i, k in enumerate(kinds) if k == "p"]
    head_sizes = [sizes[i] for i, k in enumerate(kinds) if k in ("h1", "h2", "h3")]
    body_ref = median(body_sizes) if body_sizes else (min(sizes) if sizes else 16.0)
    top_head = max(head_sizes) if head_sizes else body_ref
    scale_ratio_achieved = round(top_head / body_ref, 3) if body_ref > 0 else 1.0

    ratios = [policy.contrast(ink, paper) for ink, paper, _ in rendered_pairs]
    min_contrast = round(min(ratios), 2) if ratios else 0.0

    dark_inks = [
        policy.luminance(ink)
        for ink, paper, _ in rendered_pairs
        if policy.luminance(paper) <= 0.03
    ]
    max_dark_ink = round(max(dark_inks), 3) if dark_inks else None

    chromo_pairs = sum(1 for ink, paper, size_px in rendered_pairs if _is_chromo_pair(ink, paper, size_px))

    # Ungraded descriptive centroid offset in [0, 1] (threshold: null).
    root_x, _, root_w, _ = nodes[0]["box"]
    mid = root_x + root_w / 2
    half = root_w / 2 if root_w > 0 else 1.0
    total_area = 0.0
    weighted_cx = 0.0
    for node in nodes[1:]:
        x, _y, w, h = node["box"]
        area = w * h
        total_area += area
        weighted_cx += area * (x + w / 2)
    centroid_offset = round(min(1.0, abs((weighted_cx / total_area) - mid) / half), 3) if total_area > 0 else 0.0

    safety_ok = (
        min_contrast >= policy.LIMITS["text_ratio"]
        and chromo_pairs == 0
        and (max_dark_ink is None or max_dark_ink <= policy.LIMITS["ink_max"])
    )

    return {
        "preset": spec["name"],
        "scale": spec["scale"],
        "composition": spec["composition"],
        "harmony": spec["harmony"],
        "scale_ratio_target": SCALES[spec["scale"]],
        "scale_ratio_achieved": scale_ratio_achieved,
        "min_contrast_ratio": min_contrast,
        "max_dark_ink_luminance": max_dark_ink,
        "chromostereopsis_pairs": chromo_pairs,
        "horizontal_centroid_offset": centroid_offset,
        "horizontal_centroid_threshold": None,
        "safety_invariants_passed": safety_ok,
    }
