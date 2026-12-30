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
from itertools import chain
import json
import re
from typing import Any

import intent
import pagecheck
import policy
import repair_visual
import reviewed_changes


_NODE_SUFFIX = re.compile(r"\s+\[childNodes\[\d+\]\]$")
_POSITIONAL = re.compile(r"html(?: > :nth-child\(\d+\))+")
_HEX_RE = re.compile(r"^#([0-9a-fA-F]{6}|[0-9a-fA-F]{8})$")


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
    projection: float = policy.LIMITS["ui_ratio"],
    margin: float = 0.25,
) -> str | None:
    """Meet the text floor in sRGB and the separate projected luminance floor."""
    fg_rgba = _parse_hex(fg_hex)
    bg_rgb = composite_background(bg_layers)
    if fg_rgba is None or bg_rgb is None:
        return None
    fg_rgb = _composite(fg_rgba, bg_rgb)

    def ok(rgb: tuple[float, float, float], extra: float = 0) -> bool:
        return (contrast_ratio(rgb, bg_rgb) >= target_ratio + extra
                and protan_contrast_ratio(rgb, bg_rgb) >= projection + extra)

    if ok(fg_rgb):
        return None

    bg_lum = relative_luminance(bg_rgb)
    primary = (0.0, 0.0, 0.0) if bg_lum >= 0.18 else (255.0, 255.0, 255.0)
    alt = (255.0, 255.0, 255.0) if primary == (0.0, 0.0, 0.0) else (0.0, 0.0, 0.0)
    if not ok(primary) and not ok(alt):
        return None
    anchor = primary if ok(primary) else alt

    lo, hi = 0.0, 1.0
    best = anchor
    for _ in range(24):
        mid = (lo + hi) / 2.0
        cand = tuple(fg_rgb[i] + (anchor[i] - fg_rgb[i]) * mid for i in range(3))
        if ok(cand, margin):
            best = cand
            hi = mid
        else:
            lo = mid

    r, g, b = (max(0, min(255, int(round(c)))) for c in best)
    step = -1 if anchor == (0.0, 0.0, 0.0) else 1
    while not ok((r, g, b)):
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
    projection: float = policy.LIMITS["ui_ratio"],
    margin: float = 0.25,
) -> tuple[str | None, str | None]:
    """Try changing just the foreground, then the backing if both floors require it."""
    bg_rgb = composite_background(bg_layers)
    fg_rgba = _parse_hex(fg_hex)
    if bg_rgb is None or fg_rgba is None:
        return (None, None)
    fg_rgb = _composite(fg_rgba, bg_rgb)
    if contrast_ratio(fg_rgb, bg_rgb) >= target_ratio and protan_contrast_ratio(fg_rgb, bg_rgb) >= projection:
        return (None, None)

    fixed_fg = solve_protan_contrast_color(fg_hex, bg_layers, target_ratio, projection=projection, margin=margin)
    if fixed_fg:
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

    def ok_bg(rgb: tuple[float, float, float], extra: float = 0) -> bool:
        return (contrast_ratio(anchor_fg, rgb) >= target_ratio + extra
                and protan_contrast_ratio(anchor_fg, rgb) >= projection + extra)

    lo, hi = 0.0, 1.0
    best = bg_anchor
    for _ in range(24):
        mid = (lo + hi) / 2.0
        cand = tuple(bg_rgb[i] + (bg_anchor[i] - bg_rgb[i]) * mid for i in range(3))
        if ok_bg(cand, margin):
            best = cand
            hi = mid
        else:
            lo = mid

    br, bg_g, bb = (max(0, min(255, int(round(c)))) for c in best)
    step = 1 if bg_anchor == (255.0, 255.0, 255.0) else -1
    while not ok_bg((br, bg_g, bb)):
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
    layers = [layers] if isinstance(layers, str) else layers
    for index, layer in enumerate(layers):
        color = _parse_hex(layer)
        if color is None or index == 0 and color[3] != 1:
            return False
    return True


def _protected_sites(report: dict[str, Any]) -> set[str]:
    """Keep the actual sites, not a whole rule, out of unrelated edits."""
    protected = {
        sel for row in report.get("findings") or ()
        if intent.disposition(row) in ("intentional", "exempt")
        or row.get("review") in ("inactive", "aria-disabled", "decoration")
        for sel in _places_for(row)
    }
    for run in (report.get("observations") or {}).get("pixel_runs") or ():
        if run.get("review") in ("inactive", "aria-disabled", "decoration"):
            protected.add(_base_selector(run["where"]))
    return protected


