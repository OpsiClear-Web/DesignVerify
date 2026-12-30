"""CI/CD reporting helpers: baseline diffing, SARIF 2.1.0 export, and annotated HTML reports."""
from __future__ import annotations

import base64
from collections import Counter, defaultdict, deque
from collections.abc import Iterable
from html import escape
import math
import re
import struct

import intent
import measurement
import pixelcheck


_NODE_SUFFIX = re.compile(r"\s+\[childNodes\[\d+\]\]$")
_SARIF_LEVEL = {"FAIL": "error", "REVIEW": "warning", "UNKNOWN": "note"}
_OPEN_STATUSES = ("failed", "unverified")


def _base_where(where: str | None) -> str:
    if not where:
        return ""
    return _NODE_SUFFIX.sub("", str(where)).strip()


def finding_fingerprint(row: dict, where: str | None = None) -> tuple[str, ...]:
    """CI follows the containing element even if its text nodes move."""
    return intent.finding_key(row, where=_base_where(row.get("where") if where is None else where))


def _places(row: dict):
    return row.get("places") or (row.get("where"),)


def _baseline_keys(doc: dict):
    if isinstance(doc.get("findings"), list):
        groups = ((None, doc),)
    else:
        groups = ((r["status"], r) for r in _ledger_rules(doc) if r.get("status") in _OPEN_STATUSES)
    for status, group in groups:
        if status and not group.get("findings"):
            yield status, str(group.get("id") or "")
        for row in _measurements(group):
            if row.get("rule"):
                for place in _places(row):
                    yield status, finding_fingerprint(row, place)


def apply_baseline(report: dict, baseline_doc: dict) -> dict:
    """Consume each previous occurrence once. Never recalculate the audit verdict."""
    if not isinstance(baseline_doc, dict):
        raise ValueError("Baseline JSON must be an object.")
    remaining = Counter(_baseline_keys(baseline_doc))
    total = remaining.total()
    suppressed = new = 0

    def novel(key):
        nonlocal suppressed, new
        if remaining[key]:
            remaining[key] -= 1
            suppressed += 1
            return False
        new += 1
        return True

    def findings(group, status=None):
        kept = []
        for row in _measurements(group):
            places = _places(row)
            left = [p for p in places if novel((status, finding_fingerprint(row, p)))]
            if not left:
                continue
            if len(left) < len(places):
                # Keep the probe's aggregate observation; only the locations are filtered.
                row = dict(row, where=left[0], places=left)
                if "where_label" in row:
                    row["where_label"] = report.get("names", {}).get(left[0], _base_where(left[0]))
            kept.append(row)
        return kept

    if isinstance(report.get("findings"), list):
        report["findings"] = findings(report)
        tally = Counter(row["status"] for row in report["findings"])
        report.setdefault("counts", {}).update((status, tally[status]) for status in _SARIF_LEVEL)
    elif isinstance(report.get("rules"), list):
        for section in ("rules", "outside_failures"):
            if not report.get(section):
                continue
            kept = []
            for rule in report[section]:
                status = rule.get("status")
                if status not in _OPEN_STATUSES:
                    kept.append(rule)
                elif rule.get("findings"):
                    if rows := findings(rule, status):
                        kept.append(dict(rule, findings=rows))
                elif novel((status, str(rule.get("id") or ""))):
                    kept.append(rule)
            report[section] = kept
    else:
        return report
    report["baseline"] = dict(previous_total=total, suppressed=suppressed, new_count=new, resolved_count=total - suppressed)
    return report


def _ledger_rules(report: dict):
    """Full and section-filtered audits keep measurements under their ledger rules."""
    if isinstance(report.get("findings"), list):
        return
    sections = ("rules", "outside_failures") if isinstance(report.get("rules"), list) else report.get("only", ())
    for key in sections:
        if key in ("rules", "outside_failures", "failed", "unverified", "outside"):
            yield from (rule for rule in report.get(key, ()) if isinstance(rule, dict))


def _measurements(rule: dict):
    for row in rule.get("findings") or ():
        if isinstance(row, dict):
            yield row if row.get("rule") else dict(row, rule=rule.get("id"))


def _assessment(row: dict) -> dict:
    return {"disposition": intent.disposition(row), "disposition_reason": intent.explain(row)}


def _iter_sarif_items(report: dict, rules_meta: dict | None):
    meta_map = rules_meta if isinstance(rules_meta, dict) else (report.get("rules") if isinstance(report.get("rules"), dict) else {})
    if isinstance(report.get("findings"), list):
        for row in report["findings"]:
            if not isinstance(row, dict):
                continue
            rid = row.get("rule", "")
            meta = meta_map.get(rid) or (report.get("rules") if isinstance(report.get("rules"), dict) else {}).get(rid) or {}
            if not isinstance(meta, dict):
                meta = {}
            level = _SARIF_LEVEL.get(row.get("status", "REVIEW"), "note")
            yield rid, level, row.get("observed", ""), row.get("where", ""), meta, row.get("next", ""), _assessment(row)
        return

    # Keep rule-level diagnostics separate from their measurements. For example, a
    # recorded failure can stand even when every measured item is a REVIEW.
    for rule in _ledger_rules(report):
        status = rule.get("status")
        props = {"ledger_status": status}
        # Keep text evidence, not arbitrary probe payloads (e.g. non-finite coordinates).
        measured = [
            {key: str(row[key]) for key in ("rule", "status", "audit", "reason", "where", "state",
                                             "scheme", "observed", "expected", "next") if row.get(key) is not None}
            | _assessment(row)
            for row in _measurements(rule)
        ]
        if measured:
            props["findings"] = measured
        elif status not in _OPEN_STATUSES:
            continue
        level = {"failed": "error", "unverified": "note"}.get(status, "none")
        rid = rule.get("id", "")
        yield rid, level, rule.get("title", ""), rid, rule, rule.get("remedy", ""), props


def to_sarif(report: dict, target: str, *, version: str = "unknown", rules_meta: dict | None = None) -> dict:
    """Convert a DesignVerify check or audit report to strict SARIF 2.1.0 JSON."""
    driver_rules: dict[str, dict] = {}
    results: list[dict] = []

    for rid, level, observed, where, meta, fix, properties in _iter_sarif_items(report, rules_meta):
        if not rid:
            continue
        if rid not in driver_rules:
            props = {}
            for k in ("level", "tier", "axiom", "proof_ceiling"):
                v = meta.get(k)
                if v is None:
                    continue
                if isinstance(v, float) and not math.isfinite(v):
                    continue
                props[k] = v
            entry = {
                "id": rid,
                "name": rid,
                "shortDescription": {"text": str(meta.get("title") or rid)},
                "properties": props,
            }
            if meta.get("url"):
                entry["helpUri"] = meta["url"]
            if fix:
                entry["help"] = {"text": str(fix)}
            driver_rules[rid] = entry

        msg = str(observed or meta.get("title") or rid)
        if where:
            msg = f"{msg} (at {where})"
        results.append({
            "ruleId": rid,
            "level": level,
            **({"kind": "informational"} if level == "none" else {}),
            "properties": properties,
            "message": {"text": msg},
            "locations": [{
                "physicalLocation": {
                    "artifactLocation": {"uri": str(target)},
                },
                "logicalLocations": [{"fullyQualifiedName": str(where or "document"), "kind": "element"}],
            }],
        })

    return {
        "$schema": "https://json.schemastore.org/sarif-2.1.0.json",
        "version": "2.1.0",
        "runs": [{
            "tool": {
                "driver": {
                    "name": "DesignVerify",
                    "version": str(version),
                    "informationUri": "https://opsiclear-web.github.io/DesignVerify/",
                    "rules": [driver_rules[k] for k in sorted(driver_rules)],
                },
            },
            "results": results,
        }],
    }


def _finite_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _image_dimensions(b64_data: str | None, fallback: tuple[int, int] = (1280, 800)) -> tuple[int, int]:
    """Decode PNG IHDR or WebP VP8/VP8L/VP8X dimensions safely without external image libs."""
    if not b64_data or not isinstance(b64_data, str):
        return fallback
    try:
        raw = base64.b64decode(b64_data[:128], validate=False)
    except Exception:
        return fallback
    if len(raw) >= 24 and raw[:8] == b"\x89PNG\r\n\x1a\n" and raw[12:16] == b"IHDR":
        w, h = struct.unpack(">II", raw[16:24])
        if 0 < w <= 20000 and 0 < h <= 20000:
            return int(w), int(h)
    if len(raw) >= 30 and raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
        chunk = raw[12:16]
        if chunk == b"VP8X" and len(raw) >= 30:
            w = 1 + int.from_bytes(raw[24:27], "little")
            h = 1 + int.from_bytes(raw[27:30], "little")
            if 0 < w <= 20000 and 0 < h <= 20000:
                return w, h
        if chunk == b"VP8L" and len(raw) >= 25 and raw[20] == 0x2F:
            bits = int.from_bytes(raw[21:25], "little")
            w = 1 + (bits & 0x3FFF)
            h = 1 + ((bits >> 14) & 0x3FFF)
            if 0 < w <= 20000 and 0 < h <= 20000:
                return w, h
        if chunk == b"VP8 " and len(raw) >= 30 and raw[23:26] == b"\x9d\x01\x2a":
            w, h = struct.unpack("<HH", raw[26:30])
            w, h = w & 0x3FFF, h & 0x3FFF
            if 0 < w <= 20000 and 0 < h <= 20000:
                return w, h
    return fallback


def _same_capture(before: str, after: str) -> bool:
    # Browsers ignore whitespace in base64 data URLs. Avoid decoding two full screenshots.
    if before == after:
        return True
    if any(c in before or c in after for c in " \t\r\n\f"):
        return "".join(before.split()) == "".join(after.split())
    return False


def _box_index(report: dict) -> dict[str, dict]:
    obs = report.get("observations") or {}
    if not isinstance(obs, dict):
        return {}
    boxes: dict[str, dict] = {}
    for bucket in ("text_runs", "targets", "pixel_runs"):
        for item in obs.get(bucket) or ():
            if not isinstance(item, dict):
                continue
            where = item.get("where") or item.get("id")
            if where and all(_finite_number(item.get(k)) for k in ("x", "y", "w", "h")):
                boxes.setdefault(where, item)
                boxes.setdefault(_base_where(where), item)
    elem_boxes = obs.get("element_boxes")
    if isinstance(elem_boxes, dict):
        for where, item in elem_boxes.items():
            if where and isinstance(item, dict) and all(_finite_number(item.get(k)) for k in ("x", "y", "w", "h")):
                boxes.setdefault(where, item)
                boxes.setdefault(_base_where(where), item)
    return boxes


