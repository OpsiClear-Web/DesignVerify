"""Reviewed and mechanical autofix previews verified by re-measurement.

Applies minimal CSS/DOM patches targeting measured DesignVerify faults, executes them in
DesignVerify's isolated Chromium world (never enabling third-party page scripts), guards
against new failures, overlap and measurement loss, and re-runs
pagecheck across multiple passes to report real Before -> After deltas. Previews are
advisory fixes, never aesthetic redesigns or certifications.
"""
from __future__ import annotations

from collections import Counter
from collections.abc import Iterable
import json
import re
from typing import Any

import pagecheck
import reviewed_changes


_NODE_SUFFIX = re.compile(r"\s+\[childNodes\[\d+\]\]$")
_POSITIONAL = re.compile(r"html(?: > :nth-child\(\d+\))+")
_HEX_RE = re.compile(r"^#([0-9a-fA-F]{6}|[0-9a-fA-F]{8})$")
_STUB_JS_PATTERN = (
    r"/\blorem\s+ipsum\s+dolor\b|\{\{\s*[a-zA-Z_][\w.-]*\s*\}\}|"
    r"\[(?:insert|your\s+(?:company|product|name|text|title|metric)|placeholder|todo|tbd)\b[^\]]*\]|"
    r"\[object\s+Object\]|\b(?:TODO|FIXME)\s*:/gi"
)


def _base_selector(where: str | None) -> str:
    if not where:
        return ""
    cleaned = _NODE_SUFFIX.sub("", str(where)).strip()
    if cleaned in ("document", "") or "viewport" in cleaned or " " in cleaned.replace(" > ", ""):
        return ""
    return cleaned if cleaned.startswith("html") else ""


def _parse_hex(value: str) -> tuple[int, int, int, float] | None:
    m = _HEX_RE.match(value.strip())
    if not m:
        return None
    hx = m.group(1)
    r = int(hx[0:2], 16)
    g = int(hx[2:4], 16)
    b = int(hx[4:6], 16)
    a = int(hx[6:8], 16) / 255.0 if len(hx) == 8 else 1.0
    return (r, g, b, a)


def _composite(fg: tuple[float, float, float, float], bg: tuple[float, float, float]) -> tuple[float, float, float]:
    a = fg[3]
    return (
        bg[0] + (fg[0] - bg[0]) * a,
        bg[1] + (fg[1] - bg[1]) * a,
        bg[2] + (fg[2] - bg[2]) * a,
    )


def composite_background(layers: list[str] | str | None) -> tuple[float, float, float] | None:
    if not layers:
        return None
    seq = [layers] if isinstance(layers, str) else list(layers)
    back: tuple[float, float, float] = (255.0, 255.0, 255.0)
    parsed_any = False
    for entry in seq:
        rgba = _parse_hex(str(entry))
        if rgba is None:
            continue
        parsed_any = True
        back = _composite(rgba, back)
    return back if parsed_any else None


def _linear_channel(v: float) -> float:
    c = max(0.0, min(1.0, v / 255.0))
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def relative_luminance(rgb: tuple[float, float, float]) -> float:
    return (
        0.2126 * _linear_channel(rgb[0])
        + 0.7152 * _linear_channel(rgb[1])
        + 0.0722 * _linear_channel(rgb[2])
    )


def protan_luminance(rgb: tuple[float, float, float]) -> float:
    """Viénot et al. (1999) protanopia luminance projection in linear sRGB."""
    return (
        0.0561 * _linear_channel(rgb[0])
        + 0.8717 * _linear_channel(rgb[1])
        + 0.0722 * _linear_channel(rgb[2])
    )


def contrast_ratio(fg_rgb: tuple[float, float, float], bg_rgb: tuple[float, float, float]) -> float:
    l1 = relative_luminance(fg_rgb)
    l2 = relative_luminance(bg_rgb)
    return (max(l1, l2) + 0.05) / (min(l1, l2) + 0.05)


def protan_contrast_ratio(fg_rgb: tuple[float, float, float], bg_rgb: tuple[float, float, float]) -> float:
    l1 = protan_luminance(fg_rgb)
    l2 = protan_luminance(bg_rgb)
    return (max(l1, l2) + 0.05) / (min(l1, l2) + 0.05)


def solve_contrast_color(
    fg_hex: str,
    bg_layers: list[str] | str | None,
    target_ratio: float = 4.5,
    *,
    margin: float = 0.25,
) -> str | None:
    """Blend fg_hex minimally toward black or white so WCAG ratio meets target_ratio + margin."""
    fg_rgba = _parse_hex(fg_hex)
    bg_rgb = composite_background(bg_layers)
    if fg_rgba is None or bg_rgb is None:
        return None
    fg_rgb = _composite(fg_rgba, bg_rgb)
    goal = float(target_ratio) + float(margin)
    if contrast_ratio(fg_rgb, bg_rgb) >= target_ratio:
        return None

    bg_lum = relative_luminance(bg_rgb)
    anchor = (0.0, 0.0, 0.0) if bg_lum >= 0.18 else (255.0, 255.0, 255.0)
    if contrast_ratio(anchor, bg_rgb) < goal:
        alt = (255.0, 255.0, 255.0) if anchor == (0.0, 0.0, 0.0) else (0.0, 0.0, 0.0)
        if contrast_ratio(alt, bg_rgb) > contrast_ratio(anchor, bg_rgb):
            anchor = alt

    lo, hi = 0.0, 1.0
    best = anchor
    for _ in range(24):
        mid = (lo + hi) / 2.0
        cand = tuple(fg_rgb[i] + (anchor[i] - fg_rgb[i]) * mid for i in range(3))
        if contrast_ratio(cand, bg_rgb) >= goal:
            best = cand
            hi = mid
        else:
            lo = mid

    r, g, b = (max(0, min(255, int(round(c)))) for c in best)
    step = -1 if anchor == (0.0, 0.0, 0.0) else 1
    while contrast_ratio((r, g, b), bg_rgb) < target_ratio:
        nr, ng, nb = (max(0, min(255, c + step)) for c in (r, g, b))
        if (nr, ng, nb) == (r, g, b):
            break
        r, g, b = nr, ng, nb
    return f"#{r:02x}{g:02x}{b:02x}"


def solve_protan_contrast_color(
    fg_hex: str,
    bg_layers: list[str] | str | None,
    target_ratio: float = 4.5,
    *,
    margin: float = 0.25,
) -> str | None:
    """Blend fg_hex minimally toward black or white so BOTH sRGB and protanopia contrast clear target_ratio."""
    fg_rgba = _parse_hex(fg_hex)
    bg_rgb = composite_background(bg_layers)
    if fg_rgba is None or bg_rgb is None:
        return None
    fg_rgb = _composite(fg_rgba, bg_rgb)
    goal = float(target_ratio) + float(margin)
    if contrast_ratio(fg_rgb, bg_rgb) >= target_ratio and protan_contrast_ratio(fg_rgb, bg_rgb) >= target_ratio:
        return None

    def ok(rgb: tuple[float, float, float], thr: float) -> bool:
        return contrast_ratio(rgb, bg_rgb) >= thr and protan_contrast_ratio(rgb, bg_rgb) >= thr

    bg_lum = relative_luminance(bg_rgb)
    primary = (0.0, 0.0, 0.0) if bg_lum >= 0.18 else (255.0, 255.0, 255.0)
    alt = (255.0, 255.0, 255.0) if primary == (0.0, 0.0, 0.0) else (0.0, 0.0, 0.0)
    anchor = primary if ok(primary, goal) else (alt if ok(alt, goal) else (
        alt if min(contrast_ratio(alt, bg_rgb), protan_contrast_ratio(alt, bg_rgb))
        > min(contrast_ratio(primary, bg_rgb), protan_contrast_ratio(primary, bg_rgb))
        else primary
    ))

    lo, hi = 0.0, 1.0
    best = anchor
    for _ in range(24):
        mid = (lo + hi) / 2.0
        cand = tuple(fg_rgb[i] + (anchor[i] - fg_rgb[i]) * mid for i in range(3))
        if ok(cand, goal):
            best = cand
            hi = mid
        else:
            lo = mid

    r, g, b = (max(0, min(255, int(round(c)))) for c in best)
    step = -1 if anchor == (0.0, 0.0, 0.0) else 1
    while not ok((r, g, b), target_ratio):
        nr, ng, nb = (max(0, min(255, c + step)) for c in (r, g, b))
        if (nr, ng, nb) == (r, g, b):
            break
        r, g, b = nr, ng, nb
    return f"#{r:02x}{g:02x}{b:02x}"