def _mechanical(row: dict[str, Any], mechanical_only: bool) -> bool:
    """Require a measured defect and a correction that doesn't choose meaning."""
    disposition = intent.disposition(row)
    if disposition in ("intentional", "exempt") or row.get("status") not in ("FAIL", "REVIEW"):
        return False
    if row.get("unless") or row.get("review") or row.get("reason"):
        return False
    rule, audit = row.get("rule"), row.get("audit")
    if rule == "color-contrast":
        return (disposition == "violation" and bool(row.get("foreground"))
                and _known_background(row.get("background") or row.get("worst_bg")))
    if rule == "state-target-size":
        # A grouped minimum describes only the smallest of several possible
        # sentence links. Never apply that minimum to the whole group.
        return ("count" not in row and not row.get("places") and not audit
                and 0 < min(row.get("w", 0), row.get("h", 0)) < row.get("limit", 0))
    if rule == "type-user-scaling":
        return (bool(row.get("overflow_px")) or audit == "text-zoom-clipped"
                or not mechanical_only and audit == "meta-viewport")
    if rule == "type-spacing-override":
        return audit == "text-spacing-clipped"
    if rule == "color-protan-contrast":
        return audit == "protan-contrast-drop" and "protan_ratio" in row
    return disposition == "violation" and (rule, audit) in {
        ("state-semantic-structure", "nested-interactive"),
        ("color-not-alone", "link-in-text-block"),
        ("state-focus-visible", "focus-not-visible"),
    }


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

    protected = _protected_sites(report)
    # A null sampled_square alone can mean the sampler never ran the probe.
    failed_squares = {
        t["where"]: t["minimum_px"] for t in obs.get("targets") or ()
        if t.get("square_failed") is True
    }
    # A projection warning groups runs, possibly with different text floors.
    run_index = {}
    if any(f.get("rule") == "color-protan-contrast" for f in findings):
        run_index = {
            (_scheme_of(run), run["where"]): run for run in text_runs
            if run.get("minimum_ratio") and _known_background(run.get("background"))
        }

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
        action = {"rule": rule_id, "selector": selector, "action": "css", "detail": detail, "declaration": decl}
        if media:
            action["media"] = media
        actions.append(action)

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

    need_viewport_meta = False
    overflow_places: list[str] = []

    # Filter operations, not the report: bindings still need all measured
    # nodes and both schemes, including those outside a fallback subset.
    for row in findings:
        rid = str(row.get("rule") or "")
        if only_rule is not None and rid != only_rule:
            continue
        if not _mechanical(row, mechanical_only):
            continue
        audit = row.get("audit")
        scheme = _scheme_of(row)
        places = [
            sel for sel in _places_for(row)
            if sel not in protected and (only_selectors is None or sel in only_selectors)
        ]
        if not places and (only_selectors is not None or audit != "meta-viewport"):
            continue

        if rid == "color-contrast":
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

        elif rid == "color-protan-contrast":
            for path in row.get("places") or [row["where"]]:
                sel = _base_selector(path)
                run = run_index.get((scheme, path))
                if not run or sel not in places:
                    continue
                limit = run["minimum_ratio"]
                fg, bg = run["foreground"], run["background"]
                projection = row["limit"]
                fixed_fg, fixed_bg = solve_protan_pair(fg, bg, limit, projection=projection)
                eff_bg = [fixed_bg] if fixed_bg else bg
                if fixed_fg:
                    record_contrast(
                        scheme,
                        sel,
                        fixed_fg,
                        eff_bg,
                        f"Adjust {scheme}-scheme ink from {fg} to {fixed_fg} (sRGB {limit:g}:1, protanopia {projection:g}:1).",
                        is_protan=True,
                    )
                if fixed_bg:
                    # The nearest opaque ancestor can back many other runs.
                    # Restrict the fill to this measured text element.
                    add_css(sel, f"background-color: {fixed_bg} !important; transition: none !important;",
                            rid, f"Adjust {scheme}-scheme backing fill to {fixed_bg} for protanopia.",
                            media=scheme_media(scheme))

        elif rid == "color-not-alone":
            for sel in places:
                add_css(
                    sel,
                    "text-decoration: underline !important; text-underline-offset: 0.15em !important;",
                    "color-not-alone",
                    "Add persistent underline cue to inline link.",
                )

        elif rid == "state-target-size" and include_target_sizes:
            for sel in places:
                limit = row["limit"]
                if sel in excluded_targets or failed_squares.get(sel) != limit:
                    continue
                dom_ops.append({"op": "size_target", "selector": sel, "limit": limit})
                actions.append({
                    "rule": rid,
                    "selector": sel,
                    "action": "dom",
                    "detail": f"Expand the measured target to at least {limit:g} × {limit:g} CSS px.",
                })

        elif rid == "state-focus-visible":
            focus_color = "#f8fafc" if scheme == "dark" else "#0f172a"
            for sel in places:
                add_css(
                    f"{sel}:focus, {sel}:focus-visible",
                    f"outline: 2px solid {focus_color} !important; outline-offset: 2px !important;",
                    rid,
                    "Restore visible keyboard focus ring on control.",
                    media=scheme_media(scheme),
                )

        elif rid == "type-user-scaling":
            if audit == "meta-viewport":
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

        elif rid == "state-semantic-structure":
            for sel in places:
                dom_ops.append({"op": "fix_nested_interactive", "selector": sel})
                actions.append({
                    "rule": "state-semantic-structure",
                    "selector": sel,
                    "action": "dom",
                    "detail": "Move nested interactive control immediately after its interactive ancestor.",
                })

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
            "detail": "Remove the viewport zoom restriction while retaining other viewport settings.",
        })

    for sel in dict.fromkeys(overflow_places):
        add_css(
            sel,
            "max-width: 100% !important; min-width: 0 !important; flex-wrap: wrap !important; "
            "overflow-wrap: anywhere !important;",
            "type-user-scaling",
            "Wrap and constrain overflowing element inside 320 px viewport.",
            media="(max-width: 480px)",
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
    moves_nodes = any(op["op"] == "fix_nested_interactive" for op in dom_ops)
    tracked = sorted(_tracked_places(report)) if moves_nodes else []
    js_patch = binding + f"""
  const ops = {json.dumps(dom_ops)};
  const unchanged = [];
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
  const resolved = ops.map(op => [op, document.querySelector(op.selector)]);
  for (const [op, el] of resolved) {{
    if (!el) return {{lost: true}};
    if (op.op === 'fix_viewport') {{
      const meta = document.querySelector('meta[name=viewport i]');
      if (!meta) return {{lost: true}};
      meta.content = meta.content.split(/[,;]/).filter(part =>
        !/^\\s*(?:maximum-scale|user-scalable)\\s*=/i.test(part)).join(',');
    }} else if (op.op === 'size_target') {{
      if (getComputedStyle(el).display === 'inline')
        el.style.setProperty('display', 'inline-block', 'important');
      el.style.setProperty('min-width', op.limit + 'px', 'important');
      el.style.setProperty('min-height', op.limit + 'px', 'important');
    }} else if (op.op === 'fix_nested_interactive') {{
      const outer = el.parentElement;
      // Only detach a direct, non-submitting button from a link that
      // retains its own text. Never infer roles, labels or destinations.
      if (!(outer && outer.matches('a[href]') && el.matches('button[type=button i]') &&
          Array.from(nodes.call(outer)).some(
            n => n.nodeType === Node.TEXT_NODE && n.nodeValue.trim()))) {{
        unchanged.push(op.selector);
        continue;
      }}
      const ref = outer.nextSibling;
      if (getComputedStyle(outer).display === 'inline') {{
        outer.parentNode.insertBefore(document.createTextNode(' '), ref);
      }}
      outer.parentNode.insertBefore(el, ref);
    }}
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
  return {{moved, unchanged}};
}})()"""
    return patch_css, js_patch, actions


def _occurrences(row, identical_dark):
    """An identical dark flat measurement shares a display row, not a site."""
    scheme = _scheme_of(row)
    for place in row.get("places") or (row.get("where") or "document",):
        yield scheme, place
    if (scheme == "light" and row.get("rule") == "color-contrast" and "ratio" in row
            and row["where"] in identical_dark):
        yield "dark", row["where"]


def _score(report: dict[str, Any]) -> tuple[int, int, int]:
    counts = report.get("counts") or {}
    return int(counts.get("FAIL", 0)), int(counts.get("REVIEW", 0)), int(counts.get("UNKNOWN", 0))


def _actionable(row):
    """A missing observation or a preserved exception is not a repair target."""
    return row["status"] == "FAIL" or (
        row["status"] == "REVIEW" and intent.disposition(row) == "unresolved"
        and row.get("reason") != "skipped"
        and row.get("observed") != "keyboard interaction not exercised"
    )


def _issue(row, scheme):
    cause = row.get("audit") or row.get("reason") or row.get("review")
    if not cause and row["rule"] == "type-user-scaling":
        cause = next((key for key in ("zoom_overflow", "overflow_px", "out_of_reach", "phone_px") if key in row), "clipped")
    return row["status"], row["rule"], cause, scheme, row.get("state", "initial"), row.get("review")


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


def _risks(report: dict[str, Any], moved: dict[str, str], overlap_pairs=(), identical_dark=()) -> Counter:
    """Compare individual sites, not just totals or grouped rule IDs."""
    risks = Counter()
    for pair in overlap_pairs:
        peers = tuple(sorted(moved.get(p, p) for p in pair))
        for place in peers:
            risks[peers, place] += 1
    for row in report.get("findings") or ():
        if row["status"] != "UNKNOWN" and not _actionable(row):
            continue
        for scheme, place in _occurrences(row, identical_dark):
            kind = _issue(row, scheme)
            risks[kind, moved.get(place, place)] += 1
        # Multiple overlapping pairs can involve the same set of controls.
        if row["rule"] == "space-no-overlap" and row.get("count"):
            risks[kind, None] += row["count"]
    return risks


def _coverage_lost(before: dict[str, Any], after: dict[str, Any], baseline: dict[str, Any], changes: dict[str, Any]) -> bool:
    old, new = before["counts"], after["counts"]
    if old.get("complete") and not new.get("complete"):
        return True
    if any(new.get(k, 0) > old.get(k, 0) for k in ("UNKNOWN", "text_unmeasured", "targets_unmeasured")):
        return True

    moved = changes.get("moved", {})

    # An unrelated layout edit can remove an intentional overlap or hide
    # previously sampled text. Keep the scheme, state, audit and disposition.
    def exceptions(report, paths):
        preserved, skipped = Counter(), Counter()
        for row in report.get("findings", ()):
            if intent.disposition(row) in ("intentional", "exempt"):
                bucket = preserved
            elif row.get("reason") == "skipped":
                bucket = skipped
            else:
                continue
            for place in row.get("places") or (row["where"],):
                bucket[intent.finding_key(row, where=paths.get(place, place))] += 1
        return preserved, skipped

    keep, allowed = exceptions(before, moved)
    kept, skipped = exceptions(after, {})
    if not keep <= kept or not skipped <= allowed:
        return True

    for state, sample in before.get("samples", {}).items():
        current = after.get("samples", {}).get(state, {})
        if current.get("targets", -1) < sample["targets"] or any(
            current.get("text", {}).get(scheme, -1) < n for scheme, n in sample["text"].items()
        ):
            return True
    if len(changes.get("controls", ())) < len(baseline.get("controls", ())):
        return True
    if any(moved.get(p, p) not in changes["unnamed"] for p in baseline.get("unnamed", ())):
        return True

    # The public report merges equal light/dark runs and counts paths once.
    # A hidden dark run can therefore disappear without changing any total.
    direct = baseline.get("ink", {})
    for scheme, p in baseline["sampled_text"]:
        key = scheme, moved.get(p, p)
        if key not in changes["sampled_text"]:
            return True
        # An unclassified run still counts towards coverage, but can no
        # longer establish whether active text meets its applicable floor.
        if (scheme, p) in direct and key not in changes["ink"]:
            return True
    targets = changes["targets"] if "targets" in changes else _measurements(after, True)
    previous = baseline["targets"] if "targets" in baseline else _measurements(before, True)
    if any(moved.get(p, p) not in targets for p in previous):
        return True
    for count, ratio in (("text_runs", "text_coverage"), ("targets", "target_coverage")):
        if new.get(count, 0) < old.get(count, 0):
            return True
        if old.get(ratio) is not None and (new.get(ratio) is None or new[ratio] < old[ratio]):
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


def _contrast_readings(report, capture):
    """Expand a shared display row only when both themes were actually sampled."""
    obs = report["observations"]
    for row in obs["text_runs"]:
        if row["minimum_ratio"] is None:
            continue
        yield row["scheme"], row["where"], row["ratio"], row["minimum_ratio"], "flat"
        if row["scheme"] == "light" and row["where"] in capture["identical_dark"]:
            yield "dark", row["where"], row["ratio"], row["minimum_ratio"], "flat"
    for row in obs.get("pixel_runs", ()):
        if pagecheck._direct_pixel(row):
            yield row["scheme"], row["id"], row["min_ratio"], row["limit"], "pixel"


def _contrast_samples(before, baseline):
    """Track the smallest ratio relative to its floor per theme, even without a fault."""
    samples = {}
    for scheme, path, ratio, limit, method in _contrast_readings(before, baseline):
        previous = samples.get(scheme, {}).get("before")
        if previous is None or ratio * previous["limit"] < previous["ratio"] * limit:
            samples[scheme] = dict(scheme=scheme, where=path, after=None,
                                   before=dict(ratio=ratio, limit=limit, method=method))
    return samples


def _remeasured(paths, after, capture):
    """Only tracked locations with a comparable final reading, never a solver prediction."""
    if not paths:
        return []
    originals = {(scheme, path): original for (scheme, original), path in paths.items()}
    readings = {}
    for scheme, path, ratio, limit, method in _contrast_readings(after, capture):
        key = scheme, path
        if key not in originals or key not in capture["sampled_text"]:
            continue
        # A scrolled run may have both flat and pixel observations. Don't
        # select a passing one if another missed its applicable threshold.
        previous = readings.get(key)
        if previous is None or ratio * previous["limit"] < previous["ratio"] * limit:
            readings[key] = dict(where=originals[key], scheme=scheme, ratio=float(ratio), limit=float(limit), method=method)
    return list(readings.values())


def _screenshots(before, after):
    """Only an unchanged preview shares the original capture."""
    def take(report):
        data = report.pop("_screenshot", None)
        size = report.pop("_screenshot_size", None)
        return data, tuple(size) if data and size else None, report.pop("_screenshot_mime", None)

    original = take(before)
    current = original if after is before else take(after)
    return dict(before_screenshot=original[0], after_screenshot=current[0],
                before_size=original[1], after_size=current[1], screenshot_mime=original[2] or current[2])


def _rule_sites(report, rule, identical_dark):
    """Bind the reviewed selector to actual occurrences, not a grouped row."""
    return {
        (_issue(row, scheme), place): row for row in report["findings"]
        if row["rule"] == rule and _actionable(row) and row.get("state", "initial") == "initial"
        for scheme, place in _occurrences(row, identical_dark)
    }


def _verified_site(row, scheme, place, report, capture, via_image):
    """Require the corresponding measurement, not just a missing warning."""
    rule, audit = row["rule"], row.get("audit")
    obs = report["observations"]
    if via_image:
        return place in capture["alternatives"] and (audit == "image-alt" or place in capture["boxes"])
    if rule in ("color-contrast", "color-protan-contrast"):
        key = scheme, place
        if not capture["ink"].get(key):
            # Only a previously ambiguous flat glyph can use this witness.
            # Never turn a lost direct reading into a successful repair.
            return (rule == "color-contrast" and row["status"] == "REVIEW" and row.get("review") == "symbol"
                    and "text_limit" in row and key in capture["sampled_text"] and key in capture["symbol_ink"])
        if rule == "color-contrast":
            return True
        # Losing the red-dominance trigger is not a measurement of the
        # projected contrast. Use the observed pair, never the CSS proposal.
        source = "light" if scheme == "dark" and place in capture["identical_dark"] else scheme
        for run in obs["text_runs"]:
            if run["scheme"] == source and run["where"] == place and run["minimum_ratio"] is not None:
                bg = composite_background(run["background"])
                fg = _composite(_parse_hex(run["foreground"]), bg)
                return protan_contrast_ratio(fg, bg) >= row["limit"]
        return False
    if rule == "state-target-size":
        target = capture["boxes"].get(place)
        return (target is not None and target["hit"] and target["minimum_px"] is not None
                and max(min(target["w"], target["h"]), target.get("sampled_square") or 0) >= target["minimum_px"])
    if rule == "type-optical-centre":
        return capture["boxes"].get(place, {}).get("label_alignment", {}).get("status") == "within"
    if rule == "type-language":
        return obs.get("page", {}).get("language") is True
    if audit == "document-title":
        return obs.get("page", {}).get("title") is True
    if audit == "meta-viewport":
        return obs.get("page", {}).get("zoom_locked") is False
    if rule == "type-user-scaling":
        return {"reflow", "zoom"} <= obs.get("layout", {}).keys()
    if rule == "type-spacing-override":
        return "spacing" in obs.get("layout", {})
    # The same markup probe ran against the guarded site. For controls,
    # require an observed target too, so suppressing the control cannot win.
    if rule in ("state-accessible-names", "state-forms", "state-keyboard", "state-dead-controls",
                "state-link-purpose", "state-label-in-name"):
        return place in capture["boxes"]
    if place == "document":
        return bool(audit and obs.get("page"))
    if _NODE_SUFFIX.search(place):
        return (scheme, place) in capture["sampled_text"]
    # Containers (e.g. a numeric column) can own several measured runs
    # without having text of their own. Don't credit a vanished subtree.
    if place in capture["anchors"] or place in capture["boxes"] or place in obs["element_boxes"]:
        return True
    prefix = place + " "
    return any(theme == scheme and path.startswith(prefix) for theme, path in capture["sampled_text"])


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
    archive=None,
) -> dict[str, Any]:
    """Try reviewed groups in order, then re-measure mechanical patches.

    Only a reviewed group may supply copy, semantics or product decisions.
    In reviewed previews mechanical follow-ups never rewrite viewport metadata.
    The optional archive collector receives only previously read assets and
    accepted steps, after both sides have been measured independently.
    """
    verify = proposals is not None or archive is not None
    groups = [(group, reviewed_changes.compile_group(group)) for group in proposals] if proposals is not None else ()
    # If a proposal introduces a theme, visit it on the original page too.
    force_dark = any(pagecheck._DARK.search(patch[0]) for _, patch in groups)
    url, body, read = source
    asset_cache: dict[tuple[str, str], bytes | None] = {}
    new_resource = False

    def cached_read(req_url: str, mime: str, limit: int) -> bytes:
        key = (req_url, mime)
        if key not in asset_cache:
            asset_cache[key] = None  # A refusal is part of the baseline too.
            asset_cache[key] = read(req_url, mime, limit)
        data = asset_cache[key]
        if data is None:
            raise ValueError("Resource unavailable in the original capture")
        return data

    def replay_read(req_url: str, mime: str, limit: int) -> bytes:
        nonlocal new_resource
        if (req_url, mime) not in asset_cache:
            new_resource = True
            raise ValueError("Resource not in the original capture")
        return cached_read(req_url, mime, limit)

    cached_source = (url, body, cached_read)

    async def measure(
        steps: list[tuple[str | None, str | None]] | None = None,
        *, pictures=(),
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        nonlocal new_resource
        new_resource = False
        changes: dict[str, Any] = {"identical_dark": set()}
        if verify:
            changes.update(shots={}, anchors={})
            if steps:
                changes.update(symbol_ink=set(), review_pictures=pictures)
        report = await pagecheck._inspect(
            browser,
            cached_source,
            bounds,
            pixels=pixels,
            ax=ax,
            screenshot=True,
            visuals=changes.get("shots"),
            force_dark=force_dark,
            full_page=full_page,
            max_shot_height=max_shot_height,
            shot_format=shot_format,
            inject_steps=steps,
            inject_result=changes,
            keyboard=keyboard or archive is not None,
        )
        if verify:
            frames = changes["shots"].setdefault("initial", {})
            for scheme in report["samples"]["initial"]["text"]:
                frames.setdefault(scheme, (None, None))
            if not report.get("_screenshot_mime") or frames.get("light") != (
                report.get("_screenshot"), report.get("_screenshot_size")
            ):
                frames["light"] = (None, None)
            changes["boxes"] = {t["where"]: t for t in report["observations"]["targets"]}
            ink = changes["ink"] = {}
            for scheme, path, ratio, limit, _ in _contrast_readings(report, changes):
                key = scheme, path
                if key in changes["sampled_text"] and key not in changes["indirect"]:
                    ink[key] = ink.get(key, True) and ratio >= limit
        return report, changes

    before, baseline = await measure()
    initial = baseline
    visuals = None
    if verify:
        cached_source = (url, body, replay_read)

    async def compare(start, finish):
        return await repair_visual.compare(browser, start["shots"], finish["shots"], mime=before.get("_screenshot_mime"))

    contrast_paths = {
        (scheme, path): path for row in before["findings"]
        if row["status"] == "FAIL" and row["rule"] == "color-contrast" and ("ratio" in row or "min_ratio" in row)
        for scheme, path in _occurrences(row, baseline["identical_dark"])
    }
    if archive is not None:
        samples = _contrast_samples(before, baseline)
        faults = set(contrast_paths)
        for scheme, sample in samples.items():
            contrast_paths[scheme, sample["where"]] = sample["where"]

    current = before
    applied_steps: list[tuple[str | None, str | None]] = []
    applied_css: list[str] = []
    accepted_actions: list[dict[str, Any]] = []
    rejected: list[dict[str, str]] = []
    verified_sites = []

    async def try_patch(
        css: str, js: str, actions: list[dict[str, Any]], *, affected: set[str] | None = None,
    ) -> str | None:
        """Replay accepted work plus one atomic candidate; commit only on strict progress."""
        nonlocal current, baseline, visuals
        authored = actions[0].get("source") == "llm"
        rule = actions[0]["rule"]
        prior_dark = baseline["identical_dark"]
        sites = _rule_sites(current, rule, prior_dark) if authored else {}
        if authored and not sites:
            return "No applicable measured finding remains; missing evidence or an intentional or exempt design is not a fault."
        guarded = reviewed_changes.guarded_step(
            css, js, _protected_sites(current),
            selector=actions[0]["selector"] if authored else None,
            sites=sorted({_base_selector(place) or "document" for _, place in sites}),
        )
        pictures = [path for _, _, path, via_image in verified_sites if via_image]
        pictures.extend(path for (_, path), row in sites.items() if row.get("audit") in ("image-alt", "link-name"))
        cand, changes = await measure([*applied_steps, (guarded, None)], pictures=pictures)
        if new_resource:
            return "Change requested a resource outside the frozen original capture."
        if changes.get("protected"):
            return "Change would alter an inactive, uncertain, exempt or intentional element."
        if changes.get("stale"):
            return "Selector no longer matches an applicable finding of the proposed rule."
        if changes.get("collision"):
            return "Patch marker collision."
        if changes.get("lost"):
            return "Lost selector, leaf text target or tracked node."

        moved = changes.get("moved", {})
        final_dark = changes["identical_dark"]
        existing = _risks(current, moved, baseline["overlap_pairs"], prior_dark)
        remaining = _risks(cand, {}, changes["overlap_pairs"], final_dark)
        new_risks = remaining - existing
        if new_risks:
            if affected is not None:
                original = {new: old for old, new in moved.items()}
                affected.update(_base_selector(original.get(p, p)) for _, p in new_risks if p)
            kind, place = next(iter(new_risks))
            if len(kind) == 2:
                return f"New overlap between {kind[0]} and {kind[1]}."
            status, rule, cause, scheme, *_ = kind
            return f"New {status}: {rule} ({cause or rule}, {scheme}) at {place or 'group'}."
        if _coverage_lost(current, cand, baseline, changes):
            return "Lost direct measurement coverage for text, controls or protected sites."
        # Grouping can leave row counts equal. Require a real occurrence to
        # clear, without buying a new review with a reduction in failures.
        if any(n > old for n, old in zip(_score(cand), _score(current))) or not any(
            place and len(kind) > 2 and kind[0] in ("FAIL", "REVIEW") and (kind, place) not in remaining
            for kind, place in existing
        ):
            return "No progress without worsening FAIL, REVIEW or UNKNOWN counts."

        if verify:
            cleared = []
            if authored:
                matched = set(changes["matched"])
                for (kind, place), row in sites.items():
                    if (kind, place) in remaining or (_base_selector(place) or "document") not in matched:
                        continue
                    # A reference to an empty label can silence a markup
                    # warning. Check the control's actual new name witness.
                    via_image = row.get("audit") == "image-alt"
                    if (row.get("audit") in ("button-name", "aria-command-name", "link-name", "label",
                                             "select-name", "placeholder-only", "aria-input-field-name",
                                             "aria-toggle-field-name", "input-button-name", "input-image-alt")
                            and place not in (changes["unnamed"] if place in baseline["anchors"] else changes["anchors"])):
                        if row["audit"] != "link-name" or place not in changes["alternatives"]:
                            return "No measured name for the reviewed control."
                        via_image = True
                    cleared.append((row, kind[3], place, via_image))
                if not cleared:
                    return "No progress on the proposed rule at the reviewed selector."
            # A later edit can move a repaired node or turn its reading into
            # an exception without introducing a new finding.
            for row, scheme, path, via_image in chain(verified_sites, cleared):
                if not _verified_site(row, scheme, moved.get(path, path), cand, changes, via_image):
                    return f"Missing direct {scheme} measurement for the repaired {row['rule']} site."

            # Authored evidence compares adjacent steps. Mechanical passes
            # need only the original-to-preview comparison, not another replay.
            start = baseline if authored else initial
            compared = await compare(start, changes)
            if not repair_visual.complete(compared):
                return "Incomplete visual comparison: missing or undecodable before/after frame."
            visuals = compared if start is initial else None
            if authored:
                actions[0]["verification"] = {
                    "before": {s: current["counts"][s] for s in ("FAIL", "REVIEW", "UNKNOWN")},
                    "after": {s: cand["counts"][s] for s in ("FAIL", "REVIEW", "UNKNOWN")},
                    "visuals": compared["initial"], "regressions": [],
                }
                verified_sites.extend(cleared)
            if moved:
                verified_sites[:] = [(row, scheme, moved.get(p, p), via) for row, scheme, p, via in verified_sites]

        # A later proposal may introduce another theme. Check the earlier
        # guards there too, not just the last edit on the resulting DOM.
        applied_steps.append((guarded, None))
        if css:
            applied_css.append(css)
        if moved:
            for site, path in contrast_paths.items():
                contrast_paths[site] = moved.get(path, path)
        unchanged = set(changes.get("unchanged", ()))
        accepted_actions.extend(
            a for a in actions if a["selector"] not in unchanged or a["rule"] != "state-semantic-structure"
        )
        current, baseline = cand, changes
        return None

    for group, patch in groups:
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
                if row.get("rule") == rule and _mechanical(row, proposals is not None)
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
                    # Detaching a nested control may shift every later selector.
                    moved = {_base_selector(k): _base_selector(v) for k, v in baseline["moved"].items()}
                    pending = [[moved.get(sel, sel) for sel in group] for group in pending]
        if current is start:
            break

    after = current
    if verify and after is not before and visuals is None:
        # Several authored steps, no mechanical follow-up. Adjacent pairs
        # cannot be added together to describe the original-to-final image.
        visuals = await compare(initial, baseline)
        if not repair_visual.complete(visuals):
            rejected.extend(dict(rule=a["rule"], detail=a["detail"].removeprefix("LLM: "),
                                 reason="Incomplete original-to-final visual comparison.") for a in accepted_actions)
            accepted_actions.clear()
            applied_steps.clear()
            applied_css.clear()
            after = before
    if verify and after is before:
        after, baseline = await measure()
        visuals = await compare(initial, baseline)
    readings = _remeasured(contrast_paths, after, baseline) if after is not before else []
    result = {
        "before_report": before,
        "after_report": after,
        **_screenshots(before, after),
        "remeasured": readings,
        "patch_css": "\n\n".join(applied_css),
        "actions": accepted_actions,
        "rejected": rejected,
        "delta": _delta_summary(before, after),
    }
    if verify:
        result["visuals"] = visuals
        dark = visuals["initial"].get("dark")
        result["dark_screenshots"] = {
            side: capture["shots"]["initial"]["dark"][0]
            for side, capture in (("before", initial), ("after", baseline))
        } if dark and dark["compared_pixels"] else {}
    if archive is not None:
        for row in readings:
            scheme, where = row["scheme"], row["where"]
            if scheme in samples and samples[scheme]["where"] == where:
                samples[scheme]["after"] = {key: row[key] for key in ("ratio", "limit", "method")}
                samples[scheme]["after_where"] = contrast_paths[scheme, where]
        result["remeasured"] = [r for r in readings if (r["scheme"], r["where"]) in faults]
        capture, _ = await archive(browser, cached_source, applied_steps, result)
        capture["contrast_samples"] = list(samples.values())
        result["capture"] = capture
    return result