def _build_overlays(
    findings: Iterable[dict | None], boxes: dict[str, dict], view_w: int, view_h: int, *,
    side: str, shared_marks: dict | None = None, slot_offsets: dict | None = None,
) -> dict[int, str]:
    overlays = {}
    color_map = {"FAIL": "#b91c1c", "REVIEW": "#b45309", "UNKNOWN": "#475569"}
    if slot_offsets is None:
        slot_offsets = {}
    for idx, row in enumerate(findings, 1):
        if row is None:
            continue
        status = str(row.get("status") or "UNKNOWN")
        where = str(row.get("where") or "document")
        stroke = color_map.get(status, "#475569")
        box = boxes.get(where) or boxes.get(_base_where(where))
        if not (box and 0 <= box["x"] < view_w and 0 <= box["y"] < view_h and box["w"] > 0 and box["h"] > 0):
            continue
        x, y = max(0.0, float(box["x"])), max(0.0, float(box["y"]))
        w, h = min(float(view_w) - x, float(box["w"])), min(float(view_h) - y, float(box["h"]))
        if shared_marks is not None:
            # One screenshot needs one mark per finding unless the status or location changed.
            mark = (status, x, y, w, h)
            if shared_marks.get(idx) == mark:
                continue
            shared_marks[idx] = mark
        badge_y = max(0.0, y - 18.0)
        pill_w = max(22.0, len(str(idx)) * 7.5 + 8.0)
        slot = (round(x / 8.0), round(badge_y / 8.0))
        offset = slot_offsets.get(slot, 0.0)
        bx = min(float(view_w) - pill_w, x + offset)
        slot_offsets[slot] = offset + pill_w + 2.0
        st_cls = status.lower() if status in color_map else "unknown"
        fill_tint = {"FAIL": "rgba(185,28,28,0.08)", "REVIEW": "rgba(180,83,9,0.07)", "UNKNOWN": "rgba(71,85,105,0.06)"}.get(status, "none")
        overlays[idx] = (
            f'<g class="ann-group ann-{st_cls}" data-status="{st_cls}" data-side="{side}" data-idx="{idx}">'
            f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" '
            f'fill="{fill_tint}" stroke="{stroke}" stroke-width="2.5"/>'
            f'<rect x="{bx:.1f}" y="{badge_y:.1f}" width="{pill_w:.1f}" height="18" fill="{stroke}"/>'
            f'<text x="{bx + pill_w / 2.0:.1f}" y="{badge_y + 13.0:.1f}" fill="#fff" '
            f'font-size="11" font-weight="700" text-anchor="middle">{idx}</text>'
            f'</g>'
        )
    return overlays


def _normalize_findings(report: dict | None) -> list[dict]:
    if not isinstance(report, dict):
        return []
    if isinstance(report.get("findings"), list):
        return [r for r in report["findings"] if isinstance(r, dict)]
    return [row for rule in _ledger_rules(report) for row in _measurements(rule)]


def _ledger_summary(report: dict) -> str:
    """Report evidence gaps without manufacturing findings or dispositions for them."""
    rows = []
    counts = Counter()
    for rule in _ledger_rules(report):
        status = rule.get("status")
        if status not in _OPEN_STATUSES:
            continue
        counts[status] += 1
        rows.append(
            f'<tr><td>{status}</td><td><code>{escape(str(rule.get("id", "")))}</code>'
            f'<br><small>{escape(str(rule.get("tier") or ""))} {escape(str(rule.get("axiom") or ""))}</small></td>'
            f'<td>{escape(str(rule.get("title") or ""))}</td><td>{escape(str(rule.get("remedy") or ""))}</td></tr>'
        )
    if not rows:
        return ""
    return (
        '<details class="card"><summary><strong>Evidence ledger: '
        f'{counts["failed"]} failed, {counts["unverified"]} unverified</strong></summary>'
        '<div style="overflow-x:auto"><table><thead><tr><th>Status</th><th>Rule</th>'
        '<th>Requirement</th><th>Remedy</th></tr></thead>'
        f'<tbody>{"".join(rows)}</tbody></table></div></details>'
    )


def _preview_pairs(before: list[dict], after: list[dict]) -> list[tuple[dict | None, dict | None]]:
    """Reserve exact matches before pairing status changes. Each occurrence is used once."""
    matched = {}
    used = set()
    # A CI baseline follows an element; a preview must not substitute sibling text
    # nodes or a different group of locations just because the first one matches.
    def identity(row):
        return intent.finding_key(row), tuple(_places(row))

    for key in (identity, lambda row: (intent.finding_key(row)[:-2], tuple(_places(row)))):
        pending = defaultdict(deque)
        for j, row in enumerate(after):
            if j not in used:
                pending[key(row)].append(j)
        for i, row in enumerate(before):
            if i not in matched and (candidates := pending.get(key(row))):
                j = candidates.popleft()
                matched[i] = after[j]
                used.add(j)
        if len(used) == min(len(before), len(after)):
            break

    pairs = [(row, matched.get(i)) for i, row in enumerate(before)]
    pairs.extend((None, row) for j, row in enumerate(after) if j not in used)
    return pairs


def _finding_counts(report: dict, findings: list[dict]) -> tuple:
    counts = report.get("counts") or {}
    if not all(status in counts for status in _SARIF_LEVEL) and (findings or isinstance(report.get("findings"), list)):
        tally = Counter(r.get("status") for r in findings)
        return tuple(int(counts.get(status, tally[status])) for status in _SARIF_LEVEL)
    return tuple(int(counts[status]) if status in counts else "not recorded" for status in _SARIF_LEVEL)


def _full_finding_list(report: dict, rows: list[dict], totals: tuple) -> bool:
    """A full list can include evidence gaps; a missing or filtered list isn't an empty sample."""
    listed = report.get("findings")
    if not isinstance(listed, list) or len(listed) != len(rows) or report.get("baseline"):
        return False
    tally = Counter(row.get("status") for row in rows)
    return sum(totals) == len(rows) and all(tally[s] == n for s, n in zip(_SARIF_LEVEL, totals))


def _coverage(sample: dict, measured: str, missing: str) -> str:
    done, lost = sample.get(measured), sample.get(missing)
    if done is None or lost is None:
        return "not recorded"
    return f"{int(done)}/{int(done) + int(lost)}" if done or lost else "none eligible"


def _sample_scope(report: dict, after: dict | None, archive: bool) -> str:
    """Show page evidence separately from the regression filter and audit ledger."""
    def sample(page):
        if page.get("measurement"):
            return page["measurement"]
        if isinstance(page.get("findings"), list) and not page.get("baseline"):
            # Saved reports can contain non-finding entries; use the same rows as the table.
            return measurement.summarize(page, findings=(
                row for row in page["findings"] if isinstance(row, dict) and row.get("status") in _SARIF_LEVEL
            ))
        return None

    original = sample(report)
    if not original:
        if report.get("baseline") and isinstance(report.get("findings"), list):
            return '<p class="meta">Full sample before filtering: not recorded.</p>'
        return ""
    live = (original.get("settings") or {}).get("live")
    mode = "Live capture" if live else "Static capture" if live is False else "Capture"
    if archive:
        mode = "Archived static capture without page scripts or pictures, not the live site"
    elif live is False:
        mode += " without page scripts"
    lines = [f'<p class="meta"><strong>{mode}.</strong> Measured / eligible; skipped text is separate.</p>']
    if report.get("baseline") or not isinstance(report.get("findings"), list):
        totals = " · ".join(f"{key} {int(original['counts'][key])}" for key in _SARIF_LEVEL)
        title = "Full sample before filtering" if report.get("baseline") else "Full sample"
        lines.append(f'<p class="meta"><strong>{title}:</strong> {totals}</p>')

    current = original
    samples = [("Before" if after is not None else "Sample", original)]
    if after is not None:
        current = sample(after)
        samples.append(("Preview", current))
    for label, info in samples:
        if not info or all(info.get(key) is None for key in ("text_runs", "targets", "text_skipped")):
            lines.append(f'<p class="meta">{label}: coverage not recorded.</p>')
            continue
        evidence = "No recorded gaps" if info["complete"] else "Incomplete evidence"
        skipped = info.get("text_skipped")
        lines.append(
            f'<p class="meta"><strong>{label}: {evidence}</strong>'
            f' · Text runs {_coverage(info, "text_runs", "text_unmeasured")}'
            f' · Controls {_coverage(info, "targets", "targets_unmeasured")}'
            f' · Text skipped {int(skipped) if skipped is not None else "not recorded"}</p>'
        )
    if current:
        gaps = [
            escape(str(gap["reason"])) + (f' ({int(gap["count"])})' if gap["count"] > 1 else "")
            for gap in current.get("gaps", ())
        ]
        if gaps:
            lines.append(f'<p class="meta"><strong>Evidence gaps:</strong> {", ".join(gaps)}</p>')
        reviews = [f'{escape(label)}: {int(n)}' for label, n in current.get("reviews", {}).items() if n]
        if reviews:
            lines.append(f'<p class="meta"><strong>REVIEW:</strong> {" · ".join(reviews)}</p>')
    return "".join(lines)


def _contrast_ratio(ratio, limit) -> str:
    # Do not round a failure to the threshold. Here the run's actual floor is known.
    return escape(pixelcheck.shown_ratio(ratio, {"ui_ratio": limit, "text_ratio": limit}))


def _visual_summary(visuals: dict, *, link_shots: bool = True) -> str:
    lines = []
    for scheme, anchor in (("light", "visual-comparison"), ("dark", "dark-comparison")):
        pair = visuals.get(scheme)
        if not pair:
            lines.append(f'<p class="meta">{scheme.title()} preference not sampled.</p>')
            continue
        missing = [side for side in ("before", "after") if not pair.get(side)]
        count, total = pair.get("different_pixels"), pair.get("compared_pixels")
        if missing:
            note = f'{" and ".join(missing)} screenshot unavailable'
        elif type(count) is int and type(total) is int and total > 0 and 0 <= count <= total:
            note = f"{count:,} of {total:,} shared pixels differ"
            if pair["before"].get("size") != pair["after"].get("size"):
                note += "; different sizes, top-left overlap only"
        else:
            note = "pixel comparison unavailable"
        label = scheme.title() + " preference"
        if link_shots and len(missing) < 2:
            label = f'<a href="#{anchor}">{label}</a>'
        lines.append(f'<p class="meta"><strong>{label}:</strong> {note}.</p>')
    return "".join(lines)


def _step_counts(counts: dict | None) -> tuple | None:
    if not isinstance(counts, dict):
        return None
    values = tuple(counts.get(status) for status in _SARIF_LEVEL)
    return values if all(type(n) is int and n >= 0 for n in values) else None


def _step_verification(check: dict | None) -> str:
    if not check:
        return '<p class="meta">Per-change verification unavailable.</p>'
    before, after = _step_counts(check.get("before")), _step_counts(check.get("after"))
    counts = "Finding counts unavailable"
    if before and after:
        counts = " · ".join(f"{s} {b} → {a}" for s, b, a in zip(_SARIF_LEVEL, before, after))
    regressions = check.get("regressions")
    result = "unavailable"
    if isinstance(regressions, list):
        result = f"{len(regressions)} observed" if regressions else "none observed in the sample"
    # Intermediate step images are not the original-to-final screenshots in the curtain.
    return (
        f'<p class="meta"><strong>This change · before → after:</strong> {counts}.</p>'
        f'<p class="meta">Regression check: {result}.</p>'
        + _visual_summary(check.get("visuals") or {}, link_shots=False)
    )