def solve_protan_pair(
    fg_hex: str,
    bg_layers: list[str] | str | None,
    target_ratio: float = 4.5,
    *,
    margin: float = 0.25,
) -> tuple[str | None, str | None]:
    """Return (fixed_fg, fixed_bg) clearing both sRGB and protanopia contrast >= target_ratio."""
    bg_rgb = composite_background(bg_layers)
    fg_rgba = _parse_hex(fg_hex)
    if bg_rgb is None or fg_rgba is None:
        return (None, None)
    fg_rgb = _composite(fg_rgba, bg_rgb)
    if contrast_ratio(fg_rgb, bg_rgb) >= target_ratio and protan_contrast_ratio(fg_rgb, bg_rgb) >= target_ratio:
        return (None, None)

    fixed_fg = solve_protan_contrast_color(fg_hex, bg_layers, target_ratio, margin=margin)
    if fixed_fg:
        fp = _parse_hex(fixed_fg)
        if fp is not None:
            frgb = fp[:3]
            if contrast_ratio(frgb, bg_rgb) >= target_ratio and protan_contrast_ratio(frgb, bg_rgb) >= target_ratio:
                return (fixed_fg, None)

    # No foreground color alone satisfies both sRGB and protanopia; minimally adjust bg too.
    fg_lum = relative_luminance(fg_rgb)
    if fg_lum <= 0.05:
        anchor_fg = fg_rgb
        bg_anchor = (255.0, 255.0, 255.0)
    elif fg_lum >= 0.90:
        anchor_fg = fg_rgb
        bg_anchor = (0.0, 0.0, 0.0)
    elif relative_luminance(bg_rgb) >= 0.18:
        anchor_fg = (0.0, 0.0, 0.0)
        bg_anchor = (255.0, 255.0, 255.0)
    else:
        anchor_fg = (255.0, 255.0, 255.0)
        bg_anchor = (0.0, 0.0, 0.0)

    goal = float(target_ratio) + float(margin)

    def ok_bg(rgb: tuple[float, float, float], thr: float) -> bool:
        return contrast_ratio(anchor_fg, rgb) >= thr and protan_contrast_ratio(anchor_fg, rgb) >= thr

    lo, hi = 0.0, 1.0
    best = bg_anchor
    for _ in range(24):
        mid = (lo + hi) / 2.0
        cand = tuple(bg_rgb[i] + (bg_anchor[i] - bg_rgb[i]) * mid for i in range(3))
        if ok_bg(cand, goal):
            best = cand
            hi = mid
        else:
            lo = mid

    br, bg_g, bb = (max(0, min(255, int(round(c)))) for c in best)
    step = 1 if bg_anchor == (255.0, 255.0, 255.0) else -1
    while not ok_bg((br, bg_g, bb), target_ratio):
        nr, ng, nb = (max(0, min(255, c + step)) for c in (br, bg_g, bb))
        if (nr, ng, nb) == (br, bg_g, bb):
            break
        br, bg_g, bb = nr, ng, nb

    fg_out = f"#{int(round(anchor_fg[0])):02x}{int(round(anchor_fg[1])):02x}{int(round(anchor_fg[2])):02x}"
    bg_out = f"#{br:02x}{bg_g:02x}{bb:02x}"
    return (fg_out, bg_out)


def _places_for(row: dict[str, Any]) -> list[str]:
    out: list[str] = []
    raw = row.get("places")
    if isinstance(raw, list):
        for p in raw:
            sel = _base_selector(p)
            if sel and sel not in out:
                out.append(sel)
    primary = _base_selector(row.get("where"))
    if primary and primary not in out:
        out.insert(0, primary)
    return out


def _scheme_of(row: dict[str, Any]) -> str:
    raw = row.get("scheme")
    if raw in ("light", "dark"):
        return str(raw)
    obs = str(row.get("observed") or "")
    return "dark" if obs.startswith("dark scheme:") else "light"


def _known_background(layers: list[str] | str | None) -> bool:
    """Never use the compositor's white starting canvas as an observed colour."""
    if not layers:
        return False
    base = _parse_hex(layers if isinstance(layers, str) else layers[0])
    return base is not None and base[3] == 1


def _mechanical(row: dict[str, Any]) -> bool:
    """Select only findings with a mechanical repair, never a semantic guess."""
    rule = row.get("rule")
    if rule == "color-contrast":
        return not row.get("reason") and bool(row.get("foreground")) and _known_background(
            row.get("background") or row.get("worst_bg")
        )
    if rule == "state-semantic-structure":
        return row.get("audit") == "nested-interactive"
    if rule == "state-target-size":
        return row.get("status") == "REVIEW" and bool(row.get("limit"))
    if rule == "type-user-scaling":
        return bool(row.get("overflow_px") or row.get("audit") == "text-zoom-clipped")
    return rule in ("color-protan-contrast", "color-not-alone", "type-spacing-override")


