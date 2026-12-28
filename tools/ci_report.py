"""CI/CD reporting helpers: baseline diffing, SARIF 2.1.0 export, and annotated HTML reports."""
from __future__ import annotations

from collections import Counter
from html import escape
import math
import re


_NODE_SUFFIX = re.compile(r"\s+\[childNodes\[\d+\]\]$")
_SARIF_LEVEL = {"FAIL": "error", "REVIEW": "warning", "UNKNOWN": "note"}


def _base_where(where: str | None) -> str:
    if not where:
        return ""
    return _NODE_SUFFIX.sub("", str(where)).strip()


def finding_fingerprint(row: dict) -> tuple[str, str, str, str, str]:
    """Stable fingerprint matching a finding across repeated CI runs."""
    return (
        str(row.get("rule") or ""),
        str(row.get("audit") or row.get("reason") or ""),
        str(row.get("status") or ""),
        _base_where(row.get("where")),
        str(row.get("scheme") or ""),
    )


def _baseline_fingerprints(doc: dict) -> set[tuple[str, str, str, str, str]]:
    if not isinstance(doc, dict):
        raise ValueError("Baseline JSON must be an object.")
    fps: set[tuple[str, str, str, str, str]] = set()
    for row in doc.get("findings") or ():
        if isinstance(row, dict) and row.get("rule"):
            fps.add(finding_fingerprint(row))
    if not fps and isinstance(doc.get("rules"), list):
        for r in doc["rules"]:
            if isinstance(r, dict) and r.get("status") in ("failed", "unverified"):
                fps.add((str(r.get("id") or ""), "", str(r.get("status") or "").upper(), "", ""))
    return fps


def apply_baseline(report: dict, baseline_doc: dict) -> dict:
    """Filter out findings already present in a baseline JSON report and record diff stats."""
    if not isinstance(baseline_doc, dict):
        raise ValueError("Baseline JSON must be an object.")
    prev_fps = _baseline_fingerprints(baseline_doc)
    if "findings" in report and isinstance(report["findings"], list):
        kept = []
        suppressed = 0
        current_fps: set[tuple[str, str, str, str, str]] = set()
        for row in report["findings"]:
            fp = finding_fingerprint(row)
            current_fps.add(fp)
            if fp in prev_fps:
                suppressed += 1
            else:
                kept.append(row)
        report["findings"] = kept
        counts = report.setdefault("counts", {})
        if "FAIL" in counts or "REVIEW" in counts or "UNKNOWN" in counts:
            tally = Counter(r.get("status") for r in kept)
            counts["FAIL"] = tally["FAIL"]
            counts["REVIEW"] = tally["REVIEW"]
            counts["UNKNOWN"] = tally["UNKNOWN"]
        report["baseline"] = {
            "previous_total": len(prev_fps),
            "suppressed": suppressed,
            "new_count": len(kept),
            "resolved_count": len(prev_fps - current_fps),
        }
        return report

    if isinstance(report.get("rules"), list):
        kept_rules = []
        suppressed = 0
        current_fps = set()
        for r in report["rules"]:
            if r.get("status") in ("failed", "unverified"):
                fp = (str(r.get("id") or ""), "", str(r.get("status") or "").upper(), "", "")
                current_fps.add(fp)
                if fp in prev_fps:
                    suppressed += 1
                    continue
            kept_rules.append(r)
        report["rules"] = kept_rules
        report["baseline"] = {
            "previous_total": len(prev_fps),
            "suppressed": suppressed,
            "new_count": sum(1 for r in kept_rules if r.get("status") in ("failed", "unverified")),
            "resolved_count": len(prev_fps - current_fps),
        }
    return report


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
            yield rid, row.get("status", "REVIEW"), row.get("observed", ""), row.get("where", ""), meta, row.get("next", "")
    elif isinstance(report.get("rules"), list):
        for r in report["rules"]:
            if not isinstance(r, dict):
                continue
            st = r.get("status")
            if st == "failed":
                yield r.get("id", ""), "FAIL", r.get("title", ""), r.get("id", ""), r, r.get("remedy", "")
            elif st == "unverified":
                yield r.get("id", ""), "UNKNOWN", r.get("title", ""), r.get("id", ""), r, r.get("remedy", "")