def _tab_comparison(sides) -> str:
    tabs = [side.get("tab") for side in sides]
    steps = [(tab or {}).get("steps", ()) for tab in tabs]
    labels = [
        f'{len(path)} stops ({escape(str(tab["stop"]))})' if tab else "unavailable"
        for tab, path in zip(tabs, steps)
    ]

    def cell(path, index):
        if index >= len(path):
            return "Not observed"
        step = path[index]
        position = f'{step["tag"]} · {step["path"]}'
        visible = "box in view" if step["in_view"] else "box not visible in viewport"
        return f'<code>{escape(position)}</code> · {visible}'

    rows = "".join(
        f'<tr><th scope="row">{i + 1}</th><td>{cell(steps[0], i)}</td><td>{cell(steps[1], i)}</td></tr>'
        for i in range(max(map(len, steps)))
    )
    return (
        '<details class="scope-details">'
        f'<summary>Tab focus path · Before: {labels[0]} · Preview: {labels[1]}</summary>'
        '<p class="meta">Light preference, page scripts off. Positions count children from the HTML root, '
        'starting at 1. A box in view may still be obscured. A position is not a persistent identity.</p>'
        + ('<table><thead><tr><th>Tab</th><th>Before</th><th>Preview</th></tr></thead>'
           f'<tbody>{rows}</tbody></table>' if rows else "") + '</details>'
    )


def _exercise_comparison(sides) -> str:
    def search_state(state):
        panel = "panel visible" if state["panel_visible"] else "panel not visible"
        field = "field visible" if state["field_visible"] else "field not visible"
        focus = "focused" if state["focused"] else "not focused"
        return f"{panel}, {field}, {focus}"

    lines = []
    if any("sqlite_search" in side for side in sides):
        lines.append('<p class="meta"><strong>SQLite Search · separate sandbox</strong> — click the Search link '
                     'with its captured inline handler and defining script enabled. No query entered or sent.</p>')
        for label, side in zip(("Before", "Preview"), sides):
            action = side.get("sqlite_search")
            note = (f'{search_state(action["before"])} → {search_state(action["after"])}'
                    if action else "Search observation unavailable")
            lines.append(f'<p class="meta">{label}: {note}.</p>')
    if any("anchor" in side for side in sides):
        lines.append('<p class="meta"><strong>Local navigation</strong> — focus the third navigation link and press Enter.</p>')
        for label, side in zip(("Before", "Preview"), sides):
            action = side.get("anchor")
            note = "activation observation unavailable"
            if action:
                state = "no matching destination"
                if action["targeted"]:
                    state = "destination in view" if action["in_view"] else "destination targeted but not in view"
                note = f'<code>{escape(str(action["fragment"]))}</code> — {state}'
            lines.append(f'<p class="meta">{label}: {note}.</p>')
    return "".join(lines)


def _capture_evidence(capture: dict, names: dict) -> str:
    """Offline observations are supplementary; never feed them back into static findings."""
    def reading(value):
        if not value:
            return "unavailable"
        ratio, floor = value["ratio"], value["limit"]
        return f'{_contrast_ratio(ratio, floor)} ({escape(str(value["method"]))}, minimum {floor:g}:1)'

    samples = {row["scheme"]: row for row in capture.get("contrast_samples", ())}
    visuals = capture["visuals"]
    ratios = []
    for scheme in ("light", "dark"):
        if scheme not in visuals:
            continue
        sample = samples.get(scheme)
        note = "no direct contrast measurement available"
        if sample:
            label = names.get(sample["where"]) or sample["where"]
            note = (f'<code>{escape(str(label))}</code> · Before: {reading(sample["before"])}'
                    f' · Preview: {reading(sample.get("after"))}')
        ratios.append(f'<p class="meta"><strong>{scheme.title()}:</strong> {note}.</p>')
    sides = [capture["behavior"].get(side, {}) for side in ("before", "after")]
    return (
        '<section class="card" id="capture-evidence"><h2>Offline evidence</h2>'
        f'<p class="meta">Captured {escape(str(capture["collected"]))} · {escape(str(capture["browser"]))}'
        f' · HTML SHA-256 <code>{escape(str(capture["source_sha256"]))}</code></p>'
        '<p class="meta">Before and preview used the same saved inputs. These browser observations cover only '
        'the actions shown. They do not change the static findings or verify the live site.</p>'
        '<h3>Measured contrast</h3><p class="meta">One run per theme: lowest original ratio relative to its '
        'minimum, then the preview reading at that tracked location. See Findings for individual faults.</p>'
        + "".join(ratios) + '<h3>Keyboard and actions</h3>' + _tab_comparison(sides) + _exercise_comparison(sides)
        + '<h3>Screenshot differences</h3>' + _visual_summary(visuals)
        + '<p class="meta">Decoded pixels, excluding annotations. Compression and movement can cause differences. '
          'Nonvisual changes need separate checks.</p></section>'
    )


def _dark_comparison(shots: dict, no_edits: bool) -> str:
    before, after = shots.get("before"), shots.get("after")
    same = before and after and _same_capture(before, after)
    if same:
        pairs = (("Before and preview", before),)
        note = "The two screenshots are identical, shown once."
    else:
        pairs = (("Before", before), ("Preview", after))
        note = "No edits were accepted; differences are capture variation." if no_edits and before and after else ""
    figures = []
    for label, data in pairs:
        image = "Screenshot unavailable"
        if data:
            width, height = _image_dimensions(data)
            image = (f'<img src="data:image/webp;base64,{escape(data)}" alt="{label}, dark preference" '
                     f'width="{width}" height="{height}">')
        figures.append(f'<figure><figcaption>{label}</figcaption>{image}</figure>')
    return (
        '<section class="card" id="dark-comparison"><h2>Dark preference</h2>'
        f'<p class="meta">Separate script-free captures. {note}</p>'
        f'<div class="dark-shots">{"".join(figures)}</div></section>'
    )


def _change_summary(pairs, names, after_names, actions, remeasured) -> str:
    """Group finding deltas, not guessed mappings from edits to changed pixels."""
    reviewed = sum(a.get("source") == "llm" for a in actions)
    groups = defaultdict(lambda: (Counter(), Counter(), []))
    for before, after in pairs:
        for side, row in enumerate((before, after)):
            if not row or row.get("status") not in ("FAIL", "REVIEW"):
                continue
            group = groups[(str(row.get("rule") or ""), str(row.get("scheme") or ""))]
            group[side][row["status"]] += 1
            examples = group[2]
            if len(examples) == 2 or (before and after and before.get("status") == after.get("status")):
                continue
            if intent.disposition(row) in ("exempt", "intentional"):
                continue
            where = row.get("where")
            label = row.get("where_label") or (after_names if side else names).get(where)
            if not label and where and where != "document" and len(where) <= 50:
                label = where
            if not label:
                continue
            example = escape(str(label))
            if len(places := row.get("places") or ()) > 1:
                example += f" ({len(places)} locations)"
            ratio = row.get("ratio", row.get("min_ratio"))
            if (not side and row.get("rule") == "color-contrast" and row.get("status") == "FAIL"
                    and _finite_number(ratio) and _finite_number(row.get("limit"))):
                example += f' {_contrast_ratio(ratio, row["limit"])}'
                if final := remeasured.get((row.get("scheme"), where, row.get("state"))):
                    example += f' → {_contrast_ratio(final["ratio"], final["limit"])}'
            if example not in examples:
                examples.append(example)

    lines = []
    for (rule, scheme), (old, new, examples) in groups.items():
        if old == new:
            continue
        delta = ", ".join(f"{s} {old[s]} → {new[s]}" for s in ("FAIL", "REVIEW") if old[s] != new[s])
        theme = f" · {escape(scheme)}" if scheme else ""
        labels = " — " + ", ".join(examples) if examples else ""
        lines.append(f'<li><code>{escape(rule)}</code>{theme}: {delta}{labels}</li>')
    extra = ""
    if len(lines) > 5:
        extra = (f'<details><summary>{len(lines) - 5} more rule or theme changes</summary>'
                 f'<ul>{"".join(lines[5:])}</ul></details>')
    mechanical = len(actions) - reviewed
    return (
        '<section class="changes"><h2>What changed</h2>'
        f'<p class="meta">Applied in the preview: {reviewed} reviewed group{"s" if reviewed != 1 else ""}'
        f' · {mechanical} mechanical operation{"s" if mechanical != 1 else ""}. '
        'A finding may cover multiple locations.</p>'
        + (f'<ul>{"".join(lines[:5])}</ul>{extra}' if lines else "") + '</section>'
    )


def _finding_cells(row: dict, names: dict, meta_map: dict) -> tuple[str, ...]:
    status = str(row.get("status") or "UNKNOWN")
    status_cls = status.lower() if status in _SARIF_LEVEL else "unknown"
    rid = str(row.get("rule") or "")
    where = str(row.get("where") or "document")
    meta = meta_map.get(rid)
    if not isinstance(meta, dict):
        meta = row
    label = row.get("where_label") or names.get(where, where)
    check = row.get("audit") or row.get("reason")
    context = " · ".join(escape(str(value)) for value in (check, row.get("scheme"), row.get("state")) if value)
    observed = str(row.get("observed") or "")
    expected = str(row.get("expected") or "").strip()
    det_parts = [observed] if observed else []
    if expected and expected.lower() not in observed.lower():
        det_parts.append(f"(limit: {expected})")
    fg, bg = row.get("foreground"), row.get("background")
    if worst := row.get("worst_bg"):
        det_parts.append(f"[{fg} on sampled worst background {worst}]" if fg else f"[sampled worst background {worst}]")
    elif fg and bg:
        bg_text = ", ".join(str(c) for c in bg) if isinstance(bg, list) else str(bg)
        det_parts.append(f"[{fg} on {bg_text}]")
    elif fg:
        det_parts.append(f"[foreground {fg}]")
    places = row.get("places") or ()
    group = f'<br><small>{len(places)} locations</small>' if len(places) > 1 else ""
    disposition = intent.disposition(row)
    assessment = f'<strong>{escape(disposition)}</strong>'
    preserve = disposition in ("intentional", "exempt")
    # Ordinary failures and gaps already show the observation and limit in Detection.
    if preserve or row.get("review") or not observed:
        assessment += f'<br>{escape(intent.explain(row))}'
    next_step = row.get("next") or ("Preserve." if preserve else meta.get("remedy"))
    return (
        f'<span class="badge b-{status_cls}">{escape(status)}</span>',
        f'<code>{escape(rid)}</code><br><small>{escape(str(meta.get("tier") or ""))} {escape(str(meta.get("axiom") or ""))}</small>'
        + (f'<br><small>{context}</small>' if context else ""),
        f'<code class="el-label">{escape(str(label))}</code>{group}',
        escape(" ".join(det_parts)),
        assessment,
        escape(str(next_step or "")),
    )