def build_patch(
    report: dict[str, Any],
    *,
    include_target_sizes: bool = True,
    exclude_target_selectors: set[str] | None = None,
    step: int = 1,
    mechanical_only: bool = False,
    only_rule: str | None = None,
    only_selectors: set[str] | None = None,
) -> tuple[str, str, list[dict[str, str]]]:
    """Build deterministic scheme-aware CSS + DOM patch script and human-readable patch summary."""
    findings = [f for f in (report.get("findings") or ()) if isinstance(f, dict)]
    obs = report.get("observations") or {}
    text_runs = [r for r in (obs.get("text_runs") or ()) if isinstance(r, dict)]
    pixel_runs = [r for r in (obs.get("pixel_runs") or ()) if isinstance(r, dict)]

    has_dark = (
        any(r.get("scheme") == "dark" for r in findings)
        or any(r.get("scheme") == "dark" for r in text_runs)
        or any(r.get("scheme") == "dark" for r in pixel_runs)
    )

    run_index: dict[tuple[str, str], tuple[str, Any]] = {}
    for run in text_runs:
        sel = _base_selector(run.get("where"))
        fg = run.get("foreground")
        bg = run.get("background")
        sch = str(run.get("scheme") or "light")
        if sel and isinstance(fg, str) and bg:
            run_index.setdefault((sch, sel), (fg, bg))
    for prun in pixel_runs:
        sel = _base_selector(prun.get("where") or prun.get("id"))
        fg = prun.get("foreground")
        wbg = prun.get("worst_bg")
        sch = str(prun.get("scheme") or "light")
        if sel and isinstance(fg, str) and isinstance(wbg, str):
            run_index.setdefault((sch, sel), (fg, [wbg]))

    css_buckets: dict[str | None, list[str]] = {}
    seen_css: set[tuple[str | None, str, str]] = set()
    dom_ops: list[dict[str, Any]] = []
    actions: list[dict[str, str]] = []
    excluded_targets = exclude_target_selectors or set()
    marker = f"data-dv-autofix-{step}"
    css_targets: dict[str, int] = {}

    def bind_selector(match: re.Match[str]) -> str:
        # Position is a locator only until the first DOM mutation. Keep the
        # original path in actions, but let the stylesheet follow the element.
        index = css_targets.setdefault(match[0], len(css_targets))
        return f'html [{marker}="{index}"]'

    def add_css(selector: str, decl: str, rule_id: str, detail: str, *, media: str | None = None) -> None:
        key = (media, selector, decl)
        if key in seen_css:
            return
        seen_css.add(key)
        bound = _POSITIONAL.sub(bind_selector, selector)
        css_buckets.setdefault(media, []).append(f"{bound} {{ {decl} }}")
        actions.append({"rule": rule_id, "selector": selector, "action": "css", "detail": detail})

    def scheme_media(scheme: str) -> str | None:
        if not has_dark:
            return None
        return f"(prefers-color-scheme: {scheme})"

    # Store (hex_color, score, is_protan, detail) per (scheme, selector).
    contrast_colors: dict[tuple[str, str], tuple[str, float, bool, str]] = {}

    def record_contrast(
        scheme: str,
        sel: str,
        fixed: str,
        bg_layers: Any,
        detail: str,
        *,
        is_protan: bool = False,
    ) -> None:
        bg_rgb = composite_background(bg_layers)
        fg_parsed = _parse_hex(fixed)
        if bg_rgb is None or fg_parsed is None:
            return
        cand_rgb = fg_parsed[:3]
        score = min(contrast_ratio(cand_rgb, bg_rgb), protan_contrast_ratio(cand_rgb, bg_rgb)) if is_protan else contrast_ratio(cand_rgb, bg_rgb)
        key = (scheme, sel)
        prev = contrast_colors.get(key)
        if prev is None:
            contrast_colors[key] = (fixed, score, is_protan, detail)
            return
        _, prev_score, prev_protan, _ = prev
        if (is_protan and not prev_protan) or (is_protan == prev_protan and score > prev_score):
            contrast_colors[key] = (fixed, score, is_protan, detail)

    has_focus_review = False
    need_viewport_meta = False
    overflow_places: list[str] = []
    surface_gap = False

    # Filter operations, not the report: bindings still need all measured
    # nodes and both schemes, including those outside a fallback subset.
    for row in findings:
        rid = str(row.get("rule") or "")
        if only_rule is not None and rid != only_rule:
            continue
        if mechanical_only and not _mechanical(row):
            continue
        status = str(row.get("status") or "")
        audit = str(row.get("audit") or "")
        reason = str(row.get("reason") or "")
        scheme = _scheme_of(row)
        places = _places_for(row)
        if only_selectors is not None:
            places = [sel for sel in places if sel in only_selectors]
            if not places or reason == "surface":
                continue

        if rid == "color-contrast" and reason == "surface":
            surface_gap = True

        elif rid == "color-contrast" and reason == "overlap":
            for sel in places:
                add_css(
                    sel,
                    "line-height: 1.65 !important;",
                    "color-contrast",
                    "Increase line height to separate overlapping text boxes.",
                )

        elif rid == "color-contrast" and status in ("FAIL", "REVIEW"):
            fg = row.get("foreground")
            bg = row.get("background") or row.get("worst_bg")
            if isinstance(fg, str) and bg:
                limit = max(float(row.get("limit") or 4.5), float(row.get("text_limit") or 0))
                margin = 0.45 if audit == "pixel-contrast" else 0.25
                fixed = solve_contrast_color(fg, bg, limit, margin=margin)
                if fixed:
                    for sel in places:
                        record_contrast(
                            scheme,
                            sel,
                            fixed,
                            bg,
                            f"Adjust {scheme}-scheme ink from {fg} to {fixed} (>= {limit:g}:1).",
                        )
                        if not mechanical_only and audit == "pixel-contrast" and status == "REVIEW":
                            add_css(
                                sel,
                                "opacity: 1 !important; text-shadow: none !important;",
                                "color-contrast",
                                "Clear translucency and text shadow behind pixel-contrast warning.",
                                media=scheme_media(scheme),
                            )

        elif rid == "color-polarity" and audit == "dark-ink-halation":
            media = scheme_media(scheme)
            for sel in places:
                add_css(
                    sel,
                    "color: #e2e8f0 !important; transition: none !important;",
                    "color-polarity",
                    "Soften pure-white ink on near-black surface to #e2e8f0 (luminance ~0.77).",
                    media=media,
                )

        elif rid == "color-protan-contrast" and audit == "protan-contrast-drop":
            limit = float(row.get("limit") or 4.5)
            protan_bg_targets: list[tuple[str, str]] = []
            for sel in places:
                pair = run_index.get((scheme, sel))
                if not pair:
                    continue
                fg, bg = pair
                if mechanical_only and not _known_background(bg):
                    continue
                fixed_fg, fixed_bg = solve_protan_pair(fg, bg, limit, margin=0.25)
                eff_bg = [fixed_bg] if fixed_bg else bg
                if fixed_fg:
                    record_contrast(
                        scheme,
                        sel,
                        fixed_fg,
                        eff_bg,
                        f"Adjust {scheme}-scheme red-dominant ink from {fg} to {fixed_fg} for protanopia (>= {limit:g}:1).",
                        is_protan=True,
                    )
                if fixed_bg:
                    protan_bg_targets.append((sel, fixed_bg))
            for sel, fixed_bg in protan_bg_targets:
                dom_ops.append({
                    "op": "fix_protan_bg",
                    "selector": sel,
                    "bg": fixed_bg,
                    "media": scheme_media(scheme) or "",
                })
                actions.append({
                    "rule": "color-protan-contrast",
                    "selector": sel,
                    "action": "dom",
                    "detail": f"Adjust {scheme}-scheme backing fill to {fixed_bg} so sRGB and protanopia clear {limit:g}:1.",
                })

        elif rid == "color-forced-colors" and audit == "forced-colors-boundary":
            for sel in places:
                add_css(
                    sel,
                    "outline: 2px solid ButtonText !important; border: 1px solid ButtonText !important;",
                    "color-forced-colors",
                    "Ensure control boundary remains visible under forced-colors: active.",
                    media="(forced-colors: active)",
                )

        elif rid == "color-not-alone" or audit == "link-in-text-block":
            for sel in places:
                add_css(
                    sel,
                    "text-decoration: underline !important; text-underline-offset: 0.15em !important;",
                    "color-not-alone",
                    "Add persistent underline cue to inline link.",
                )

        elif rid == "state-target-size" and status == "REVIEW" and include_target_sizes:
            limit_px = int(round(float(row.get("limit") or 24)))
            target_sels = [sel for sel in places if sel not in excluded_targets]
            if target_sels:
                dom_ops.append({"op": "size_target", "selectors": target_sels, "limit": limit_px})
                actions.append({
                    "rule": "state-target-size",
                    "selector": target_sels[0],
                    "action": "dom",
                    "detail": f"Expand {len(target_sels)} control target(s) to at least {limit_px} × {limit_px} CSS px.",
                })

        elif rid == "state-target-size" and reason == "target":
            for sel in places:
                dom_ops.append({"op": "fix_covered_target", "selector": sel})
                actions.append({
                    "rule": "state-target-size",
                    "selector": sel,
                    "action": "dom",
                    "detail": "Set pointer-events: none on non-interactive textless overlay covering target.",
                })

        elif rid == "space-no-overlap" and audit == "peer-overlap":
            if places:
                dom_ops.append({"op": "fix_overlap", "selectors": places})
                actions.append({
                    "rule": "space-no-overlap",
                    "selector": places[0],
                    "action": "dom",
                    "detail": f"Separate {len(places)} overlapping interactive control(s).",
                })

        elif rid == "type-optical-centre":
            for sel in places:
                add_css(
                    sel,
                    "display: inline-flex !important; align-items: center !important; justify-content: center !important; "
                    "line-height: 1.2 !important; padding-top: 4px !important; padding-bottom: 4px !important;",
                    "type-optical-centre",
                    "Centre control caption vertically within its box.",
                )

        elif rid == "state-focus-visible":
            has_focus_review = True
            if audit == "focus-not-visible":
                focus_color = "#f8fafc" if scheme == "dark" else "#0f172a"
                for sel in places:
                    add_css(
                        f"{sel}:focus, {sel}:focus-visible",
                        f"outline: 2px solid {focus_color} !important; outline-offset: 2px !important;",
                        "state-focus-visible",
                        "Restore visible keyboard focus ring on control.",
                        media=scheme_media(scheme) if has_dark else None,
                    )

        elif rid == "state-focus-order" and audit == "focus-hidden":
            for sel in places:
                add_css(
                    f"{sel}:focus, {sel}:focus-visible",
                    "position: fixed !important; top: 8px !important; left: 8px !important; z-index: 99999 !important; "
                    "width: auto !important; height: auto !important; clip: auto !important; clip-path: none !important; "
                    "overflow: visible !important; opacity: 1 !important; padding: 8px 12px !important; "
                    "background: #ffffff !important; color: #0f172a !important;",
                    "state-focus-order",
                    "Reveal off-screen focusable control when focused.",
                )

        elif rid == "space-sticky-occlusion" and audit == "sticky-without-scroll-margin":
            dom_ops.append({"op": "fix_sticky_margin", "selectors": places})
            actions.append({
                "rule": "space-sticky-occlusion",
                "selector": places[0] if places else "html",
                "action": "dom",
                "detail": "Set scroll-padding-top / scroll-margin-top clear of top sticky header.",
            })

        elif rid == "type-measure" and audit == "wide-prose-measure":
            for sel in places:
                add_css(sel, "max-width: 72ch !important;", "type-measure", "Limit long-form line width to 72ch.")

        elif rid == "type-line-height" and audit == "tight-line-height":
            for sel in places:
                add_css(sel, "line-height: 1.5 !important;", "type-line-height", "Increase multi-line leading to 1.5.")

        elif rid == "type-tabular-numerals" and audit == "non-tabular-table-numbers":
            for sel in places:
                add_css(
                    f"{sel}, {sel} td, {sel} th",
                    "font-variant-numeric: tabular-nums !important;",
                    "type-tabular-numerals",
                    "Enable tabular-nums alignment on numeric table columns.",
                )

        elif rid == "type-language" and audit in ("html-has-lang", "html-lang-valid"):
            dom_ops.append({"op": "fix_lang", "selector": "html"})
            actions.append({
                "rule": "type-language",
                "selector": "html",
                "action": "dom",
                "detail": "Set lang=\"en\" on document root element.",
            })

        elif rid == "type-user-scaling":
            if row.get("phone_px") or audit == "meta-viewport":
                need_viewport_meta = True
            if row.get("overflow_px"):
                overflow_places.extend(places)
            if audit == "text-zoom-clipped":
                for sel in places:
                    add_css(
                        sel,
                        "height: auto !important; max-height: none !important; overflow: visible !important;",
                        "type-user-scaling",
                        "Allow text container to expand cleanly at 200% font size.",
                    )

        elif rid == "type-spacing-override" and audit == "text-spacing-clipped":
            for sel in places:
                add_css(
                    sel,
                    "height: auto !important; max-height: none !important; overflow: visible !important;",
                    "type-spacing-override",
                    "Allow text container to expand under increased text spacing.",
                )

        elif rid == "state-dead-controls" and audit in ("dead-control", "empty-hash-control"):
            for sel in places:
                dom_ops.append({"op": "dead_control", "selector": sel})
                add_css(
                    sel,
                    "outline: 2px solid ButtonText !important; border: 1px solid ButtonText !important;",
                    "state-dead-controls",
                    "Keep forced-colors boundary on disabled control replacement.",
                    media="(forced-colors: active)",
                )
                actions.append({
                    "rule": "state-dead-controls",
                    "selector": sel,
                    "action": "dom",
                    "detail": "Replace dead href with role=\"button\" aria-disabled=\"true\" (full opacity).",
                })

        elif rid == "state-link-purpose" and audit == "broken-fragment":
            for sel in places:
                dom_ops.append({"op": "fix_broken_fragment", "selector": sel})
                actions.append({
                    "rule": "state-link-purpose",
                    "selector": sel,
                    "action": "dom",
                    "detail": "Disable broken #fragment link rather than fabricating a target.",
                })

        elif rid == "state-link-purpose" and audit == "link-text":
            for sel in places:
                dom_ops.append({"op": "fix_link_text", "selector": sel})
                actions.append({
                    "rule": "state-link-purpose",
                    "selector": sel,
                    "action": "dom",
                    "detail": "Assign descriptive aria-label derived from link destination.",
                })

        elif rid == "state-semantic-structure" and audit == "heading-order":
            for sel in places:
                dom_ops.append({"op": "fix_heading_order", "selector": sel})
                actions.append({
                    "rule": "state-semantic-structure",
                    "selector": sel,
                    "action": "dom",
                    "detail": "Normalize heading aria-level to avoid skipped levels.",
                })

        elif rid == "state-semantic-structure" and audit == "no-heading":
            dom_ops.append({"op": "fix_no_heading", "selector": "body"})
            actions.append({
                "rule": "state-semantic-structure",
                "selector": "body",
                "action": "dom",
                "detail": "Assign role=\"heading\" aria-level=\"1\" to primary page title.",
            })

        elif rid == "state-aria-reference-integrity" and audit == "dangling-aria-ref":
            for sel in places:
                dom_ops.append({"op": "dangling_aria", "selector": sel})
                actions.append({
                    "rule": "state-aria-reference-integrity",
                    "selector": sel,
                    "action": "dom",
                    "detail": "Remove unresolved IDREF token(s) or rebind label[for] to adjacent field.",
                })

        elif rid == "state-forms" and audit in ("placeholder-only", "label", "select-name"):
            for sel in places:
                dom_ops.append({"op": "add_label", "selector": sel})
                actions.append({
                    "rule": "state-forms",
                    "selector": sel,
                    "action": "dom",
                    "detail": "Insert visible <label for> derived from placeholder/name/type.",
                })

        elif rid == "state-forms" and audit in ("autocomplete-missing", "autocomplete-valid"):
            for sel in places:
                dom_ops.append({"op": "fix_autocomplete", "selector": sel})
                actions.append({
                    "rule": "state-forms",
                    "selector": sel,
                    "action": "dom",
                    "detail": "Set matching standard HTML autocomplete attribute.",
                })

        elif rid == "state-accessible-names" and audit in ("button-name", "link-name", "aria-command-name", "generic-aria-label"):
            for sel in places:
                dom_ops.append({"op": "fix_name", "selector": sel})
                actions.append({
                    "rule": "state-accessible-names",
                    "selector": sel,
                    "action": "dom",
                    "detail": "Assign descriptive non-generic aria-label from context/title/href.",
                })

        elif rid == "shape-text-alternatives" and audit in ("image-alt", "tautological-alt"):
            for sel in places:
                dom_ops.append({"op": "fix_alt", "selector": sel})
                actions.append({
                    "rule": "shape-text-alternatives",
                    "selector": sel,
                    "action": "dom",
                    "detail": "Replace missing or tautological alt with empty decorative alt=\"\".",
                })

        elif rid == "state-placeholder-content" and audit == "placeholder-stub-text":
            if "scripts" in (row.get("unless") or ()):
                continue
            for sel in places:
                dom_ops.append({"op": "fix_stub", "selector": sel})
                actions.append({
                    "rule": "state-placeholder-content",
                    "selector": sel,
                    "action": "dom",
                    "detail": "Replace unrendered stub/Lorem ipsum text or leak token with explicit empty-state notice.",
                })

        elif rid == "state-placeholder-content" and audit == "placeholder-asset-url":
            for sel in places:
                dom_ops.append({"op": "fix_placeholder_url", "selector": sel})
                actions.append({
                    "rule": "state-placeholder-content",
                    "selector": sel,
                    "action": "dom",
                    "detail": "Replace placeholder image URL with neutral inline SVG or disable placeholder link.",
                })

        elif rid == "state-keyboard" and audit == "unfocusable-aria-control":
            has_focus_review = True
            for sel in places:
                dom_ops.append({"op": "fix_unfocusable_aria", "selector": sel})
                actions.append({
                    "rule": "state-keyboard",
                    "selector": sel,
                    "action": "dom",
                    "detail": "Add tabindex=\"0\" so ARIA interactive control is keyboard focusable.",
                })

        elif rid == "state-semantic-structure" and audit == "nested-interactive":
            for sel in places:
                dom_ops.append({"op": "fix_nested_interactive", "selector": sel, "mechanical": mechanical_only})
                actions.append({
                    "rule": "state-semantic-structure",
                    "selector": sel,
                    "action": "dom",
                    "detail": "Move nested interactive control immediately after its interactive ancestor.",
                })

        elif rid == "state-aria-reference-integrity" and audit == "aria-state-mismatch":
            for sel in places:
                dom_ops.append({"op": "fix_aria_state_mismatch", "selector": sel})
                actions.append({
                    "rule": "state-aria-reference-integrity",
                    "selector": sel,
                    "action": "dom",
                    "detail": "Synchronize aria-expanded / aria-errormessage state with controlled DOM visibility.",
                })

        elif rid == "state-dead-controls" and audit == "stub-click-handler":
            for sel in places:
                dom_ops.append({"op": "fix_stub_handler", "selector": sel})
                add_css(
                    sel,
                    "outline: 2px solid ButtonText !important; border: 1px solid ButtonText !important;",
                    "state-dead-controls",
                    "Keep forced-colors boundary on disabled stub control.",
                    media="(forced-colors: active)",
                )
                actions.append({
                    "rule": "state-dead-controls",
                    "selector": sel,
                    "action": "dom",
                    "detail": "Disable the stub action, including native submission, before removing its click handler.",
                })

        elif rid == "shape-false-affordance" and audit == "decorative-control-mimic":
            for sel in places:
                add_css(
                    sel,
                    "animation: none !important; cursor: default !important; "
                    "background-color: transparent !important; border-color: transparent !important; "
                    "box-shadow: none !important; transform: none !important;",
                    "shape-false-affordance",
                    "Neutralize passive button-mimic fill, hover lift and pulsing dot animation.",
                )
                add_css(
                    f"{sel} *, {sel}::before, {sel}::after",
                    "animation: none !important;",
                    "shape-false-affordance",
                    "Stop decorative child animations inside passive badge.",
                )
                dom_ops.append({"op": "fix_affordance_ink", "selector": sel})

        elif rid == "shape-signifiers" and audit == "clickable-non-control":
            for sel in places:
                dom_ops.append({"op": "fix_fake_control", "selector": sel})
                actions.append({
                    "rule": "shape-signifiers",
                    "selector": sel,
                    "action": "dom",
                    "detail": "Add role=\"button\" and tabindex=\"0\" to clickable non-control.",
                })

    if surface_gap:
        if has_dark:
            add_css(
                "html, body",
                "background-color: #ffffff !important;",
                "color-contrast",
                "Set explicit opaque light canvas background.",
                media="(prefers-color-scheme: light)",
            )
            add_css(
                "html, body",
                "background-color: #111827 !important;",
                "color-contrast",
                "Set explicit opaque dark canvas background.",
                media="(prefers-color-scheme: dark)",
            )
        else:
            add_css(
                "html, body",
                "background-color: #ffffff !important;",
                "color-contrast",
                "Set explicit opaque canvas background.",
            )

    # Emit one final winning contrast color per (scheme, selector).
    for (scheme, sel), (fixed, _score, is_protan, detail) in contrast_colors.items():
        add_css(
            sel,
            f"color: {fixed} !important; transition: none !important;",
            "color-protan-contrast" if is_protan else "color-contrast",
            detail,
            media=scheme_media(scheme),
        )

    if need_viewport_meta:
        dom_ops.append({"op": "fix_viewport", "selector": "head"})
        actions.append({
            "rule": "type-user-scaling",
            "selector": "head",
            "action": "dom",
            "detail": "Set responsive <meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">.",
        })

    unique_overflow = list(dict.fromkeys(overflow_places))
    if unique_overflow:
        for sel in unique_overflow:
            add_css(
                sel,
                "max-width: 100% !important; min-width: 0 !important; flex-wrap: wrap !important; "
                "overflow-wrap: anywhere !important; padding-inline: 12px !important; gap: 8px 12px !important;",
                "type-user-scaling",
                "Wrap and constrain overflowing element inside 320 px viewport.",
                media="(max-width: 480px)",
            )
        dom_ops.append({"op": "fix_overflow", "selectors": unique_overflow})

    if has_focus_review:
        if has_dark:
            add_css(
                ":focus-visible",
                "outline: 2px solid #0f172a !important; outline-offset: 2px !important;",
                "state-focus-visible",
                "Ensure visible high-contrast keyboard focus outline (light scheme).",
                media="(prefers-color-scheme: light)",
            )
            add_css(
                ":focus-visible",
                "outline: 2px solid #f8fafc !important; outline-offset: 2px !important;",
                "state-focus-visible",
                "Ensure visible high-contrast keyboard focus outline (dark scheme).",
                media="(prefers-color-scheme: dark)",
            )
        else:
            add_css(
                ":focus-visible",
                "outline: 2px solid #0f172a !important; outline-offset: 2px !important;",
                "state-focus-visible",
                "Ensure visible high-contrast keyboard focus outline.",
            )

    css_parts: list[str] = []
    if css_buckets.get(None):
        css_parts.extend(css_buckets[None])
    for media_query, lines in css_buckets.items():
        if media_query is None:
            continue
        css_parts.append(f"@media {media_query} {{\n  " + "\n  ".join(lines) + "\n}")
    patch_css = "\n".join(css_parts)

    if not dom_ops and not css_targets:
        return patch_css, "", actions
    binding = f"""(() => {{
  const marker = {json.dumps(marker)};
  if (document.querySelector('[' + marker + ']')) return {{collision: true}};
  const cssTargets = {json.dumps(list(css_targets))};
  for (const [i, sel] of cssTargets.entries()) {{
    const el = document.querySelector(sel);
    if (!el) return {{lost: true}};
    el.setAttribute(marker, String(i));
  }}"""
    if not dom_ops:
        return patch_css, binding + "\n  return {};\n})()", actions

    # A move may change both an element path and its direct text-node index.
    # Only track observed places on passes that can change the tree.
    moves_nodes = any(op["op"] in ("add_label", "fix_name", "fix_nested_interactive", "fix_overlap") for op in dom_ops)
    tracked = sorted(_tracked_places(report)) if moves_nodes else []
    js_patch = binding + f"""
  const ops = {json.dumps(dom_ops)};
  let nextIndex = cssTargets.length;
  const bindCSS = el => {{
    if (!el.hasAttribute(marker)) el.setAttribute(marker, String(nextIndex++));
    return 'html [' + marker + '="' + el.getAttribute(marker) + '"]';
  }};
  const retired = [], disabled = [], unchanged = [];
  const stubRe = {_STUB_JS_PATTERN};
  const leakLeafRe = /^(?:undefined|NaN|null|\\$NaN|NaN%|NaN\\s*(?:ms|s|px|%))$/;
  const nestedHostSel = 'a[href],button,[role=button i],[role=link i]';
  const idAttrList = ['aria-labelledby', 'aria-describedby', 'aria-errormessage', 'aria-controls', 'aria-owns', 'aria-activedescendant'];
  const genericWordRe = /^(?:button|link|icon|click|click\\s+here|clickable|tab|menu\\s+item|input|action)$/i;
  let autoId = 1;
  const ensureId = el => {{
    if (!el.id) {{
      while (document.getElementById('dv-fix-' + autoId)) autoId++;
      el.id = 'dv-fix-' + (autoId++);
    }}
    return el.id;
  }};
  const parseRgb = str => {{
    const m = (str || '').match(/rgba?\\((\\d+),\\s*(\\d+),\\s*(\\d+)(?:,\\s*([\\d.]+))?\\)/i);
    return m ? [Number(m[1]), Number(m[2]), Number(m[3]), m[4] === undefined ? 1 : Number(m[4])] : null;
  }};
  const lumOf = rgb => {{
    const ch = v => {{
      const c = Math.max(0, Math.min(1, v / 255));
      return c <= 0.04045 ? c / 12.92 : Math.pow((c + 0.055) / 1.055, 2.4);
    }};
    return 0.2126 * ch(rgb[0]) + 0.7152 * ch(rgb[1]) + 0.0722 * ch(rgb[2]);
  }};
  const ratioOf = (a, b) => {{
    const l1 = lumOf(a), l2 = lumOf(b);
    return (Math.max(l1, l2) + 0.05) / (Math.min(l1, l2) + 0.05);
  }};
  const opaqueBgOf = el => {{
    for (let cur = el.parentElement; cur; cur = cur.parentElement) {{
      const c = parseRgb(getComputedStyle(cur).backgroundColor);
      if (c && c[3] >= 0.95) return c;
    }}
    return [255, 255, 255, 1];
  }};
  const safeQuery = sel => {{
    try {{ return document.querySelector(sel); }} catch {{ return null; }}
  }};
  const nodes = Object.getOwnPropertyDescriptor(Node.prototype, 'childNodes').get;
  const children = Object.getOwnPropertyDescriptor(Element.prototype, 'children').get;
  const parent = Object.getOwnPropertyDescriptor(Node.prototype, 'parentElement').get;
  const tracked = {json.dumps(tracked)}.map(path => {{
    const [selector, index] = path.split(' [childNodes[');
    let el = document.documentElement;
    for (const match of selector.matchAll(/:nth-child\\((\\d+)\\)/g)) {{
      if (!el) break;
      el = children.call(el)[Number(match[1]) - 1];
    }}
    return [path, !el || index === undefined ? el : nodes.call(el)[parseInt(index, 10)]];
  }});
  const describeHref = (href, fallback) => {{
    const raw = (href || '').trim();
    if (!raw || raw === '#' || /^javascript:/i.test(raw)) return fallback;
    const pm = raw.match(/[?&]p=(\\d+)/i);
    if (pm) return 'More items (page ' + pm[1] + ')';
    const clean = raw.replace(/^https?:\\/\\//i, '').split('#')[0];
    const parts = clean.split('?')[0].split('/').filter(Boolean);
    if (parts.length >= 2) {{
      const slug = parts[parts.length - 1].replace(/\\.[a-z0-9]+$/i, '').replace(/[-_]+/g, ' ').trim();
      if (slug && slug.length >= 2 && !genericWordRe.test(slug)) return 'Open ' + slug;
    }}
    if (parts.length >= 1) {{
      const host = parts[0].replace(/[-_]+/g, ' ').trim();
      if (host && host.length >= 2 && !genericWordRe.test(host)) return 'Open ' + host;
    }}
    return fallback;
  }};
  const unhideLabel = lbl => {{
    lbl.style.setProperty('position', 'static', 'important');
    lbl.style.setProperty('left', 'auto', 'important');
    lbl.style.setProperty('top', 'auto', 'important');
    lbl.style.setProperty('width', 'auto', 'important');
    lbl.style.setProperty('height', 'auto', 'important');
    lbl.style.setProperty('clip', 'auto', 'important');
    lbl.style.setProperty('clip-path', 'none', 'important');
    lbl.style.setProperty('overflow', 'visible', 'important');
    lbl.style.setProperty('display', 'block', 'important');
    lbl.style.setProperty('font-size', '13px', 'important');
    lbl.style.setProperty('font-weight', '600', 'important');
    lbl.style.setProperty('margin-bottom', '4px', 'important');
  }};
  const isHiddenOffscreen = el => {{
    const cs = getComputedStyle(el);
    const r = el.getBoundingClientRect();
    if (cs.position === 'absolute' && (parseFloat(cs.left) < -100 || parseFloat(cs.top) < -100)) return true;
    if (r.width <= 1 || r.height <= 1) return true;
    if (cs.clip && cs.clip !== 'auto') return true;
    return false;
  }};
  const resolved = ops.map(op => ({{
    op,
    el: op.selector ? safeQuery(op.selector) : null,
    els: op.selectors ? op.selectors.map(safeQuery).filter(Boolean) : [],
  }}));
  const wrapQueue = [];
  const groupQueue = [];
  const groupedEls = new Set();
  for (const {{op, el, els}} of resolved) {{
    if (op.op === 'dead_control' && el) {{
      el.removeAttribute('href');
      el.setAttribute('role', 'button');
      el.setAttribute('aria-disabled', 'true');
      el.setAttribute('tabindex', '0');
      el.style.setProperty('opacity', '1', 'important');
      el.style.setProperty('cursor', 'not-allowed', 'important');
      if (getComputedStyle(el).display === 'inline') {{
        el.style.setProperty('display', 'inline-flex', 'important');
        el.style.setProperty('align-items', 'center', 'important');
        el.style.setProperty('justify-content', 'center', 'important');
        el.style.setProperty('line-height', '1.2', 'important');
      }}
    }} else if (op.op === 'fix_broken_fragment' && el) {{
      retired.push(op.selector);
      el.removeAttribute('href');
      el.setAttribute('aria-disabled', 'true');
      el.style.setProperty('cursor', 'default', 'important');
    }} else if (op.op === 'fix_link_text' && el) {{
      el.setAttribute('aria-label', describeHref(el.getAttribute('href'), 'Continue to full page'));
    }} else if (op.op === 'fix_lang') {{
      document.documentElement.setAttribute('lang', 'en');
    }} else if (op.op === 'fix_viewport') {{
      let meta = document.querySelector('meta[name=viewport i]');
      if (!meta) {{
        meta = document.createElement('meta');
        meta.setAttribute('name', 'viewport');
        (document.head || document.documentElement).appendChild(meta);
      }}
      meta.setAttribute('content', 'width=device-width, initial-scale=1');
    }} else if (op.op === 'fix_heading_order' && el) {{
      const headings = Array.from(document.querySelectorAll('h1,h2,h3,h4,h5,h6,[role=heading i]'));
      let prevLevel = 1;
      for (const h of headings) {{
        if (h === el) break;
        const lv = parseInt(h.getAttribute('aria-level') || '', 10) || parseInt((h.localName.match(/^h([1-6])$/) || [])[1] || '0', 10);
        if (lv >= 1 && lv <= 6) prevLevel = lv;
      }}
      el.setAttribute('role', 'heading');
      el.setAttribute('aria-level', String(Math.min(6, prevLevel + 1)));
    }} else if (op.op === 'fix_no_heading') {{
      const cand = document.querySelector('.hnname, header a, nav a, b, strong, table a');
      if (cand) {{
        cand.setAttribute('role', 'heading');
        cand.setAttribute('aria-level', '1');
      }}
    }} else if (op.op === 'dangling_aria' && el) {{
      if (el.localName === 'label' && el.hasAttribute('for')) {{
        const fid = el.getAttribute('for');
        if (fid && !document.getElementById(fid)) {{
          const next = el.nextElementSibling;
          if (next && /^(?:input|select|textarea)$/i.test(next.localName)) {{
            el.setAttribute('for', ensureId(next));
          }} else {{
            el.removeAttribute('for');
          }}
        }}
        if (isHiddenOffscreen(el)) unhideLabel(el);
      }}
      for (const attr of idAttrList) {{
        const val = el.getAttribute(attr);
        if (!val) continue;
        const kept = val.split(/\\s+/).filter(id => id && document.getElementById(id));
        if (kept.length) el.setAttribute(attr, kept.join(' '));
        else el.removeAttribute(attr);
      }}
    }} else if (op.op === 'add_label' && el) {{
      if (el.labels && el.labels.length) {{
        for (const lbl of Array.from(el.labels)) {{
          if (isHiddenOffscreen(lbl)) unhideLabel(lbl);
        }}
        continue;
      }}
      const text = (el.getAttribute('placeholder') || el.getAttribute('name') || el.type || 'Field').trim();
      const lbl = document.createElement('label');
      lbl.setAttribute('for', ensureId(el));
      lbl.textContent = text;
      lbl.style.display = 'block';
      lbl.style.fontSize = '13px';
      lbl.style.fontWeight = '600';
      lbl.style.marginBottom = '4px';
      if (el.parentNode) el.parentNode.insertBefore(lbl, el);
    }} else if (op.op === 'fix_autocomplete' && el && el.localName === 'input') {{
      const tp = (el.getAttribute('type') || '').toLowerCase();
      if (tp === 'email') el.setAttribute('autocomplete', 'email');
      else if (tp === 'tel') el.setAttribute('autocomplete', 'tel');
      else if (tp === 'password') el.setAttribute('autocomplete', 'current-password');
    }} else if (op.op === 'fix_name' && el) {{
      const pTag = el.parentElement ? el.parentElement.localName : '';
      const visibleText = (el.textContent || '').trim();
      const imgAlt = (el.querySelector('img[alt]') || {{}}).getAttribute ? (el.querySelector('img[alt]').getAttribute('alt') || '').trim() : '';
      const svgTitle = el.querySelector('svg title') ? (el.querySelector('svg title').textContent || '').trim() : '';
      const titleAttr = (el.getAttribute('title') || '').trim();
      let label = [visibleText, imgAlt, svgTitle, titleAttr].find(t => t && !genericWordRe.test(t)) || '';
      if (!label) {{
        const fallback = el.localName === 'a' ? 'Navigate to destination' : 'Activate control';
        label = describeHref(el.getAttribute('href'), fallback);
      }}
      el.setAttribute('aria-label', label);
      if ((pTag === 'ul' || pTag === 'ol') && el.localName !== 'li' && el.getAttribute('role') !== 'listitem') {{
        wrapQueue.push(el);
      }}
    }} else if (op.op === 'fix_alt' && el) {{
      el.setAttribute('alt', '');
    }} else if (op.op === 'fix_stub' && el) {{
      for (const node of Array.from(el.childNodes)) {{
        if (node.nodeType === Node.TEXT_NODE && stubRe.test(node.nodeValue)) {{
          stubRe.lastIndex = 0;
          node.nodeValue = node.nodeValue.replace(stubRe, '[Pending verified content]');
        }}
      }}
      if (el.children.length === 0 && leakLeafRe.test((el.textContent || '').trim())) {{
        for (const node of el.childNodes) {{
          if (node.nodeType === Node.TEXT_NODE && node.nodeValue.trim()) node.nodeValue = 'Pending';
        }}
      }}
    }} else if (op.op === 'fix_placeholder_url' && el) {{
      el.removeAttribute('dv-placeholder-url');
      if (el.localName === 'img') {{
        const w = parseInt(el.getAttribute('width') || '', 10) || Math.round(el.getBoundingClientRect().width) || 120;
        const h = parseInt(el.getAttribute('height') || '', 10) || Math.round(el.getBoundingClientRect().height) || 90;
        el.setAttribute('src', "data:image/svg+xml,<svg xmlns='http://www.w3.org/2000/svg' width='" + w + "' height='" + h + "'><rect width='" + w + "' height='" + h + "' fill='%23e2e8f0'/></svg>");
        el.setAttribute('alt', '');
      }} else {{
        retired.push(op.selector);
        el.removeAttribute('href');
        el.setAttribute('aria-disabled', 'true');
        el.style.setProperty('cursor', 'default', 'important');
      }}
    }} else if (op.op === 'fix_unfocusable_aria' && el) {{
      el.setAttribute('tabindex', '0');
    }} else if (op.op === 'fix_nested_interactive' && el) {{
      let outer = el.parentElement && el.parentElement.closest(nestedHostSel);
      while (outer && outer.parentElement && outer.parentElement.closest(nestedHostSel)) {{
        outer = outer.parentElement.closest(nestedHostSel);
      }}
      // Only detach a direct, non-submitting button from a link that
      // retains its own text. Never infer roles, labels or destinations.
      if (op.mechanical && !(outer && outer === el.parentElement && outer.matches('a[href]') &&
          el.matches('button[type=button i]') && Array.from(nodes.call(outer)).some(
            n => n.nodeType === Node.TEXT_NODE && n.nodeValue.trim()))) {{
        unchanged.push(op.selector);
        continue;
      }}
      if (outer && outer.parentNode) {{
        const ref = outer.nextSibling;
        if (getComputedStyle(outer).display === 'inline') {{
          outer.parentNode.insertBefore(document.createTextNode(' '), ref);
        }}
        outer.parentNode.insertBefore(el, ref);
      }}
    }} else if (op.op === 'fix_aria_state_mismatch' && el) {{
      const isVisPanel = p => {{
        if (!p || p.hidden || p.closest('[hidden]')) return false;
        const cs = getComputedStyle(p);
        if (cs.display === 'none' || cs.visibility === 'hidden') return false;
        const r = p.getBoundingClientRect();
        return r.width > 0 && r.height > 0;
      }};
      if (el.hasAttribute('aria-expanded') && el.hasAttribute('aria-controls')) {{
        const panels = (el.getAttribute('aria-controls') || '').split(/\\s+/).map(id => id && document.getElementById(id)).filter(Boolean);
        if (panels.length) {{
          el.setAttribute('aria-expanded', panels.some(isVisPanel) ? 'true' : 'false');
        }}
      }}
      if ((el.getAttribute('aria-invalid') || '').toLowerCase() === 'true' && el.hasAttribute('aria-errormessage')) {{
        const errs = (el.getAttribute('aria-errormessage') || '').split(/\\s+/).map(id => id && document.getElementById(id)).filter(Boolean);
        for (const p of errs) {{
          p.removeAttribute('hidden');
          const cs = getComputedStyle(p);
          if (cs.display === 'none') p.style.setProperty('display', 'block', 'important');
          if (cs.visibility === 'hidden') p.style.setProperty('visibility', 'visible', 'important');
          if (!(p.textContent || '').trim()) p.textContent = 'Invalid entry.';
          if (!p.closest('[role=alert i],[role=status i],[role=log i],[aria-live],output')) {{
            p.setAttribute('role', 'alert');
          }}
        }}
      }}
    }} else if (op.op === 'fix_stub_handler' && el) {{
      const handler = el.getAttribute('onclick') ?? el.getAttribute('dv-onclick');
      const cancels = /\\breturn\\s+false\\b|\\bpreventDefault\\s*\\(/i.test(handler);
      const href = (el.getAttribute('href') || '').trim();
      const link = el.matches('a[href]') && href !== '#' && !/^javascript\\s*:/i.test(href);
      const formAction = el.matches('button,input') && ['submit', 'reset', 'image'].includes(el.type);
      const declarative = el.matches('[popovertarget],[commandfor]');
      // Never turn a cancelled real link into a navigation, or strip a
      // working native action just because its handler is otherwise inert.
      if (link || el.matches('summary,label,select,textarea') ||
          (el.localName === 'input' && !formAction && el.type !== 'button') ||
          (!cancels && (declarative || (formAction && el.form)))) {{
        unchanged.push(op.selector);
        continue;
      }}
      if (formAction || declarative) {{
        el.disabled = true;
        disabled.push(op.selector);
      }}
      el.removeAttribute('onclick');
      el.removeAttribute('dv-onclick');
      el.setAttribute('aria-disabled', 'true');
      el.style.setProperty('cursor', 'not-allowed', 'important');
      if (el.localName === 'a') {{
        el.removeAttribute('href');
        el.setAttribute('role', 'button');
        el.setAttribute('tabindex', '0');
        el.style.setProperty('opacity', '1', 'important');
      }}
    }} else if (op.op === 'fix_affordance_ink' && el) {{
      const bg = opaqueBgOf(el);
      const fg = parseRgb(getComputedStyle(el).color);
      if (fg && ratioOf(fg, bg) < 4.5) {{
        el.style.setProperty('color', lumOf(bg) >= 0.18 ? '#1e293b' : '#f8fafc', 'important');
      }}
    }} else if (op.op === 'fix_fake_control' && el) {{
      el.setAttribute('role', 'button');
      if (!el.hasAttribute('tabindex')) el.setAttribute('tabindex', '0');
    }} else if (op.op === 'fix_protan_bg' && el) {{
      let host = el;
      for (let cur = el; cur && cur !== document.documentElement; cur = cur.parentElement) {{
        const c = parseRgb(getComputedStyle(cur).backgroundColor);
        if (c && c[3] >= 0.95) {{ host = cur; break; }}
      }}
      const hsel = bindCSS(host);
      const rule = hsel + ' {{ background-color: ' + op.bg + ' !important; transition: none !important; }}';
      const st = document.createElement('style');
      st.setAttribute('data-dv-autofix', '1');
      st.textContent = op.media ? ('@media ' + op.media + ' {{ ' + rule + ' }}') : rule;
      (document.head || document.documentElement).appendChild(st);
    }} else if (op.op === 'size_target') {{
      const lim = Number(op.limit || 24);
      const bumpedBlocks = new Set();
      for (const t of els) {{
        const cs = getComputedStyle(t);
        const r = t.getBoundingClientRect();
        if (cs.display === 'inline') {{
          const hasText = (t.textContent || '').trim().length > 0;
          if (!hasText || r.height <= 2) {{
            t.style.setProperty('display', 'inline-block', 'important');
            t.style.setProperty('min-width', lim + 'px', 'important');
            t.style.setProperty('min-height', lim + 'px', 'important');
            t.style.setProperty('box-sizing', 'border-box', 'important');
            t.style.setProperty('vertical-align', 'middle', 'important');
            t.style.setProperty('text-align', 'center', 'important');
          }} else {{
            if (r.height < lim) {{
              const needY = Math.ceil((lim - r.height) / 2);
              const pt = Math.max(parseFloat(cs.paddingTop) || 0, needY);
              const pb = Math.max(parseFloat(cs.paddingBottom) || 0, needY);
              t.style.setProperty('padding-top', pt + 'px', 'important');
              t.style.setProperty('padding-bottom', pb + 'px', 'important');
            }}
            if (r.width < lim) {{
              const needX = Math.ceil((lim - r.width) / 2);
              const pl = Math.max(parseFloat(cs.paddingLeft) || 0, needX);
              const pr = Math.max(parseFloat(cs.paddingRight) || 0, needX);
              t.style.setProperty('padding-left', pl + 'px', 'important');
              t.style.setProperty('padding-right', pr + 'px', 'important');
            }}
            let blk = t.parentElement;
            while (blk && getComputedStyle(blk).display === 'inline') blk = blk.parentElement;
            if (blk && blk !== document.body && blk !== document.documentElement && !bumpedBlocks.has(blk)) {{
              bumpedBlocks.add(blk);
              const bcs = getComputedStyle(blk);
              const fs = parseFloat(bcs.fontSize) || 16;
              const lhPx = parseFloat(bcs.lineHeight) || (fs * 1.2);
              if (lhPx < lim + 4) blk.style.setProperty('line-height', (lim + 4) + 'px', 'important');
            }}
          }}
        }} else {{
          if (cs.display === 'flex' || cs.display === 'inline-flex') {{
            t.style.setProperty('align-items', 'center', 'important');
          }}
          t.style.setProperty('min-width', lim + 'px', 'important');
          t.style.setProperty('min-height', lim + 'px', 'important');
          t.style.setProperty('box-sizing', 'border-box', 'important');
        }}
      }}
    }} else if (op.op === 'fix_overlap') {{
      const inputs = els.filter(n => /^(?:input|select|textarea)$/i.test(n.localName));
      const btns = els.filter(n => n.localName === 'button' || n.getAttribute('role') === 'button');
      for (const inp of inputs) {{
        if (groupedEls.has(inp)) continue;
        for (const btn of btns) {{
          if (groupedEls.has(btn)) continue;
          if (inp.parentElement && inp.parentElement === btn.parentElement && !inp.closest('[data-dv-input-group]')) {{
            groupedEls.add(inp);
            groupedEls.add(btn);
            groupQueue.push({{inp, btn}});
            break;
          }}
        }}
      }}
      const blockLinks = new Map();
      for (const n of els) {{
        if (n.localName === 'a') {{
          n.style.setProperty('margin-inline', '2px', 'important');
          let b = n.parentElement;
          while (b && getComputedStyle(b).display === 'inline') b = b.parentElement;
          if (b && b !== document.body && b !== document.documentElement) {{
            if (!blockLinks.has(b)) blockLinks.set(b, []);
            blockLinks.get(b).push(n);
          }}
        }}
      }}
      for (const [b, links] of blockLinks.entries()) {{
        const bcs = getComputedStyle(b);
        const fs = parseFloat(bcs.fontSize) || 16;
        const maxH = Math.max(0, ...links.map(a => a.getBoundingClientRect().height));
        const targetPx = Math.ceil(Math.max(maxH + 6, fs * 2.2));
        b.style.setProperty('line-height', targetPx + 'px', 'important');
      }}
    }} else if (op.op === 'fix_covered_target' && el) {{
      const prevScroll = window.scrollY;
      el.scrollIntoView({{block: 'center', behavior: 'instant'}});
      const r = el.getBoundingClientRect();
      if (r.width > 0 && r.height > 0) {{
        const cx = Math.max(0, Math.min(window.innerWidth - 1, r.left + r.width / 2));
        const cy = Math.max(0, Math.min(window.innerHeight - 1, r.top + r.height / 2));
        const top = document.elementFromPoint(cx, cy);
        if (top && top !== el && !el.contains(top) && !top.contains(el)) {{
          const isInteractive = top.matches('a[href],button,input,select,textarea,[role=button],[role=link]');
          const hasText = (top.textContent || '').trim().length > 0;
          if (!isInteractive && !hasText) {{
            top.style.setProperty('pointer-events', 'none', 'important');
          }}
        }}
      }}
      window.scrollTo({{top: prevScroll, behavior: 'instant'}});
    }} else if (op.op === 'fix_sticky_margin') {{
      let maxH = 0;
      for (const n of document.querySelectorAll('*')) {{
        const cs = getComputedStyle(n);
        if (cs.position === 'fixed' || cs.position === 'sticky') {{
          const r = n.getBoundingClientRect();
          if (r.top <= 4 && r.height >= 32 && r.width >= window.innerWidth * 0.5 && r.height > maxH) maxH = r.height;
        }}
      }}
      const pad = Math.ceil((maxH || 96) + 16);
      document.documentElement.style.setProperty('scroll-padding-top', pad + 'px', 'important');
      for (const tgt of els) {{
        tgt.style.setProperty('scroll-margin-top', pad + 'px', 'important');
      }}
    }} else if (op.op === 'fix_overflow') {{
      const lines = [];
      const seen = new Set();
      const pushFlex = node => {{
        if (!node || node === document.documentElement || node === document.body) return;
        const sel = bindCSS(node);
        if (seen.has(sel)) return;
        seen.add(sel);
        lines.push(sel + ' {{ max-width: 100% !important; min-width: 0 !important; flex-wrap: wrap !important; padding-inline: 12px !important; gap: 8px 12px !important; }}');
      }};
      for (const n of els) {{
        pushFlex(n);
        const p = n.parentElement;
        if (p && /flex|grid/.test(getComputedStyle(p).display)) pushFlex(p);
      }}
      if (lines.length) {{
        const st = document.createElement('style');
        st.setAttribute('data-dv-autofix', '1');
        st.textContent = '@media (max-width: 480px) {{\\n' + lines.join('\\n') + '\\n}}';
        (document.head || document.documentElement).appendChild(st);
      }}
    }}
  }}
  for (const {{inp, btn}} of groupQueue) {{
    const wrap = inp.parentElement;
    if (!wrap || wrap !== btn.parentElement) continue;
    const ics = getComputedStyle(inp);
    const pcs = getComputedStyle(wrap);
    const ir = inp.getBoundingClientRect();
    const br = btn.getBoundingClientRect();
    const group = document.createElement('div');
    group.setAttribute('data-dv-input-group', '1');
    group.style.setProperty('display', 'flex', 'important');
    group.style.setProperty('align-items', 'stretch', 'important');
    group.style.setProperty('gap', '0', 'important');
    group.style.setProperty('box-sizing', 'border-box', 'important');
    group.style.setProperty('overflow', 'hidden', 'important');
    if (ir.width > 0) group.style.setProperty('width', Math.round(ir.width) + 'px', 'important');
    if (ir.height > 0) group.style.setProperty('min-height', Math.round(ir.height) + 'px', 'important');
    group.style.setProperty('max-width', '100%', 'important');
    if (ics.marginLeft === 'auto' || pcs.textAlign === 'center') {{
      group.style.setProperty('margin-left', 'auto', 'important');
      group.style.setProperty('margin-right', 'auto', 'important');
    }} else {{
      group.style.setProperty('margin', ics.margin, 'important');
    }}
    group.style.setProperty('background-color', ics.backgroundColor, 'important');
    group.style.setProperty('border', ics.border, 'important');
    group.style.setProperty('border-radius', ics.borderRadius, 'important');
    group.style.setProperty('box-shadow', ics.boxShadow, 'important');
    wrap.insertBefore(group, inp);
    const order = br.left < ir.left ? [btn, inp] : [inp, btn];
    for (const child of order) group.appendChild(child);
    inp.style.setProperty('flex', '1 1 auto', 'important');
    inp.style.setProperty('min-width', '0', 'important');
    inp.style.setProperty('width', 'auto', 'important');
    inp.style.setProperty('border', '0', 'important');
    inp.style.setProperty('border-radius', '0', 'important');
    inp.style.setProperty('box-shadow', 'none', 'important');
    inp.style.setProperty('margin', '0', 'important');
    inp.style.setProperty('padding-right', '8px', 'important');
    inp.style.setProperty('background-color', 'transparent', 'important');
    btn.style.setProperty('position', 'static', 'important');
    btn.style.setProperty('flex', '0 0 auto', 'important');
    btn.style.setProperty('margin', '0', 'important');
    btn.style.setProperty('background-color', 'transparent', 'important');
  }}
  for (const el of wrapQueue) {{
    if (!el.parentNode) continue;
    const li = document.createElement('li');
    li.style.listStyle = 'none';
    el.parentNode.insertBefore(li, el);
    li.appendChild(el);
  }}
  const moved = {{}};
  const paths = new Map([[document.documentElement, 'html']]);
  const pathOf = el => {{
    if (!paths.has(el)) {{
      const p = parent.call(el);
      const index = Array.prototype.indexOf.call(children.call(p), el);
      paths.set(el, pathOf(p) + ' > :nth-child(' + (index + 1) + ')');
    }}
    return paths.get(el);
  }};
  for (const [path, node] of tracked) {{
    if (!node || !node.isConnected) return {{lost: true}};
    const p = parent.call(node);
    const updated = node.nodeType === Node.TEXT_NODE
      ? pathOf(p) + ' [childNodes[' + Array.prototype.indexOf.call(nodes.call(p), node) + ']]'
      : pathOf(node);
    if (updated !== path) moved[path] = updated;
  }}
  return {{moved, retired, disabled, unchanged}};
}})()"""
    return patch_css, js_patch, actions


