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
    for key in (finding_fingerprint, lambda row: finding_fingerprint(row)[:-2]):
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


def _finding_counts(report: dict, findings: list[dict]) -> tuple[int, int, int]:
    counts = report.get("counts") or {}
    if not all(status in counts for status in ("FAIL", "REVIEW", "UNKNOWN")):
        counts = {**Counter(r.get("status") for r in findings), **counts}
    return int(counts.get("FAIL", 0)), int(counts.get("REVIEW", 0)), int(counts.get("UNKNOWN", 0))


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
    fg = row.get("foreground")
    bg = row.get("background")
    if fg and bg:
        bg_text = ", ".join(str(c) for c in bg) if isinstance(bg, list) else str(bg)
        det_parts.append(f"[{fg} on {bg_text}]")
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
        f'<code class="el-label">{escape(str(label))}</code>',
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
    patch_css = str(patch.get("patch_css") or "").strip()
    no_edits = patch.get("actions") == [] and not patch_css
    llm = patch.get("author") == "llm"
    preview_label = "LLM-proposed patch" if llm else "autofix preview"
    has_images = bool(preview and screenshot_b64 and after_screenshot_b64)
    same_image = has_images and (shot_w, shot_h) == (after_w, after_h) and _same_capture(screenshot_b64, after_screenshot_b64)
    single_preview = same_image or no_edits
    has_curtain = has_images and not single_preview
    shared_marks = {} if same_image else None
    slots = {} if same_image else None
    overlays = (
        _build_overlays(findings, _box_index(report), shot_w, shot_h, side="before",
                        shared_marks=shared_marks, slot_offsets=slots)
        if screenshot_b64 else {}
    )
    after_overlays = (
        _build_overlays((a for _, a in pairs), _box_index(after_report), after_w, after_h, side="after",
                        shared_marks=shared_marks, slot_offsets=slots)
        if has_curtain or same_image else {}
    )
    before_counts = _finding_counts(report, findings)
    after_counts = _finding_counts(after_report, after_findings) if preview else None
    show_changes = preview and (
        not single_preview or before_counts != after_counts or any(b != a for b, a in pairs)
    )

    fail_rules = {str(r.get("rule") or "") for r in findings if r.get("status") == "FAIL" and r.get("rule")}
    # A different audit or location can introduce a FAIL for a previously reviewed rule.
    # Show the rule-level escalation without claiming the two observations are identical.
    escalated_rules = set()
    if show_changes:
        reviewed = {r["rule"] for r in findings if r.get("rule") and r.get("status") == "REVIEW"}
        failed_after = {r["rule"] for r in after_findings if r.get("rule") and r.get("status") == "FAIL"}
        escalated_rules = (reviewed - fail_rules) & failed_after

    rows_html = []
    original_only = []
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
            if before is None:
                badge, change = "open", "Introduced"
                if after.get("rule") in escalated_rules and after.get("status") == "FAIL":
                    note = "<br>Rule escalated: REVIEW → FAIL"
            elif after is None:
                if before.get("rule") in escalated_rules and before.get("status") == "REVIEW":
                    badge, change = "fail", "Rule escalated"
                    note = "<br>REVIEW → FAIL in a different finding"
                else:
                    badge, change = "resolved", "Resolved"
            elif len(statuses) == 1:
                badge, change = "open", "Still open"
            elif after.get("status") == "FAIL":
                badge, change = "fail", "Escalated"
            else:
                badge, change = "open", "Status changed"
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
        tally = Counter(intent.disposition(row) for row in after_findings)
        breakdown = " · ".join(f"{escape(label)}: {n}" for label, n in tally.items())
        remaining_html = (
            f'<p class="meta"><a href="#findings">Remaining findings: {len(after_findings)}</a>'
            + (f' — {breakdown}' if breakdown else "") + '</p>'
        )

    preview_notice = ""
    if no_edits:
        preview_notice = "<h2>No safe improvement was accepted. No edits were applied.</h2>"
    elif same_image:
        if show_changes:
            preview_notice = "<h2>The findings changed, but the screenshots are identical.</h2>"
        elif actions or patch_css:
            preview_notice = "<h2>The edits are not visible in this screenshot.</h2>"
        else:
            preview_notice = "<h2>The screenshots are identical.</h2>"

    if preview:
        count_label = f"Before and after {preview_label} counts" if show_changes else "Finding counts"
        stats = []
        for status, start, end in zip(("FAIL", "REVIEW", "UNKNOWN"), before_counts, after_counts):
            cls = "stat stat-improved" if end < start else "stat"
            delta = f" → {end}" if end != start else ""
            stats.append(f'<span class="{cls}">{status} {start}{delta}</span>')
        stats_html = f'<div class="stats" aria-label="{count_label}">{"".join(stats)}</div>'
        has_skipped_after = any(r.get("reason") == "skipped" for r in after_findings)
        caveat_note = (
            ' Remaining offline-static UNKNOWN items (such as <code>scripts</code>, <code>resources</code>, '
            '<code>media</code>, <code>field</code>, or <code>generated</code>) and collapsed-menu '
            '<code>skipped</code> items are gaps in evidence that require '
            '<code>--live --steps</code> or human inspection rather than stylesheet patches.'
            if (after_counts[2] > 0 or has_skipped_after)
            else ""
        )
        if no_edits:
            method = "The report shows the original page."
        elif llm:
            method = (
                "DesignVerify measured LLM-authored changes, with mechanical fixes where needed. "
                "Opening this report does not run a model."
            )
        else:
            method = (
                "Autofix preview applies minimal mechanical CSS/DOM patches inside "
                "DesignVerify’s isolated browser world and re-measures the result."
            )
        resolved = " Resolved means the finding was not observed again, not that the rule passed." if show_changes else ""
        advisory_note = (
            f'<p class="meta">{method} Advisory only — never a redesign or certification.'
            f'{resolved}{caveat_note}</p>'
        )
    else:
        fail_n, rev_n, unk_n = before_counts
        stats_html = (
            '<div class="stats">'
            f'<span class="stat">FAIL: {escape(str(fail_n))}</span>'
            f'<span class="stat">REVIEW: {escape(str(rev_n))}</span>'
            f'<span class="stat">UNKNOWN: {escape(str(unk_n))}</span>'
            '</div>'
        )
        advisory_note = ""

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
        curtain_open = (
            '<section class="card curtain-card" id="visual-comparison">'
            '<div class="curtain-head">'
            '<span class="curtain-legend">'
            '<strong class="seam-before">Before</strong>'
            '<span class="sep" aria-hidden="true">↔</span>'
            '<strong class="seam-after">After</strong>'
            '<span class="curtain-hint">Hover to compare</span>'
            '</span>'
            f'{labels_button}</div>'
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
        title = "Page annotations" if single_preview else "Viewport annotations"
        alt = "Rendered page screenshot" if single_preview else "Rendered viewport screenshot"
        shot_html = (
            f'<section class="card"><div class="sec-head"><h2>{title} ({shot_w} × {shot_h})</h2>{labels_button}</div>'
            '<div class="shot-wrap">'
            f'<img src="data:{safe_mime};base64,{escape(screenshot_b64)}" alt="{alt}" width="{shot_w}" height="{shot_h}">'
            f'<svg class="ov ov-before" viewBox="0 0 {shot_w} {shot_h}" preserveAspectRatio="none" aria-hidden="true">'
            f'{"".join(overlays.values())}{"".join(after_overlays.values())}</svg>'
            '</div></section>'
        )

    patch_html = ""
    if actions or patch_css:
        action_rows = []
        for a in actions[:120]:
            if not isinstance(a, dict):
                continue
            markup = _markup_edits(a["edits"]) if a.get("source") == "llm" and a.get("edits") else ""
            action_rows.append(
                f'<tr><td><code>{escape(str(a.get("rule") or ""))}</code></td>'
                f'<td>{escape(str(a.get("action") or "").upper())}</td>'
                f'<td><code>{escape(str(a.get("selector") or ""))}</code></td>'
                f'<td>{escape(str(a.get("detail") or ""))}{markup}</td></tr>'
            )
        css_block = f'<pre class="patch-code"><code>{escape(patch_css)}</code></pre>' if patch_css else ""
        if action_rows or css_block:
            patch_title = preview_label if llm else "Proposed mechanical autofix patch"
            unit = "operation" if len(actions) == 1 else "operations"
            operations = f" ({len(actions)} {unit})" if actions else ""
            patch_html = (
                '<details class="card">'
                f'<summary><strong>{patch_title}{operations}</strong></summary>'
                '<p class="meta">Review and adapt these edits in your real source files, then re-run DesignVerify independently.</p>'
                + (
                    '<div style="overflow-x:auto"><table>'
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
            f'{int(binfo["new_count"])} new, {int(binfo["resolved_count"])} resolved '
            f'(previous total: {int(binfo["previous_total"])}).</p>'
        )

    rejected = "".join(
        f'<li><code>{escape(str(item.get("rule") or ""))}</code> {escape(str(item.get("detail") or ""))}'
        f' — {escape(str(item.get("reason") or ""))}</li>'
        for item in patch.get("rejected") or () if isinstance(item, dict)
    )
    rejected_html = f'<p><strong>LLM proposals not applied</strong></p><ul>{rejected}</ul>' if rejected else ""
    scope_text = str(report.get("scope") or "").strip()
    scope_body = advisory_note + ax_html + base_html + rejected_html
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

    tbody = row_group(rows_html, "Remaining findings" if preview else "")
    tbody += row_group(original_only, "Original only")
    if not tbody:
        tbody = f'<tbody><tr><td colspan="{col_span}">No measured findings in this report.</td></tr></tbody>'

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
  .target-path {{ color: #475569; font-size: 12px; overflow-wrap: anywhere; }}
  .stats {{ display: flex; gap: 8px; flex-wrap: wrap; margin-top: 10px; }}
  .stat {{ padding: 4px 10px; border: 1px solid #cbd5e1; border-radius: 999px; font-weight: 700; font-size: 12px; background: #f8fafc; color: #0f172a; }}
  .stat-improved {{ border-color: #86efac; color: #166534; background: #f0fdf4; }}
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
  .toggle-btn[aria-pressed="true"] {{ background: #0f172a; color: #e2e8f0; border-color: #0f172a; }}
  .seg {{ display: inline-flex; border: 1px solid #cbd5e1; border-radius: 5px; overflow: hidden; background: #f8fafc; }}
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
  .seam-after {{ color: #166534; }}
  .shot-wrap {{ position: relative; display: inline-block; max-width: 100%; line-height: 0; border: 1px solid #94a3b8; }}
  .shot-wrap img {{ display: block; max-width: 100%; height: auto; }}
  .shot-wrap svg, .curtain-canvas svg {{ position: absolute; inset: 0; width: 100%; height: 100%; pointer-events: none; }}
  .curtain-stage {{ position: relative; width: 100%; border: 1px solid #94a3b8; border-radius: 6px; overflow: clip; touch-action: pan-y; user-select: none; background: #fff; line-height: 0; cursor: ew-resize; margin: 0 auto; }}
  .curtain-layer {{ position: absolute; top: 0; left: 0; width: 100%; height: 100%; }}
  .curtain-canvas {{ position: relative; width: 100%; }}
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
  .b-resolved {{ background: #166534; }}
  .b-open {{ background: #64748b; }}
  code {{ font-family: ui-monospace, monospace; font-size: 12px; }}
  @media (max-width: 640px) {{
    body {{ padding: 10px; }}
    .card {{ padding: 12px; }}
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
  {remaining_html}
  {scope_html}
</header>
{_ledger_summary(report)}
{curtain_open}{shot_html}{curtain_close}
{patch_html}
{corr_html}
<section class="card" id="findings">
  <div class="sec-head">
    <h2>Findings ({total_rows})</h2>
    {findings_filter_html}
  </div>
  <p class="meta">Dispositions explain the evidence. They neither change measured statuses and counts nor certify the design.</p>
  <div style="overflow-x:auto">
  <table>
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


def render_compare_report(report: dict, *, screenshots: dict[str, str] | None = None) -> str:
    """Render a self-contained, offline, XSS-safe HTML side-by-side variant comparison report."""
    variants = list(report.get("variants") or ())
    eligible = {v["label"] for v in variants if v.get("complete")}
    pareto = [label for label in (report.get("pareto_frontier") or ()) if label in eligible]
    matrix = list(report.get("rule_matrix") or ())
    brief_path = report.get("brief")
    boundary = str(report.get("epistemic_boundary") or "")
    shots = screenshots if isinstance(screenshots, dict) else {}

    summary_rows = []
    for v in variants:
        label = str(v.get("label") or "")
        counts = v.get("counts") or {}
        slop_n = int(v.get("ai_slop_findings", 0))
        tx_done = int(v.get("text_runs", 0))
        tx_tot = tx_done + int(v.get("text_unmeasured", 0))
        tg_done = int(v.get("targets", 0))
        tg_tot = tg_done + int(v.get("targets_unmeasured", 0))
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
            f"<td>{int(counts.get('REVIEW', 0))}</td>"
            f"<td>{int(counts.get('UNKNOWN', 0))}</td>"
            f"<td>{slop_n}</td>"
            f"<td>{tx_done}/{tx_tot}</td>"
            f"<td>{tg_done}/{tg_tot}</td>"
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
            cells = []
            for v in variants:
                lbl = str(v.get("label") or "")
                st = statuses.get(lbl)
                if st == "no_fault_observed":
                    cells.append('<td class="muted">No fault observed</td>')
                else:
                    if st not in _SARIF_LEVEL:
                        st = "UNKNOWN"
                    count = f" ({int(rcounts[lbl])})" if lbl in rcounts else ""
                    cells.append(f'<td><span class="badge b-{st.lower()}">{st}{count}</span></td>')
            tr_cls = ' class="diff-row"' if differs else ""
            mrows.append(f'<tr{tr_cls}><td><code>{escape(rid)}</code></td>{"".join(cells)}</tr>')
        matrix_html = (
            '<section class="card">'
            '<h2>Rule comparison matrix</h2>'
            '<p class="meta">Highlighted rows differ between variants. No composite quality score is computed.</p>'
            '<div style="overflow-x:auto"><table>'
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
  .variant-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(320px, 1fr)); gap: 14px; margin-top: 10px; }}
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
    <p class="meta">Automated Pareto frontier (FAIL, AI-slop, REVIEW): <strong>{pareto_text}</strong>.
    Only variants with no UNKNOWN findings and no unmeasured text or targets are eligible.</p>
    <p class="meta">{escape(boundary)}</p>
  </header>
  <section class="card">
    <h2>Variant summary ({len(variants)})</h2>
    <div style="overflow-x:auto">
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