def _markup_edits(edits: list[dict]) -> str:
    """Describe the actual element changes, not the script used to measure them."""
    items = []
    for edit in edits:
        changes = []
        if tag := edit.get("tag"):
            changes.append(f'change tag to <code>{escape(str(tag))}</code>')
        for name, value in edit.get("set", {}).items():
            changes.append(f'set <code>{escape(str(name))}="{escape(str(value))}"</code>')
        for name in edit.get("remove", ()):
            changes.append(f'remove <code>{escape(str(name))}</code>')
        if "text" in edit:
            changes.append(f'replace text with <code>{escape(str(edit["text"]))}</code>')
        if "leading_text" in edit:
            changes.append(f'replace leading text with <code>{escape(str(edit["leading_text"]))}</code>')
        items.append(f'<li><code>{escape(str(edit["selector"]))}</code>: {"; ".join(changes)}</li>')
    return f'<ul>{"".join(items)}</ul>'


def render_html_report(
    report: dict,
    target: str,
    *,
    screenshot_b64: str | None = None,
    screenshot_size: tuple[int, int] | None = None,
    screenshot_mime: str = "image/png",
    rules_meta: dict | None = None,
    after_report: dict | None = None,
    after_screenshot_b64: str | None = None,
    after_screenshot_size: tuple[int, int] | None = None,
    autofix_meta: dict | None = None,
) -> str:
    """Render a self-contained, offline, XSS-safe annotated HTML report with optional Before/After curtain."""
    meta_map = rules_meta if isinstance(rules_meta, dict) else (report.get("rules") if isinstance(report.get("rules"), dict) else {})
    findings = _normalize_findings(report)
    preview = after_report is not None
    after_findings = _normalize_findings(after_report)
    pairs = _preview_pairs(findings, after_findings) if preview else None
    names = report.get("names") or {}
    after_names = (after_report or {}).get("names") or {}
    after_meta = (after_report or {}).get("rules")
    if not isinstance(after_meta, dict) or isinstance(rules_meta, dict):
        after_meta = meta_map

    shot_w, shot_h = screenshot_size if screenshot_size else _image_dimensions(screenshot_b64)
    after_w, after_h = after_screenshot_size if after_screenshot_size else _image_dimensions(after_screenshot_b64, (shot_w, shot_h))
    stage_w = max(shot_w, after_w) if after_screenshot_b64 else shot_w
    stage_h = max(shot_h, after_h) if after_screenshot_b64 else shot_h
    safe_mime = screenshot_mime if screenshot_mime in ("image/png", "image/webp") else "image/png"

    patch = autofix_meta if preview and isinstance(autofix_meta, dict) else {}
    actions = patch.get("actions") or []
    archive = bool(patch.get("archive"))
    capture = patch.get("capture")
    dark = capture and "dark" in capture["visuals"]
    remeasured = {
        (row["scheme"], row["where"], row.get("state")): row
        for row in patch.get("remeasured") or ()
        if row.get("scheme") in ("light", "dark") and row.get("where")
        and row.get("method") in ("flat", "pixel")
        and _finite_number(row.get("ratio")) and _finite_number(row.get("limit"))
    }
    patch_css = str(patch.get("patch_css") or "").strip()
    no_edits = patch.get("actions") == [] and not patch_css
    llm = patch.get("author") == "llm" or any(a.get("source") == "llm" for a in actions)
    preview_label = "LLM-proposed patch" if llm else "autofix preview"
    has_images = bool(preview and screenshot_b64 and after_screenshot_b64)
    same_image = has_images and _same_capture(screenshot_b64, after_screenshot_b64)
    if same_image:
        after_w, after_h = shot_w, shot_h
    single_preview = same_image or (no_edits and not capture)
    has_curtain = has_images and not single_preview
    shared_marks = {} if same_image else None
    slots = {} if same_image else None
    # A dark-only finding has no corresponding mark on a light screenshot.
    def light_rows(rows):
        for row in rows:
            yield None if dark and row and row.get("scheme") == "dark" else row

    overlays = (
        _build_overlays(light_rows(findings), _box_index(report), shot_w, shot_h, side="before",
                        shared_marks=shared_marks, slot_offsets=slots)
        if screenshot_b64 else {}
    )
    after_overlays = (
        _build_overlays(light_rows(a for _, a in pairs), _box_index(after_report), after_w, after_h, side="after",
                        shared_marks=shared_marks, slot_offsets=slots)
        if has_curtain or same_image else {}
    )
    before_counts = _finding_counts(report, findings)
    after_counts = _finding_counts(after_report, after_findings) if preview else None
    after_listed = preview and _full_finding_list(after_report, after_findings, after_counts)
    comparable = after_listed and _full_finding_list(report, findings, before_counts)
    changed_rows = preview and (before_counts != after_counts or any(b != a for b, a in pairs))
    show_changes = preview and (bool(capture) or not single_preview or changed_rows)

    fail_rules = {str(r.get("rule") or "") for r in findings if r.get("status") == "FAIL" and r.get("rule")}
    # A different audit or location can introduce a FAIL for a previously reviewed rule.
    # Show the rule-level escalation without claiming the two observations are identical.
    escalated_rules = set()
    if show_changes and comparable:
        reviewed = {r["rule"] for r in findings if r.get("rule") and r.get("status") == "REVIEW"}
        failed_after = {r["rule"] for r in after_findings if r.get("rule") and r.get("status") == "FAIL"}
        escalated_rules = (reviewed - fail_rules) & failed_after

    rows_html = []
    original_only = []
    missing_ratios = 0
    dark_faults = {
        (row.get("where"), row.get("state")) for row in findings
        if row.get("scheme") == "dark" and row.get("rule") == "color-contrast" and row.get("status") == "FAIL"
    } if dark else set()
    rows = pairs if preview else ((row, None) for row in findings)
    for idx, (before, after) in enumerate(rows, 1):
        idx_cell = str(idx)
        statuses = []
        before_cells = after_cells = None
        distinguish_sides = has_curtain or (idx in overlays and idx in after_overlays)
        for side, row, annotations in (("before", before, overlays), ("after", after, after_overlays)):
            if row is None:
                continue
            status = str(row.get("status") or "UNKNOWN")
            st_cls = status.lower() if status in _SARIF_LEVEL else "unknown"
            if st_cls not in statuses:
                statuses.append(st_cls)
            if side == "before":
                before_cells = _finding_cells(row, names, meta_map)
            else:
                after_cells = _finding_cells(row, after_names, after_meta)
            if (has_curtain or single_preview) and idx in annotations:
                suffix = f" {side}" if distinguish_sides else ""
                label = side.title() if distinguish_sides else "Show"
                idx_cell += (
                    f'<br><button type="button" class="idx-btn" data-jump-idx="{idx}" data-side="{side}" '
                    f'data-status="{st_cls}" aria-label="Highlight finding {idx}{suffix}">{label}</button>'
                )
            elif preview and not single_preview:
                idx_cell += f'<br><small>{side.title()}</small>'

        cells = before_cells or after_cells
        if before_cells and after_cells:
            cells = [
                b if b == a else f'<strong>Before:</strong> {b or "—"}<br><strong>After:</strong> {a or "—"}'
                for b, a in zip(before_cells, after_cells)
            ]

        preview_td = ""
        if show_changes:
            note = ""
            badge = "open"
            if not comparable and (before is None or after is None):
                change = "Not comparable"
            elif before is None:
                change = "New in preview"
                if after.get("rule") in escalated_rules and after.get("status") == "FAIL":
                    note = "<br>Rule escalated: REVIEW → FAIL"
            elif after is None:
                change = "Original only"
                if before.get("rule") in escalated_rules and before.get("status") == "REVIEW":
                    note = "<br>REVIEW → FAIL in a different finding"
            elif len(statuses) > 1:
                if after.get("status") == "FAIL":
                    badge, change = "fail", "Escalated"
                else:
                    change = "Status changed"
            elif tuple(_places(before)) != tuple(_places(after)):
                change = "Group changed"
            elif intent.disposition(before) != intent.disposition(after):
                change = "Disposition changed"
            elif intent.disposition(after) in ("exempt", "intentional"):
                change = "Preserve"
            else:
                change = "Still open"
            if before and before.get("rule") == "color-contrast" and before.get("status") == "FAIL":
                where, state = before.get("where"), before.get("state")
                reading = remeasured.get((before.get("scheme"), where, state))
                if reading:
                    limit = reading["limit"]
                    ratio = _contrast_ratio(reading["ratio"], limit)
                    note += f'<br>After: {ratio} ({reading["method"]}, minimum {limit:g}:1)'
                elif not after or capture:
                    missing_ratios += 1
                    note += "<br>After ratio unavailable."
                if dark and before.get("scheme") == "light" and (where, state) not in dark_faults:
                    paired = remeasured.get(("dark", where, state))
                    if paired:
                        limit = paired["limit"]
                        ratio = _contrast_ratio(paired["ratio"], limit)
                        note += f'<br>Dark after: {ratio} ({paired["method"]}, minimum {limit:g}:1)'
            preview_td = f'<td><span class="badge b-{badge}">{change}</span>{note}</td>'

        # Group by the remeasurement without changing the screenshot indices.
        group = original_only if preview and after is None else rows_html
        group.append(
            f'<tr data-finding-row="{idx}" data-row-status="{" ".join(statuses)}">'
            f'<td>{idx_cell}</td>'
            + "".join(f"<td>{cell}</td>" for cell in cells)
            + f'{preview_td}</tr>'
        )
    corr_html = ""
    abd = (report.get("diagnosis") or {}).get("abduction") if isinstance(report.get("diagnosis"), dict) else None
    if isinstance(abd, dict):
        hyps = abd.get("hypotheses") or []
        top_hyp = hyps[0] if hyps and isinstance(hyps[0], dict) else None
        cand_map = {
            str(m.get("id")): m
            for m in (abd.get("candidate_mechanisms") or ())
            if isinstance(m, dict) and m.get("id")
        }
        corr_entries = []
        candidates = {
            str(row["rule"]) for row in findings
            if row.get("rule") and intent.disposition(row) not in ("exempt", "intentional")
        }
        if top_hyp and candidates:
            mech_ids = [str(mid) for mid in (top_hyp.get("mechanisms") or ())]
            labels = list(top_hyp.get("labels") or ())
            remedies = list(top_hyp.get("remedies") or ())
            for i, mid in enumerate(mech_ids):
                m = cand_map.get(mid)
                if m:
                    covered = [str(r) for r in (m.get("covered") or ()) if str(r) in candidates]
                    if not covered:
                        continue
                    corr_entries.append({
                        "name": str(m.get("name") or mid),
                        "rules": covered,
                        "remedy": str(m.get("remedy") or ""),
                        "verify": str(m.get("discriminating_test") or ""),
                        "has_fail": bool(fail_rules & set(covered)),
                    })
                else:
                    corr_entries.append({
                        "name": str(labels[i] if i < len(labels) else mid),
                        "rules": [],
                        "remedy": str(remedies[i] if i < len(remedies) else ""),
                        "verify": "",
                        "has_fail": False,
                    })
        corr_entries.sort(key=lambda e: (not e["has_fail"], e["name"]))
        if corr_entries:
            crows = []
            for e in corr_entries:
                rules_html = " ".join(f"<code>{escape(r)}</code>" for r in e["rules"]) or "—"
                crows.append(
                    f'<tr>'
                    f'<td><strong>{escape(e["name"])}</strong></td>'
                    f'<td>{rules_html}</td>'
                    f'<td>{escape(e["remedy"])}</td>'
                    f'<td>{escape(e["verify"] or "—")}</td>'
                    f'</tr>'
                )
            corr_html = (
                '<section class="card">'
                '<h2>Detection &amp; proposed corrections (advisory)</h2>'
                '<div style="overflow-x:auto"><table>'
                '<thead><tr><th>Mechanism</th><th>Detected rules</th><th>Proposed correction</th><th>How to verify</th></tr></thead>'
                f'<tbody>{"".join(crows)}</tbody>'
                '</table></div>'
                '<p class="meta">These hypotheses do not apply to exempt or intentional findings. Confirm the cause independently and re-run DesignVerify after editing.</p>'
                '</section>'
            )

    remaining_html = ""
    if preview:
        if not isinstance(after_report.get("findings"), list):
            label = "Preview finding list unavailable"
        elif not after_listed:
            label = f"Preview finding list incomplete: {len(after_findings)} shown"
        elif not comparable:
            label = f"Preview findings: {len(after_findings)}"
        else:
            label = f"Remaining findings: {len(after_findings)}" if after_findings else "No findings listed in this preview"
        remaining_html = f'<p class="meta"><a href="#findings">{label}</a></p>'

    preview_notice = ""
    if no_edits:
        if capture and same_image:
            preview_notice = "<h2>No edits were accepted. The light screenshots are identical, shown once.</h2>"
        elif capture and has_images:
            preview_notice = "<h2>No edits were accepted. Differences between the light captures are not edits.</h2>"
        elif capture:
            preview_notice = "<h2>No edits were accepted. Light screenshot comparison unavailable.</h2>"
        else:
            preview_notice = "<h2>No edits were accepted. Showing the original capture.</h2>"
    elif same_image:
        if changed_rows and comparable:
            label = "light screenshots" if dark else "screenshots"
            preview_notice = f"<h2>The findings changed, but the {label} are identical.</h2>"
        elif actions or patch_css:
            preview_notice = "<h2>The edits are not visible in this screenshot.</h2>"
        else:
            preview_notice = "<h2>The screenshots are identical.</h2>"
    elif preview and screenshot_b64 and not after_screenshot_b64:
        preview_notice = "<h2>After screenshot unavailable. Showing only the original.</h2>"

    sample_html = _sample_scope(report, after_report if not no_edits or capture else None, archive)
    changes_html = _change_summary(pairs if comparable else (), names, after_names, actions, remeasured) if actions else ""
    if missing_ratios:
        subject = "After ratio" if missing_ratios == 1 else "After ratios"
        reason = "not saved in this archive" if archive and not capture else "unavailable"
        changes_html += (
            f'<p class="meta">{subject} {reason} for {missing_ratios} original contrast '
            f'finding{"s" if missing_ratios != 1 else ""}.</p>'
        )

    if preview:
        count_label = "Sample findings · before → preview" if not no_edits else "Sample findings"
        stats = []
        for status, start, end in zip(_SARIF_LEVEL, before_counts, after_counts):
            delta = f" → {end}" if end != start else ""
            stats.append(f'<span class="stat">{status} {start}{delta}</span>')
        stats_html = f'<div class="stats"><strong>{count_label}</strong>{"".join(stats)}</div>'
        if not no_edits:
            caveat = (
                '“Original only” means no matching preview finding, not a verified fix. Zero FAIL is not a pass.'
                if comparable else 'The finding lists are incomplete. Unmatched rows cannot establish a change.'
            )
            preview_notice += f'<p class="meta">Preview only, not a deployment. {caveat}</p>'
        if llm:
            advisory_note = (
                '<p class="meta">DesignVerify measured LLM-authored changes, with mechanical fixes where needed. '
                'Opening this report does not run a model.</p>'
            )
        else:
            advisory_note = '<p class="meta">Mechanical previews run only in an isolated browser copy.</p>'
    else:
        filtered = '<strong>New findings only</strong>' if report.get("baseline") else ""
        stats_html = (
            f'<div class="stats">{filtered}'
            + "".join(f'<span class="stat">{status}: {n}</span>' for status, n in zip(_SARIF_LEVEL, before_counts))
            + '</div>'
        ) if findings or isinstance(report.get("findings"), list) else ""
        advisory_note = ""

    evidence_html = _capture_evidence(capture, names) if capture else ""
    dark_html = _dark_comparison(patch.get("dark_screenshots") or {}, no_edits) if dark else ""
    light_note = ("Light preference. Dark-only findings are not marked here; see the dark captures separately." if dark
                  else "Light screenshots only. Dark-theme and nonvisual changes may not show.")
    curtain_open = shot_html = curtain_close = ""
    labels_button = (
        '<button type="button" class="toggle-btn" id="labels-toggle" aria-pressed="true">Labels</button>'
        if has_curtain or (single_preview and (overlays or after_overlays)) else ""
    )
    if has_curtain:
        before_label = "Before original full-page screenshot"
        after_label = f"After {preview_label} full-page screenshot"
        slider_label = "Before and after LLM-proposed patch" if llm else "Before and after comparison curtain"
        before_svg = f'<svg class="ov ov-before" viewBox="0 0 {shot_w} {shot_h}" preserveAspectRatio="none" aria-hidden="true">{"".join(overlays.values())}</svg>'
        after_svg = f'<svg class="ov ov-after" viewBox="0 0 {after_w} {after_h}" preserveAspectRatio="none" aria-hidden="true">{"".join(after_overlays.values())}</svg>'
        shot_html = (
            '<div class="curtain-layer curtain-after"><div class="curtain-canvas">'
            f'<img src="data:{safe_mime};base64,{escape(after_screenshot_b64)}" alt="{after_label}" width="{after_w}" height="{after_h}">'
            f'{after_svg}</div></div>'
            '<div class="curtain-layer curtain-before"><div class="curtain-canvas">'
            f'<img src="data:{safe_mime};base64,{escape(screenshot_b64)}" alt="{before_label}" width="{shot_w}" height="{shot_h}">'
            f'{before_svg}</div></div>'
        )
        dimensions_note = (
            " Sizes differ; only the shared area from the top left is compared. Unmatched edges cannot verify a fix."
            if (shot_w, shot_h) != (after_w, after_h) else ""
        )
        curtain_open = (
            '<section class="card curtain-card" id="visual-comparison">'
            '<div class="curtain-head">'
            '<span class="curtain-legend">'
            '<strong class="seam-before">Before</strong>'
            '<span class="sep" aria-hidden="true">↔</span>'
            '<strong class="seam-after">After</strong>'
            '<span class="curtain-hint">Hover to compare</span>'
            '</span>'
            '<span class="tools">'
            '<button type="button" class="toggle-btn" id="diff-toggle" aria-pressed="false" '
            'aria-controls="curtain-stage" aria-describedby="diff-status">Highlight differences</button>'
            f'{labels_button}</span></div>'
            f'<p class="meta">{light_note}{dimensions_note}</p>'
            '<p class="meta" id="diff-status" role="status"></p>'
            f'<noscript><p class="meta">JavaScript is disabled: showing static 50/50 split between Before (left) and After {preview_label} (right).</p></noscript>'
            f'<div class="curtain-stage" id="curtain-stage" '
            f'style="--split:50%;aspect-ratio:{stage_w}/{stage_h};max-width:{stage_w}px">'
        )
        curtain_close = (
            '<div class="curtain-divider" id="curtain-divider">'
            '<div class="curtain-knob" id="curtain-handle" tabindex="0" role="slider" '
            f'aria-label="{slider_label}" '
            'aria-valuemin="0" aria-valuemax="100" aria-valuenow="50" aria-valuetext="50% before, 50% after">'
            '<svg aria-hidden="true" width="14" height="14" viewBox="0 0 16 16" fill="none" '
            'stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">'
            '<path d="M5 4L1.5 8L5 12M11 4L14.5 8L11 12M2 8H14"/></svg>'
            '</div></div>'
            '</div>'
            '</section>'
        )
    elif screenshot_b64:
        title = "Page annotations" if preview else "Viewport annotations"
        alt = "Rendered page screenshot" if preview else "Rendered viewport screenshot"
        if preview:
            preview_notice += f'<p class="meta">{light_note}</p>'
        shot_html = (
            f'<section class="card" id="visual-comparison"><div class="sec-head"><h2>{title} ({shot_w} × {shot_h})</h2>{labels_button}</div>'
            '<div class="shot-wrap">'
            f'<img src="data:{safe_mime};base64,{escape(screenshot_b64)}" alt="{alt}" width="{shot_w}" height="{shot_h}">'
            f'<svg class="ov ov-before" viewBox="0 0 {shot_w} {shot_h}" preserveAspectRatio="none" aria-hidden="true">'
            f'{"".join(overlays.values())}{"".join(after_overlays.values())}</svg>'
            '</div></section>'
        )
    elif capture and after_screenshot_b64:
        shot_html = (
            '<section class="card" id="visual-comparison"><h2>Original unavailable · light preview only</h2>'
            f'<div class="shot-wrap"><img src="data:{safe_mime};base64,{escape(after_screenshot_b64)}" '
            f'alt="Light preview" width="{after_w}" height="{after_h}"></div></section>'
        )

    patch_html = ""
    if actions or patch_css:
        action_rows = []
        for a in actions:
            markup = _markup_edits(a["edits"]) if a.get("edits") else ""
            if declaration := a.get("declaration"):
                if media := a.get("media"):
                    markup += f'<br><code>@media {escape(str(media))}</code>'
                markup += f'<br><code>{escape(str(declaration))}</code>'
            if a.get("source") == "llm":
                markup += _step_verification(a.get("verification"))
            action_rows.append(
                f'<tr><td><code>{escape(str(a.get("rule") or ""))}</code></td>'
                f'<td>{escape(str(a.get("action") or "").upper())}</td>'
                f'<td><code>{escape(str(a.get("selector") or ""))}</code></td>'
                f'<td>{escape(str(a.get("detail") or ""))}{markup}</td></tr>'
            )
        css_block = f'<pre class="patch-code"><code>{escape(patch_css)}</code></pre>' if patch_css else ""
        if "data-dv-autofix-" in patch_css:
            css_block = (
                '<p class="meta">Preview-only selectors: <code>data-dv-autofix-*</code> markers were bound '
                'at runtime. Use the original targets above, not these synthetic selectors.</p>' + css_block
            )
        if action_rows or css_block:
            patch_title = preview_label if llm else "Proposed mechanical autofix patch"
            unit = "operation" if len(actions) == 1 else "operations"
            operations = f" ({len(actions)} {unit})" if actions else ""
            step_note = (
                '<p class="meta">Where recorded, per-change checks compare the initial page state before and after that step. '
                'Pixel differences do not establish better usability. Nonvisual changes may leave pixels unchanged.</p>'
                if llm else ""
            )
            patch_html = (
                '<details class="card">'
                f'<summary><strong>{patch_title}{operations}</strong></summary>'
                '<p class="meta">Operations are listed in application order, not as source diffs. A later change '
                'can start from an earlier edit. Recheck the actual implementation independently.</p>'
                + step_note
                + (
                    '<div class="scroll" role="region" tabindex="0" aria-label="Preview operations"><table>'
                    '<thead><tr><th>Rule</th><th>Kind</th><th>Target</th><th>Change</th></tr></thead>'
                    f'<tbody>{"".join(action_rows)}</tbody></table></div>'
                    if action_rows
                    else ""
                )
                + css_block
                + '</details>'
            )

    ax_html = ""
    ax = (report.get("observations") or {}).get("ax_tree")
    if isinstance(ax, dict) and ax.get("available"):
        ax_html = (
            f'<p class="meta">Accessibility tree: {int(ax.get("nodes", 0))} nodes, '
            f'{int(ax.get("interactive", 0))} interactive ({int(ax.get("unnamed_interactive", 0))} unnamed), '
            f'{int(ax.get("headings", 0))} headings ({int(ax.get("empty_headings", 0))} empty), '
            f'{int(ax.get("landmarks", 0))} landmarks.</p>'
        )

    base_html = ""
    if binfo := report.get("baseline"):
        base_html = (
            f'<p class="meta">Baseline diff: {int(binfo["suppressed"])} suppressed, '
            f'{int(binfo["new_count"])} new, {int(binfo["resolved_count"])} no longer listed '
            f'(previous total: {int(binfo["previous_total"])}).</p>'
        )

    rejected = "".join(
        f'<li><code>{escape(str(item.get("rule") or ""))}</code> {escape(str(item.get("detail") or ""))}'
        f' — {escape(str(item.get("reason") or ""))}</li>'
        for item in patch.get("rejected") or () if isinstance(item, dict)
    )
    rejected_html = f'<p><strong>LLM proposals not applied</strong></p><ul>{rejected}</ul>' if rejected else ""
    scope_text = str(report.get("scope") or "").strip()
    scope_body = advisory_note + ax_html + rejected_html
    if scope_text:
        scope_body += f'<p class="meta">{escape(scope_text)}</p>'
    scope_html = (
        f'<details class="scope-details"><summary>Scope &amp; advisory limits</summary>{scope_body}</details>'
        if scope_body
        else ""
    )

    findings_filter_html = ""
    total_rows = len(rows_html) + len(original_only)
    if preview and total_rows:
        findings_filter_html = (
            '<div class="seg" role="group" aria-label="Filter findings by status">'
            '<button type="button" data-row-filter="all" aria-pressed="true">All</button>'
            '<button type="button" data-row-filter="fail" aria-pressed="false">FAIL</button>'
            '<button type="button" data-row-filter="review" aria-pressed="false">REVIEW</button>'
            '<button type="button" data-row-filter="unknown" aria-pressed="false">UNKNOWN</button>'
            '</div>'
        )

    col_span = 8 if show_changes else 7
    preview_th = "<th>Preview</th>" if show_changes else ""

    def row_group(rows, label):
        heading = f'<tr><th scope="rowgroup" colspan="{col_span}">{label}</th></tr>' if label else ""
        return f'<tbody>{heading}{"".join(rows)}</tbody>' if rows else ""

    preview_group = "Remaining findings" if comparable else "Preview findings"
    tbody = row_group(rows_html, preview_group if preview else "")
    tbody += row_group(original_only, "Original only" if comparable else "Original findings")
    if not tbody:
        empty = "No new findings after baseline filtering." if base_html else "No measured findings in this report."
        if preview and not comparable:
            empty = "Finding details unavailable for comparison."
        tbody = f'<tbody><tr><td colspan="{col_span}">{empty}</td></tr></tbody>'

    curtain_script = ""
    if labels_button or findings_filter_html:
        curtain_script = """<script>
(() => {
  const stage = document.getElementById('curtain-stage');
  const handle = document.getElementById('curtain-handle');
  const labelsBtn = document.getElementById('labels-toggle');
  const rowFilterBtns = Array.from(document.querySelectorAll('[data-row-filter]'));
  let currentSplit = 50;

  const setSplit = val => {
    const clamped = Math.max(0, Math.min(100, Math.round(Number(val) || 0)));
    currentSplit = clamped;
    if (stage) stage.style.setProperty('--split', clamped + '%');
    if (handle) {
      handle.setAttribute('aria-valuenow', String(clamped));
      handle.setAttribute('aria-valuetext', `${clamped}% before, ${100 - clamped}% after`);
    }
  };

  if (stage) {
    let touching = false;
    const moveAt = clientX => {
      const r = stage.getBoundingClientRect();
      if (r.width <= 0) return;
      setSplit(((clientX - r.left) / r.width) * 100);
    };
    stage.addEventListener('pointermove', e => {
      if (e.pointerType !== 'touch' || touching) moveAt(e.clientX);
    });
    stage.addEventListener('pointerdown', e => {
      moveAt(e.clientX);
      if (e.pointerType === 'touch') touching = true;
    });
    stage.addEventListener('pointerup', () => { touching = false; });
    stage.addEventListener('pointercancel', () => { touching = false; });
  }

  if (handle) {
    handle.addEventListener('keydown', e => {
      const step = e.shiftKey ? 20 : 5;
      if (e.key === 'ArrowLeft') { e.preventDefault(); setSplit(currentSplit - step); }
      else if (e.key === 'ArrowRight') { e.preventDefault(); setSplit(currentSplit + step); }
      else if (e.key === 'Home') { e.preventDefault(); setSplit(0); }
      else if (e.key === 'End') { e.preventDefault(); setSplit(100); }
    });
  }

  if (labelsBtn) {
    labelsBtn.addEventListener('click', () => {
      const off = document.body.classList.toggle('ov-off');
      labelsBtn.setAttribute('aria-pressed', String(!off));
    });
  }

  rowFilterBtns.forEach(btn => {
    btn.addEventListener('click', () => {
      const f = btn.dataset.rowFilter;
      document.querySelectorAll('tr[data-row-status]').forEach(tr => {
        tr.hidden = f !== 'all' && !tr.dataset.rowStatus.split(' ').includes(f);
      });
      document.querySelectorAll('#findings tbody').forEach(group => {
        group.hidden = !group.querySelector('tr[data-row-status]:not([hidden])');
      });
      document.querySelectorAll('.ann-group').forEach(g => {
        g.style.display = f === 'all' || g.dataset.status === f ? '' : 'none';
      });
      document.querySelectorAll('[data-jump-idx]').forEach(jump => {
        jump.disabled = f !== 'all' && jump.dataset.status !== f;
      });
      rowFilterBtns.forEach(b => b.setAttribute('aria-pressed', String(b === btn)));
    });
  });

  document.querySelectorAll('[data-jump-idx]').forEach(btn => {
    btn.addEventListener('click', () => {
      const idx = btn.dataset.jumpIdx;
      if (document.body.classList.contains('ov-off')) {
        document.body.classList.remove('ov-off');
        if (labelsBtn) labelsBtn.setAttribute('aria-pressed', 'true');
      }
      const side = btn.dataset.side;
      document.querySelectorAll('.ann-group.is-active').forEach(g => g.classList.remove('is-active'));
      const g = document.querySelector(`.ann-group[data-side="${side}"][data-idx="${idx}"]`);
      if (g) {
        if (handle) {
          setSplit(side === 'before' ? 100 : 0);
          handle.focus({preventScroll: true});
        } else {
          g.parentNode.appendChild(g);
        }
        g.classList.add('is-active');
        const reduced = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
        g.scrollIntoView({block: 'center', behavior: reduced ? 'auto' : 'smooth'});
      }
    });
  });
})();
</script>"""

    if has_curtain:
        curtain_script += _DIFFERENCES

    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<link rel="icon" href="data:,">