def to_sarif(report: dict, target: str, *, version: str = "unknown", rules_meta: dict | None = None) -> dict:
    """Convert a DesignVerify check or audit report to strict SARIF 2.1.0 JSON."""
    driver_rules: dict[str, dict] = {}
    results: list[dict] = []

    for rid, status, observed, where, meta, fix in _iter_sarif_items(report, rules_meta):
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
            "level": _SARIF_LEVEL.get(status, "note"),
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
    return boxes


def render_html_report(
    report: dict,
    target: str,
    *,
    screenshot_b64: str | None = None,
    rules_meta: dict | None = None,
) -> str:
    """Render a self-contained, offline, XSS-safe annotated HTML report."""
    meta_map = rules_meta if isinstance(rules_meta, dict) else (report.get("rules") if isinstance(report.get("rules"), dict) else {})
    if isinstance(report.get("findings"), list):
        findings = [r for r in report["findings"] if isinstance(r, dict)]
    elif isinstance(report.get("rules"), list):
        findings = []
        for r in report["rules"]:
            if not isinstance(r, dict):
                continue
            st = r.get("status")
            if st == "failed":
                norm_status = "FAIL"
            elif st == "unverified":
                norm_status = "UNKNOWN"
            else:
                continue
            rid = r.get("id", "")
            findings.append({
                "status": norm_status,
                "rule": rid,
                "where": rid,
                "observed": r.get("title", ""),
                "next": r.get("remedy", ""),
                "tier": r.get("tier"),
                "axiom": r.get("axiom"),
            })
    else:
        findings = []
    counts = report.get("counts") or {}
    boxes = _box_index(report)
    names = report.get("names") or {}

    overlays = []
    rows_html = []
    color_map = {"FAIL": "#b91c1c", "REVIEW": "#b45309", "UNKNOWN": "#475569"}
    slot_offsets: dict[tuple[int, int], float] = {}

    for idx, row in enumerate(findings, 1):
        status = str(row.get("status") or "UNKNOWN")
        rid = str(row.get("rule") or "")
        where = str(row.get("where") or "document")
        meta = meta_map.get(rid) or row
        if not isinstance(meta, dict):
            meta = row
        label = row.get("where_label") or names.get(where, where)
        stroke = color_map.get(status, "#475569")

        box = boxes.get(where) or boxes.get(_base_where(where))
        if box and 0 <= box["x"] < 1280 and 0 <= box["y"] < 800 and box["w"] > 0 and box["h"] > 0:
            x, y = max(0.0, float(box["x"])), max(0.0, float(box["y"]))
            w, h = min(1280.0 - x, float(box["w"])), min(800.0 - y, float(box["h"]))
            badge_y = max(0.0, y - 18.0)
            pill_w = max(22.0, len(str(idx)) * 7.5 + 8.0)
            slot = (round(x / 8.0), round(badge_y / 8.0))
            offset = slot_offsets.get(slot, 0.0)
            bx = min(1280.0 - pill_w, x + offset)
            slot_offsets[slot] = offset + pill_w + 2.0
            overlays.append(
                f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" '
                f'fill="none" stroke="{stroke}" stroke-width="2.5"/>'
                f'<rect x="{bx:.1f}" y="{badge_y:.1f}" width="{pill_w:.1f}" height="18" fill="{stroke}"/>'
                f'<text x="{bx + pill_w / 2.0:.1f}" y="{badge_y + 13.0:.1f}" fill="#fff" '
                f'font-size="11" font-weight="700" text-anchor="middle">{idx}</text>'
            )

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
        detection_text = " ".join(det_parts)

        rows_html.append(
            f'<tr>'
            f'<td>{idx}</td>'
            f'<td><span class="badge b-{escape(status.lower())}">{escape(status)}</span></td>'
            f'<td><code>{escape(rid)}</code><br><small>{escape(str(meta.get("tier") or ""))} {escape(str(meta.get("axiom") or ""))}</small></td>'
            f'<td>{escape(str(label))}</td>'
            f'<td>{escape(detection_text)}</td>'
            f'<td>{escape(str(row.get("next") or meta.get("remedy") or ""))}</td>'
            f'</tr>'
        )

    fail_rules = {str(r.get("rule") or "") for r in findings if r.get("status") == "FAIL" and r.get("rule")}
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
        if top_hyp:
            mech_ids = [str(mid) for mid in (top_hyp.get("mechanisms") or ())]
            labels = list(top_hyp.get("labels") or ())
            remedies = list(top_hyp.get("remedies") or ())
            for i, mid in enumerate(mech_ids):
                m = cand_map.get(mid)
                if m:
                    covered = [str(r) for r in (m.get("covered") or ())]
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
                '<p class="meta">Advisory root-cause hypotheses and proposed corrections only — confirm independently and re-run DesignVerify after editing; never certifies a page or product.</p>'
                '</section>'
            )

    shot_html = ""
    if screenshot_b64:
        shot_html = (
            '<section class="card"><h2>Viewport annotations (1280 × 800)</h2>'
            '<div class="shot-wrap">'
            f'<img src="data:image/png;base64,{escape(screenshot_b64)}" alt="Rendered viewport screenshot" width="1280" height="800">'
            f'<svg viewBox="0 0 1280 800" preserveAspectRatio="none" aria-hidden="true">{"".join(overlays)}</svg>'
            '</div></section>'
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

    fail_n = counts["FAIL"] if "FAIL" in counts else sum(1 for r in findings if r.get("status") == "FAIL")
    rev_n = counts["REVIEW"] if "REVIEW" in counts else sum(1 for r in findings if r.get("status") == "REVIEW")
    unk_n = counts["UNKNOWN"] if "UNKNOWN" in counts else sum(1 for r in findings if r.get("status") == "UNKNOWN")
    tbody = "\n".join(rows_html) or '<tr><td colspan="6">No findings in this report.</td></tr>'

    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>DesignVerify Report — {escape(str(target))}</title>
<style>
  body {{ font: 14px/1.5 system-ui, -apple-system, sans-serif; margin: 24px; color: #111827; background: #f8fafc; }}
  h1, h2 {{ margin: 0 0 12px; }}
  .meta {{ color: #475569; margin: 4px 0 12px; }}
  .card {{ background: #fff; border: 1px solid #cbd5e1; border-radius: 4px; padding: 16px; margin-bottom: 20px; }}
  .stats {{ display: flex; gap: 16px; flex-wrap: wrap; margin: 8px 0 4px; }}
  .stat {{ padding: 6px 12px; border: 1px solid #cbd5e1; border-radius: 4px; font-weight: 700; }}
  .shot-wrap {{ position: relative; display: inline-block; max-width: 100%; line-height: 0; box-sizing: border-box; border: 1px solid #94a3b8; }}
  .shot-wrap img {{ display: block; max-width: 100%; height: auto; }}
  .shot-wrap svg {{ position: absolute; inset: 0; width: 100%; height: 100%; pointer-events: none; }}
  table {{ width: 100%; border-collapse: collapse; }}
  th, td {{ text-align: left; vertical-align: top; border-bottom: 1px solid #e2e8f0; padding: 8px; }}
  td {{ overflow-wrap: anywhere; }}
  th {{ background: #f1f5f9; font-size: 12px; text-transform: uppercase; letter-spacing: .04em; }}
  .badge {{ display: inline-block; padding: 2px 6px; border-radius: 3px; color: #fff; font-size: 11px; font-weight: 700; }}
  .b-fail {{ background: #b91c1c; }}
  .b-review {{ background: #b45309; }}
  .b-unknown {{ background: #475569; }}
  code {{ font-family: ui-monospace, monospace; font-size: 12px; }}
</style>
</head>
<body>
<header class="card">
  <h1>DesignVerify Report</h1>
  <p class="meta">Target: <code>{escape(str(target))}</code></p>
  <div class="stats">
    <span class="stat">FAIL: {escape(str(fail_n))}</span>
    <span class="stat">REVIEW: {escape(str(rev_n))}</span>
    <span class="stat">UNKNOWN: {escape(str(unk_n))}</span>
  </div>
  {ax_html}
  {base_html}
  <p class="meta">{escape(str(report.get("scope") or ""))}</p>
</header>
{shot_html}
{corr_html}
<section class="card">
  <h2>Findings ({len(findings)})</h2>
  <div style="overflow-x:auto">
  <table>
    <thead><tr><th>#</th><th>Status</th><th>Rule</th><th>Element</th><th>Detection</th><th>Proposed correction</th></tr></thead>
    <tbody>{tbody}</tbody>
  </table>
  </div>
</section>
</body>
</html>
"""