def _score(report: dict[str, Any]) -> tuple[int, int, int]:
    counts = report.get("counts") or {}
    return int(counts.get("FAIL", 0)), int(counts.get("REVIEW", 0)), int(counts.get("UNKNOWN", 0))


def _measurements(report: dict[str, Any], targets: bool) -> set[str]:
    obs = report.get("observations") or {}
    # A flat text run's `where` becomes the pixel run's `id` when a
    # transparent fill exposes a gradient. Pixel `where` is only the parent.
    key = "targets" if targets else "text_runs"
    places = {row["where"] for row in obs.get(key) or ()}
    if not targets:
        places.update(row["id"] for row in obs.get("pixel_runs") or ())
    return places


def _tracked_places(report: dict[str, Any]) -> set[str]:
    places = _measurements(report, False) | _measurements(report, True)
    for row in report.get("findings") or ():
        places.update(row.get("places") or [row.get("where")])
    return {p for p in places if p and _POSITIONAL.fullmatch(_base_selector(p))}


def _risks(report: dict[str, Any], moved: dict[str, str], overlap_pairs=()) -> Counter:
    """Compare individual sites, not just totals or grouped rule IDs."""
    risks = Counter()
    for pair in overlap_pairs:
        peers = tuple(sorted(moved.get(p, p) for p in pair))
        for place in peers:
            risks[peers, place] += 1
    for row in report.get("findings") or ():
        if not (
            row.get("status") in ("FAIL", "UNKNOWN")
            or row.get("rule") == "space-no-overlap"
            or row.get("reason") in ("covered", "overlap")
            or row.get("audit") == "focus-obscured"
        ):
            continue
        kind = (row.get("status"), row.get("rule"), row.get("audit"), row.get("reason"), _scheme_of(row))
        for place in row.get("places") or [row.get("where") or "document"]:
            risks[kind, moved.get(place, place)] += 1
        # Multiple overlapping pairs can involve the same set of controls.
        if row.get("count"):
            risks[kind, None] += row["count"]
    return risks