<title>DesignVerify Report — {escape(str(target))}</title>
<noscript><style>.idx-btn, .seg, .toggle-btn, .curtain-hint, .curtain-knob {{ display: none !important; }}</style></noscript>
<style>
  *, *::before, *::after {{ box-sizing: border-box; }}
  body {{ font: 14px/1.45 system-ui, -apple-system, sans-serif; margin: 0; padding: 16px; color: #0f172a; background: #f8fafc; }}
  .wrap {{ max-width: 1160px; margin: 0 auto; }}
  h1 {{ font-size: 20px; line-height: 1.2; margin: 0; letter-spacing: -0.015em; }}
  h2 {{ font-size: 15px; line-height: 1.3; margin: 0; }}
  .meta {{ color: #475569; margin: 6px 0 0; font-size: 13px; }}
  .card {{ background: #fff; border: 1px solid #e2e8f0; border-radius: 6px; padding: 14px 16px; margin-bottom: 14px; }}
  .report-head {{ display: flex; flex-wrap: wrap; align-items: baseline; justify-content: space-between; gap: 6px 14px; }}
  #capture-evidence h3 {{ font-size: 14px; margin: 12px 0 0; }}
  .dark-shots {{ display: grid; gap: 12px; grid-template-columns: repeat(auto-fit, minmax(min(100%, 390px), 1fr)); }}
  .dark-shots figure {{ margin: 8px 0 0; }}
  .dark-shots figcaption {{ margin-bottom: 4px; font-weight: 700; }}
  .dark-shots img {{ display: block; max-width: 100%; height: auto; }}
  .target-path {{ color: #475569; font-size: 12px; overflow-wrap: anywhere; }}
  .stats, .tools {{ display: flex; gap: 8px; flex-wrap: wrap; align-items: center; }}
  .stats {{ margin-top: 10px; }}
  .card {{ overflow-wrap: anywhere; }}
  .changes {{ margin-top: 10px; border-top: 1px solid #e2e8f0; padding-top: 8px; }}
  .changes ul {{ padding-left: 20px; margin: 4px 0 0; font-size: 13px; }}
  .changes summary {{ cursor: pointer; min-height: 28px; padding-top: 4px; }}
  .scroll {{ overflow-x: auto; }}
  .scroll table {{ min-width: 42rem; }}
  .stat {{ padding: 4px 10px; border: 1px solid #cbd5e1; border-radius: 999px; font-weight: 700; font-size: 12px; background: #f8fafc; color: #0f172a; }}
  .stats + h2 {{ margin-top: 10px; }}
  .scope-details {{ margin-top: 10px; border-top: 1px solid #e2e8f0; padding-top: 8px; }}
  .scope-details summary, details.card > summary {{ cursor: pointer; padding: 5px 0; line-height: 18px; min-height: 28px; }}
  .scope-details summary {{ font-size: 12px; font-weight: 600; color: #475569; }}
  .scope-details summary:hover {{ color: #0f172a; }}
  .sec-head {{ display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 8px 12px; margin-bottom: 10px; }}
  .curtain-card {{ padding: 12px 14px 14px; }}
  .curtain-head {{ display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 8px 12px; margin-bottom: 8px; }}
  .curtain-legend {{ display: inline-flex; flex-wrap: wrap; align-items: center; gap: 6px; font-size: 13px; }}
  .curtain-legend .sep {{ color: #64748b; }}
  .curtain-hint {{ color: #475569; font-size: 12px; margin-left: 4px; }}
  .toggle-btn {{ font: inherit; font-weight: 600; font-size: 12px; padding: 4px 10px; border: 1px solid #cbd5e1; border-radius: 5px; background: #f8fafc; color: #334155; cursor: pointer; }}
  .toggle-btn:hover {{ background: #e2e8f0; color: #0f172a; }}
  .toggle-btn[aria-disabled="true"] {{ color: #475569; cursor: default; }}
  @media (forced-colors: active) {{
    button[aria-pressed="true"] {{ outline: 2px solid Highlight; outline-offset: -4px; }}
  }}
  .toggle-btn[aria-pressed="true"] {{ background: #0f172a; color: #e2e8f0; border-color: #0f172a; }}
  .seg {{ display: inline-flex; flex-wrap: wrap; border: 1px solid #cbd5e1; border-radius: 5px; background: #f8fafc; }}
  .seg button {{ font: inherit; font-weight: 600; font-size: 12px; padding: 5px 10px; border: 0; border-right: 1px solid #cbd5e1; background: transparent; color: #334155; cursor: pointer; }}
  .seg button:last-child {{ border-right: 0; }}
  .seg button:hover {{ background: #e2e8f0; color: #0f172a; }}
  .seg button[aria-pressed="true"] {{ background: #0f172a; color: #e2e8f0; }}
  .idx-btn {{ font: inherit; font-weight: 600; font-size: 12px; min-width: 26px; padding: 3px 6px; border: 1px solid #cbd5e1; border-radius: 4px; background: #f8fafc; color: #0f172a; cursor: pointer; white-space: nowrap; }}
  .idx-btn:hover {{ background: #e2e8f0; }}
  .idx-btn:disabled {{ color: #64748b; cursor: default; }}
  .seg button:focus-visible, .toggle-btn:focus-visible, .idx-btn:focus-visible, .scope-details summary:focus-visible, details.card > summary:focus-visible {{ outline: 2px solid #0f172a; outline-offset: 2px; }}
  #curtain-handle:focus-visible {{ outline: 2px solid #0f172a; outline-offset: 3px; box-shadow: 0 0 0 2px #fff; }}
  .seam-before {{ color: #0f172a; }}
  .seam-after {{ color: #334155; }}
  #diff-status {{ margin-bottom: 8px; }}
  .difference-map {{ position: absolute; inset: 0; z-index: 3; pointer-events: none; image-rendering: pixelated; }}
  .shot-wrap {{ position: relative; display: inline-block; max-width: 100%; line-height: 0; border: 1px solid #94a3b8; }}
  .shot-wrap img {{ display: block; max-width: 100%; height: auto; }}
  .shot-wrap svg, .curtain-canvas svg {{ position: absolute; inset: 0; width: 100%; height: 100%; pointer-events: none; }}
  .curtain-stage {{ position: relative; width: 100%; outline: 1px solid #94a3b8; border-radius: 6px; overflow: clip; touch-action: pan-y; user-select: none; background: #fff; line-height: 0; cursor: ew-resize; margin: 0 auto; }}
  .curtain-layer {{ position: absolute; top: 0; left: 0; width: 100%; height: 100%; }}
  .curtain-canvas {{ position: relative; }}
  .curtain-before .curtain-canvas {{ width: {100 * shot_w / stage_w if has_curtain else 100:g}%; }}
  .curtain-after .curtain-canvas {{ width: {100 * after_w / stage_w if has_curtain else 100:g}%; }}
  .curtain-canvas img {{ display: block; width: 100%; height: auto; }}
  .curtain-before {{ clip-path: inset(0 calc(100% - var(--split, 50%)) 0 0); z-index: 2; }}
  .curtain-after {{ clip-path: inset(0 0 0 var(--split, 50%)); z-index: 1; }}
  .curtain-divider {{ position: absolute; top: 0; bottom: 0; left: var(--split, 50%); width: 1.5px; background: #0f172a; box-shadow: 0 0 0 1px rgba(255,255,255,0.85); z-index: 5; pointer-events: none; transform: translateX(-0.75px); }}
  .curtain-knob {{ position: sticky; top: 50vh; display: inline-flex; align-items: center; justify-content: center; width: 28px; height: 28px; margin-left: -14px; border-radius: 50%; background: #0f172a; color: #e2e8f0; border: 1.5px solid #e2e8f0; pointer-events: auto; cursor: ew-resize; opacity: 0.92; box-shadow: 0 1px 4px rgba(15,23,42,0.3); }}
  .ov-off .ov {{ display: none; }}
  .ann-group.is-active rect:first-child {{ stroke-width: 5; fill: rgba(29,78,216,0.16); }}
  .patch-code {{ background: #0f172a; color: #e2e8f0; padding: 12px; border-radius: 4px; overflow-x: auto; font-size: 12px; line-height: 1.4; max-height: 360px; margin-top: 10px; }}
  table {{ width: 100%; border-collapse: collapse; font-variant-numeric: tabular-nums; }}
  th, td {{ text-align: left; vertical-align: top; border-bottom: 1px solid #e2e8f0; padding: 8px; }}
  td {{ overflow-wrap: anywhere; }}
  th {{ background: #f8fafc; font-size: 11px; text-transform: uppercase; letter-spacing: .04em; color: #475569; }}
  .badge {{ display: inline-block; padding: 2px 6px; border-radius: 3px; color: #fff; font-size: 11px; font-weight: 700; white-space: nowrap; }}
  .b-fail {{ background: #b91c1c; }}
  .b-review {{ background: #b45309; }}
  .b-unknown {{ background: #475569; }}
  .b-open {{ background: #475569; }}
  code {{ font-family: ui-monospace, monospace; font-size: 12px; }}
  @media (max-width: 760px) {{
    body {{ padding: 10px; }}
    .card {{ padding: 12px; }}
    .toggle-btn, .idx-btn, .seg button {{ min-height: 36px; }}
    .seg button {{ padding-inline: 6px; }}
    #findings thead {{ position: absolute; clip-path: inset(50%); width: 1px; height: 1px; overflow: hidden; }}
    #findings table, #findings tbody:not([hidden]), #findings tr:not([hidden]), #findings th, #findings td {{ display: block; }}
    #findings tr[data-finding-row] {{ padding: 10px 0; border-bottom: 1px solid #cbd5e1; }}
    #findings td {{ border: 0; padding: 3px 0; }}
    #findings td:first-child br {{ display: none; }}
    #findings td:first-child button {{ margin-left: 6px; }}
    #findings td::before {{ font-weight: bold; }}
    #findings td:first-child:not([colspan])::before {{ content: "Finding "; }}
    #findings td:nth-child(3)::before {{ content: "Rule: "; }}
    #findings td:nth-child(4)::before {{ content: "Element: "; }}
    #findings td:nth-child(5)::before {{ content: "Detection: "; }}
    #findings td:nth-child(6)::before {{ content: "Disposition: "; }}
    #findings td:nth-child(7)::before {{ content: "Next step: "; }}
    #findings td:nth-child(8)::before {{ content: "Preview: "; }}
  }}
  @media (prefers-reduced-motion: reduce) {{ * {{ scroll-behavior: auto !important; transition: none !important; }} }}
</style>
</head>
<body>
<main class="wrap">
<header class="card">
  <div class="report-head">
    <h1>DesignVerify Report{" — LLM-proposed patch" if llm and not no_edits else ""}</h1>
    <code class="target-path">{escape(str(target))}</code>
  </div>
  {stats_html}
  {preview_notice}
  {base_html}
  {sample_html}
  {remaining_html}
  {changes_html}
  {scope_html}
</header>
{_ledger_summary(report)}
{evidence_html}
{patch_html}
{curtain_open}{shot_html}{curtain_close}
{dark_html}
{corr_html}
<section class="card" id="findings">
  <div class="sec-head">
    <h2>Findings ({total_rows})</h2>
    {findings_filter_html}
  </div>
  <p class="meta">Dispositions explain the evidence. They neither change measured statuses and counts nor certify the design.</p>
  <div style="overflow-x:auto" role="region" aria-label="Finding details" tabindex="0">
  <table aria-label="Measured findings">
    <thead><tr><th>#</th><th>Status</th><th>Rule</th><th>Element</th><th>Detection</th><th>Disposition</th><th>Next step</th>{preview_th}</tr></thead>
    {tbody}
  </table>
  </div>
</section>
</main>
{curtain_script}
</body>
</html>
"""


_DIFFERENCES = """<script>
(() => {
  const stage = document.getElementById('curtain-stage');
  const button = document.getElementById('diff-toggle');
  const status = document.getElementById('diff-status');
  let result;

  async function compare() {
    // Only read the embedded screenshots, never the labels or curtain.
    const images = [...stage.querySelectorAll('img')];
    await Promise.all(images.map(img => img.decode()));
    if (images.some(img => img.naturalWidth !== Number(img.getAttribute('width')) ||
                          img.naturalHeight !== Number(img.getAttribute('height')))) {
      throw new Error('Screenshot scale unavailable');
    }
    const widths = images.map(img => img.naturalWidth);
    const heights = images.map(img => img.naturalHeight);
    const w = Math.min(...widths), h = Math.min(...heights);
    const map = document.createElement('canvas');
    const cols = map.width = Math.min(1024, w);
    const rows = map.height = Math.min(1536, h);
    map.className = 'difference-map';
    map.setAttribute('aria-hidden', 'true');
    map.style.width = `${100 * w / Math.max(...widths)}%`;
    map.style.height = `${100 * h / Math.max(...heights)}%`;
    const paint = map.getContext('2d');
    const mask = paint.createImageData(cols, rows);

    // Bound both working buffers and the displayed map, even for very tall pages.
    const tile = document.createElement('canvas');
    tile.width = tile.height = 256;
    const context = tile.getContext('2d', {willReadFrequently: true});
    context.globalCompositeOperation = 'copy';
    function read(img, x, y, dx, dy) {
      context.drawImage(img, x, y, dx, dy, 0, 0, dx, dy);
      return context.getImageData(0, 0, dx, dy).data;
    }
    let count = 0, start = performance.now();
    for (let y = 0; y < h; y += 256) {
      const dy = Math.min(256, h - y);
      for (let x = 0; x < w; x += 256) {
        const dx = Math.min(256, w - x);
        const a = read(images[0], x, y, dx, dy), b = read(images[1], x, y, dx, dy);
        for (let i = 0; i < a.length; i += 4) {
          const delta = Math.max(Math.abs(a[i] - b[i]), Math.abs(a[i + 1] - b[i + 1]),
                                 Math.abs(a[i + 2] - b[i + 2]), Math.abs(a[i + 3] - b[i + 3]));
          if (!delta) continue;
          ++count;
          const row = Math.floor((y + Math.floor(i / 4 / dx)) * rows / h);
          const col = Math.floor((x + i / 4 % dx) * cols / w);
          const p = 4 * (row * cols + col);
          mask.data[p] = 90;
          mask.data[p + 1] = 40;
          mask.data[p + 2] = 230;
          mask.data[p + 3] = Math.max(mask.data[p + 3], Math.min(200, 36 + 4 * delta));
        }
        if (performance.now() - start > 16) {
          await new Promise(requestAnimationFrame);
          start = performance.now();
        }
      }
    }
    paint.putImageData(mask, 0, 0);
    stage.append(map);
    return {map, message: `${count.toLocaleString('en')} of ${(w * h).toLocaleString('en')} shared pixels differ. ` +
      'Deeper violet marks larger decoded pixel differences. Compression or movement can cause them; they do not prove a fix.'};
  }

  button.addEventListener('click', async () => {
    if (button.hasAttribute('aria-disabled')) return;
    if (!result) {
      button.setAttribute('aria-disabled', 'true');
      status.textContent = 'Comparing screenshot pixels…';
      try {
        result = await compare();
      } catch {
        status.textContent = 'Pixel comparison unavailable. Use the screenshots and findings instead.';
        return;
      }
      button.removeAttribute('aria-disabled');
    }
    const on = button.getAttribute('aria-pressed') !== 'true';
    button.setAttribute('aria-pressed', String(on));
    result.map.hidden = !on;
    status.textContent = on ? result.message : 'Difference highlighting off.';
  });
})();
</script>"""


def render_compare_report(report: dict, *, screenshots: dict[str, str] | None = None) -> str:
    """Render a self-contained, offline, XSS-safe HTML side-by-side variant comparison report."""
    variants = list(report.get("variants") or ())
    eligible = {
        v["label"] for v in variants
        if v.get("complete") and (v.get("measurement") or v).get("complete")
        and not (v.get("counts") or {}).get("UNKNOWN")
        and not v.get("text_unmeasured") and not v.get("targets_unmeasured")
    }
    pareto = [label for label in (report.get("pareto_frontier") or ()) if label in eligible]
    matrix = list(report.get("rule_matrix") or ())
    brief_path = report.get("brief")
    boundary = str(report.get("epistemic_boundary") or "")
    shots = screenshots if isinstance(screenshots, dict) else {}

    def review_detail(reviews):
        detail = ", ".join(f"{int(n)} {escape(key)}" for key, n in reviews.items() if n)
        return f'<br><span class="muted">{detail}</span>' if detail else ""

    summary_rows = []
    for v in variants:
        label = str(v.get("label") or "")
        counts = v.get("counts") or {}
        slop_n = int(v.get("ai_slop_findings", 0))
        adverse = int(v.get("adverse_ai_slop_findings", slop_n))
        slop_detail = f'<br><span class="muted">{adverse} adverse</span>' if adverse != slop_n else ""
        sample = v.get("measurement") or v
        skipped = sample.get("text_skipped")
        if label not in eligible:
            p_badge = '<span class="badge b-unknown">Ineligible</span><br>Incomplete measurements'
        elif label in pareto:
            p_badge = '<span class="badge b-pareto">Non-dominated</span>'
        else:
            p_badge = "Dominated"
        summary_rows.append(
            "<tr>"
            f"<td><strong>{escape(label)}</strong><br><code class='path'>{escape(str(v.get('target') or ''))}</code></td>"
            f"<td>{int(counts.get('FAIL', 0))}</td>"
            f"<td>{int(counts.get('REVIEW', 0))}{review_detail(sample.get('reviews', {}))}</td>"
            f"<td>{int(counts.get('UNKNOWN', 0))}</td>"
            f"<td>{slop_n}{slop_detail}</td>"
            f'<td>{_coverage(sample, "text_runs", "text_unmeasured")}'
            + (f'<br>Skipped: {int(skipped)}' if skipped is not None else "")
            + '</td>'
            f'<td>{_coverage(sample, "targets", "targets_unmeasured")}</td>'
            f"<td>{p_badge}</td>"
            "</tr>"
        )

    shots_html = ""
    if any(shots.get(str(v.get("label") or "")) for v in variants):
        cards = []
        for v in variants:
            label = str(v.get("label") or "")
            b64 = shots.get(label)
            if not b64:
                continue
            counts = v.get("counts") or {}
            slop_n = int(v.get("ai_slop_findings", 0))
            cards.append(
                '<figure class="variant-card">'
                f'<figcaption><strong>{escape(label)}</strong> '
                f'<span class="pill">FAIL {int(counts.get("FAIL", 0))}</span> '
                f'<span class="pill">REVIEW {int(counts.get("REVIEW", 0))}</span> '
                f'<span class="pill">UNKNOWN {int(counts.get("UNKNOWN", 0))}</span> '
                f'<span class="pill">AI-slop {slop_n}</span></figcaption>'
                f'<img src="data:image/png;base64,{escape(b64)}" alt="Screenshot of {escape(label)}">'
                '</figure>'
            )
        if cards:
            shots_html = (
                '<section class="card">'
                '<h2>Side-by-side previews</h2>'
                f'<div class="variant-grid">{"".join(cards)}</div>'
                '</section>'
            )

    matrix_html = ""
    if matrix:
        head_cells = "".join(f"<th>{escape(str(v.get('label') or ''))}</th>" for v in variants)
        mrows = []
        for row in matrix:
            rid = str(row.get("rule") or "")
            differs = bool(row.get("differs"))
            statuses = row.get("statuses") or {}
            rcounts = row.get("counts") or {}
            reviews = row.get("reviews") or {}
            cells = []
            for v in variants:
                lbl = str(v.get("label") or "")
                st = statuses.get(lbl)
                if (st == "no_fault_observed" and lbl in eligible
                        and ("sampled_rules" not in v or rid in v["sampled_rules"])):
                    cells.append('<td class="muted">No fault observed</td>')
                else:
                    if st not in _SARIF_LEVEL:
                        st = "UNKNOWN"
                    count = f" ({int(rcounts[lbl])})" if rcounts.get(lbl) else ""
                    detail = review_detail(reviews.get(lbl, {}))
                    cells.append(f'<td><span class="badge b-{st.lower()}">{st}{count}</span>{detail}</td>')
            tr_cls = ' class="diff-row"' if differs else ""
            mrows.append(f'<tr{tr_cls}><td><code>{escape(rid)}</code></td>{"".join(cells)}</tr>')
        matrix_html = (
            '<section class="card">'
            '<h2>Rule comparison matrix</h2>'
            '<p class="meta">Highlighted rows differ in status or review breakdown. Counts include all findings for the rule. '
            'UNKNOWN without a count means '
            'there is no comparable measurement for that cell.</p>'
            '<div style="overflow-x:auto" role="region" aria-label="Rule matrix" tabindex="0"><table>'
            f'<thead><tr><th>Rule</th>{head_cells}</tr></thead>'
            f'<tbody>{"".join(mrows)}</tbody>'
            '</table></div></section>'
        )

    brief_html = f'<p class="meta">Brief scope: <code>{escape(str(brief_path))}</code></p>' if brief_path else ""
    pareto_text = ", ".join(escape(lbl) for lbl in pareto) or "none"

    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<link rel="icon" href="data:,">
<title>DesignVerify Variant Comparison</title>
<style>
  *, *::before, *::after {{ box-sizing: border-box; }}
  body {{ font: 14px/1.45 system-ui, -apple-system, sans-serif; margin: 0; padding: 16px; color: #0f172a; background: #f8fafc; }}
  .wrap {{ max-width: 1200px; margin: 0 auto; }}
  h1 {{ font-size: 20px; line-height: 1.25; margin: 0; }}
  h2 {{ font-size: 15px; line-height: 1.3; margin: 0 0 8px; }}
  .meta {{ color: #475569; margin: 6px 0 0; font-size: 13px; }}
  .card {{ background: #fff; border: 1px solid #cbd5e1; border-radius: 6px; padding: 14px 16px; margin-bottom: 14px; }}
  table {{ width: 100%; border-collapse: collapse; font-variant-numeric: tabular-nums; }}
  th, td {{ text-align: left; vertical-align: top; border-bottom: 1px solid #e2e8f0; padding: 8px; }}
  th {{ background: #f8fafc; font-size: 11px; text-transform: uppercase; letter-spacing: .04em; color: #475569; }}
  .diff-row td {{ background: #fefce8; }}
  .muted {{ color: #475569; font-size: 12px; }}
  .path {{ font-size: 11px; color: #475569; overflow-wrap: anywhere; }}
  .badge {{ display: inline-block; padding: 2px 7px; border-radius: 3px; font-size: 11px; font-weight: 700; white-space: nowrap; color: #e2e8f0; }}
  .b-fail {{ background: #991b1b; }}
  .b-review {{ background: #92400e; }}
  .b-unknown {{ background: #475569; }}
  .b-pareto {{ background: #166534; }}
  .pill {{ display: inline-block; padding: 1px 6px; border: 1px solid #cbd5e1; border-radius: 999px; font-size: 11px; font-weight: 600; color: #0f172a; background: #f8fafc; white-space: nowrap; }}
  .variant-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(min(320px, 100%), 1fr)); gap: 14px; margin-top: 10px; }}
  .variant-card {{ margin: 0; border: 1px solid #cbd5e1; border-radius: 6px; overflow: hidden; background: #fff; }}
  .variant-card figcaption {{ padding: 8px 10px; border-bottom: 1px solid #e2e8f0; display: flex; flex-wrap: wrap; align-items: center; gap: 6px; font-size: 13px; }}
  .variant-card img {{ display: block; width: 100%; height: auto; }}
  code {{ font-family: ui-monospace, monospace; font-size: 12px; }}
</style>
</head>
<body>
<main class="wrap">
  <header class="card">
    <h1>DesignVerify Variant Comparison</h1>
    {brief_html}
    <p class="meta">Automated Pareto frontier (FAIL, adverse AI-slop, unresolved REVIEW): <strong>{pareto_text}</strong>.
    Only complete samples without UNKNOWN findings or unmeasured text or controls are eligible.</p>
    <p class="meta">{escape(boundary)}</p>
  </header>
  <section class="card">
    <h2>Variant summary ({len(variants)})</h2>
    <div style="overflow-x:auto" role="region" aria-label="Variant summary" tabindex="0">
    <table>
      <thead><tr><th>Variant</th><th>FAIL</th><th>REVIEW</th><th>UNKNOWN</th><th>AI-slop</th><th>Text measured</th><th>Targets measured</th><th>Pareto (auto)</th></tr></thead>
      <tbody>{"".join(summary_rows) or '<tr><td colspan="8">No variants compared.</td></tr>'}</tbody>
    </table>
    </div>
  </section>
  {shots_html}
  {matrix_html}
</main>
</body>
</html>
"""