def _coverage_lost(before: dict[str, Any], after: dict[str, Any], changes: dict[str, Any]) -> bool:
    old, new = before["counts"], after["counts"]
    if old.get("complete") and not new.get("complete"):
        return True
    if any(new.get(k, 0) > old.get(k, 0) for k in ("UNKNOWN", "text_unmeasured", "targets_unmeasured")):
        return True

    moved = changes.get("moved", {})
    disabled = {moved.get(p, p) for p in changes.get("disabled", ())}
    retired = disabled.union(moved.get(p, p) for p in changes.get("retired", ()))

    def deactivated(place: str) -> bool:
        return place in disabled or any(place.startswith((p + " [childNodes[", p + " > ")) for p in disabled)

    allowed = {
        moved.get(place, place)
        for row in before.get("findings") or () if row.get("reason") == "skipped"
        for place in row.get("places") or [row["where"]]
    }
    for row in after.get("findings") or ():
        if row.get("reason") == "skipped":
            for place in row.get("places") or [row["where"]]:
                if place not in allowed and not deactivated(place):
                    return True

    for targets, count, ratio in ((False, "text_runs", "text_coverage"), (True, "targets", "target_coverage")):
        measured = _measurements(after, targets)
        exempt = 0
        for place in _measurements(before, targets):
            place = moved.get(place, place)
            if place in measured:
                continue
            # A deliberately disabled stub leaves the set of operable targets
            # and its caption is exempt. No unrelated sample can disappear.
            if not (place in retired if targets else deactivated(place)):
                return True
            exempt += 1
        if new.get(count, 0) + exempt < old.get(count, 0):
            return True
        if not exempt and old.get(ratio) is not None and (new.get(ratio) is None or new[ratio] < old[ratio]):
            return True
    return False


def _failed_rules(report: dict[str, Any]) -> set[str]:
    return {
        str(row["rule"]) for row in report.get("findings") or ()
        if row.get("status") == "FAIL" and row.get("rule")
    }


def _delta_summary(before: dict[str, Any], after: dict[str, Any]) -> dict[str, Any]:
    fail_before, review_before, unknown_before = _score(before)
    fail_after, review_after, unknown_after = _score(after)
    resolved = _failed_rules(before)
    for row in after.get("findings") or ():
        if row.get("status") in ("FAIL", "REVIEW", "UNKNOWN"):
            resolved.discard(row.get("rule"))
    return {
        "fail_before": fail_before,
        "fail_after": fail_after,
        "review_before": review_before,
        "review_after": review_after,
        "unknown_before": unknown_before,
        "unknown_after": unknown_after,
        "resolved_rules": sorted(resolved),
        "remaining_rules": sorted(_failed_rules(after)),
    }


def _split_selectors(places: list[str], affected: set[str]) -> list[list[str]]:
    """Try the unaffected selectors first; bisect when a regression has no local culprit."""
    if len(places) < 2:
        return []
    if affected:
        rest = [p for p in places if p not in affected]
        if rest and len(rest) < len(places):
            return [rest, [p for p in places if p in affected]]
    mid = len(places) // 2
    return [places[:mid], places[mid:]]


async def run_before_after_async(
    browser,
    source,
    bounds: dict[str, Any],
    *,
    pixels: bool = True,
    ax: bool = False,
    full_page: bool = True,
    max_shot_height: int = 4800,
    shot_format: str = "webp",
    keyboard: bool = False,
    max_passes: int = 3,
    proposals: Iterable[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Try reviewed groups in order, then re-measure mechanical patches.

    Even an empty proposal list reserves semantic decisions for the reviewer.
    Omitting it retains the generic preview's full set of heuristics.
    """
    url, body, read = source
    asset_cache: dict[tuple[str, str], bytes] = {}

    def cached_read(req_url: str, mime: str, limit: int) -> bytes:
        key = (req_url, mime)
        if key not in asset_cache:
            asset_cache[key] = read(req_url, mime, limit)
        return asset_cache[key]

    cached_source = (url, body, cached_read)

    async def measure(
        steps: list[tuple[str | None, str | None]] | None = None,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        changes: dict[str, Any] = {}
        report = await pagecheck._inspect(
            browser,
            cached_source,
            bounds,
            pixels=pixels,
            ax=ax,
            screenshot=True,
            full_page=full_page,
            max_shot_height=max_shot_height,
            shot_format=shot_format,
            inject_steps=steps,
            inject_result=changes,
            keyboard=keyboard,
        )
        return report, changes

    before, baseline = await measure()
    before_shot = before.pop("_screenshot", None)
    before_size = before.pop("_screenshot_size", None) or (1280, 800)
    shot_mime = before.pop("_screenshot_mime", "image/png")

    current = before
    applied_steps: list[tuple[str | None, str | None]] = []
    accepted_actions: list[dict[str, Any]] = []
    rejected: list[dict[str, str]] = []

    async def try_patch(
        css: str, js: str, actions: list[dict[str, Any]], *, affected: set[str] | None = None,
    ) -> str | None:
        """Replay accepted work plus one atomic candidate; commit only on strict progress."""
        nonlocal current, baseline
        step = (js or None, css or None)
        cand, changes = await measure([*applied_steps, step])
        if changes.get("collision"):
            return "Patch marker collision."
        if changes.get("lost"):
            return "Lost selector, leaf text target or tracked node."

        moved = changes.get("moved", {})
        new_risks = _risks(cand, {}, changes.get("overlap_pairs", ())) - _risks(
            current, moved, baseline.get("overlap_pairs", ())
        )
        if new_risks:
            if affected is not None:
                original = {new: old for old, new in moved.items()}
                affected.update(_base_selector(original.get(p, p)) for _, p in new_risks if p)
            kind, place = next(iter(new_risks))
            if len(kind) == 2:
                return f"New overlap between {kind[0]} and {kind[1]}."
            status, rule, audit, reason, scheme = kind
            fault = audit or reason or rule
            return f"New {status}: {rule} ({fault}, {scheme}) at {place or 'group'}."
        if _coverage_lost(current, cand, changes):
            return "Lost measurement coverage for text or targets."
        if _score(cand) >= _score(current):
            return "No progress in FAIL, REVIEW or UNKNOWN counts."

        applied_steps.append(step)
        unchanged = set(changes.get("unchanged", ()))
        accepted_actions.extend(
            a for a in actions if not (
                a["selector"] in unchanged and a["rule"] in ("state-dead-controls", "state-semantic-structure")
            )
        )
        current, baseline = cand, changes
        return None

    if proposals is not None:
        for group in proposals:
            patch = reviewed_changes.compile_group(group)
            if not any(
                row.get("rule") == group["rule"] and row.get("status") in ("FAIL", "REVIEW", "UNKNOWN")
                for row in current["findings"]
            ):
                continue
            reason = await try_patch(*patch)
            if reason:
                rejected.append({"rule": group["rule"], "detail": group["detail"], "reason": reason})

    def mechanical(rule: str | None = None, selectors: set[str] | None = None):
        return build_patch(
            current, step=len(applied_steps) + 1, mechanical_only=proposals is not None,
            only_rule=rule, only_selectors=selectors,
        )

    # Each attempt reopens and inspects the whole page. Bound extra inspections
    # across all passes, regardless of the number of findings or controls.
    retries = 10
    for _ in range(max(1, int(max_passes))):
        start = current
        broad = mechanical()
        if not broad[2]:
            break
        implicated: set[str] = set()
        if not await try_patch(*broad, affected=implicated):
            continue

        # Prefer independent ink fixes before layout or structural edits.
        rules = dict.fromkeys(action["rule"] for action in broad[2])
        for rule in sorted(rules, key=lambda r: r != "color-contrast"):
            if not retries:
                break
            patch = mechanical(rule)
            if not patch[2]:
                continue
            if current is start and patch[:2] == broad[:2]:
                affected = implicated
            else:
                affected = set()
                retries -= 1
                if not await try_patch(*patch, affected=affected):
                    continue

            places = list(dict.fromkeys(
                sel for row in current["findings"]
                if row.get("rule") == rule and (proposals is None or _mechanical(row))
                for sel in _places_for(row)
            ))
            pending = _split_selectors(places, affected)
            # Breadth first: one large, difficult rule cannot consume every retry.
            for _ in range(min(4, retries)):
                if not pending:
                    break
                subset = pending.pop(0)
                patch = mechanical(rule, set(subset))
                if not patch[2]:
                    continue
                retries -= 1
                affected = set()
                if await try_patch(*patch, affected=affected):
                    pending.extend(_split_selectors(subset, affected))
                elif pending and baseline.get("moved"):
                    # A label or wrapper may have shifted every later selector.
                    moved = {_base_selector(k): _base_selector(v) for k, v in baseline["moved"].items()}
                    pending = [[moved.get(sel, sel) for sel in group] for group in pending]
        if current is start:
            break

    after = current
    after_shot = after.pop("_screenshot", None) or before_shot
    after_size = after.pop("_screenshot_size", None) or before_size
    after.pop("_screenshot_mime", None)

    return {
        "before_report": before,
        "after_report": after,
        "before_screenshot": before_shot,
        "after_screenshot": after_shot,
        "before_size": tuple(before_size),
        "after_size": tuple(after_size),
        "screenshot_mime": shot_mime,
        "patch_css": "\n\n".join(css for _, css in applied_steps if css),
        "actions": accepted_actions,
        "rejected": rejected,
        "delta": _delta_summary(before, after),
    }
