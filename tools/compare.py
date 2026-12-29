"""Multi-variant HTML comparison for prototype bakeoffs (Exhaust the Design Space).

Compares 2–6 candidate pages under identical automated checks (and optional brief
scope) with zero composite quality scores: reports per-variant fault counts,
AI-slop hits, rule-level diffs, and the automated Pareto non-dominated frontier.
"""
from __future__ import annotations

import asyncio
from collections import Counter
from collections.abc import Iterable
from itertools import chain
from pathlib import Path
from typing import Any

import catalog
import chrome
import decisions as dec_mod
import pagecheck
import self_verify
import ui_extract
import ui_model


EPISTEMIC_BOUNDARY = (
    "Per Constitution A1.1/A7.3, variant comparison reports automated fault counts, "
    "AI-slop hits, and the Pareto non-dominated frontier across (FAIL, AI-slop, REVIEW). "
    "Only variants with complete automated measurements enter the frontier: no UNKNOWN "
    "findings and no unmeasured text or targets. No fault observed is not a PASS. "
    "This is neither a composite taste score nor certification. Human comprehension, "
    "visual judgement, and REVIEW items require independent human review."
)


def _variant_labels(targets: list[str] | tuple[str, ...]) -> list[str]:
    raw_names = []
    for t in targets:
        s = str(t)
        if s.lower().startswith(("http://", "https://")):
            tail = s.rstrip("/").rsplit("/", 1)[-1] or s
            raw_names.append(tail)
        else:
            raw_names.append(Path(s).name or s)
    freq = Counter(raw_names)
    labels: list[str] = []
    used: Counter[str] = Counter()
    for t, base in zip(targets, raw_names):
        if freq[base] == 1:
            labels.append(base)
            continue
        s = str(t)
        if not s.lower().startswith(("http://", "https://")):
            parent = Path(s).parent.name
            cand = f"{parent}/{base}" if parent else base
        else:
            cand = base
        used[cand] += 1
        labels.append(cand if used[cand] == 1 else f"{cand} #{used[cand]}")
    return labels


def _compact_variant_finding(finding: dict) -> dict[str, Any]:
    out = {
        "status": finding.get("status"),
        "rule": finding.get("rule"),
        "audit": finding.get("audit"),
        "where": finding.get("where"),
        "observed": finding.get("observed"),
        "next": finding.get("next"),
    }
    for key in ("reason", "scheme", "state", "disposition", "disposition_reason"):
        if finding.get(key):
            out[key] = finding[key]
    return out


def summarize_compare(report: dict) -> dict[str, Any]:
    """Keep coverage, completeness, UNKNOWN reasons and the matrix without finding lists."""
    return {
        "schema_version": report.get("schema_version", "compare/1"),
        "brief": report.get("brief"),
        "variant_count": report.get("variant_count", len(report.get("variants") or ())),
        "variants": [
            {k: v for k, v in row.items() if k != "findings"}
            for row in (report.get("variants") or ())
        ],
        "rule_matrix": report.get("rule_matrix") or [],
        "differing_rules": report.get("differing_rules") or [],
        "pareto_frontier": report.get("pareto_frontier") or [],
        "epistemic_boundary": report.get("epistemic_boundary", EPISTEMIC_BOUNDARY),
    }


def _compute_pareto_frontier(variants: list[dict[str, Any]]) -> list[str]:
    points = [
        (v["label"], (v["counts"]["FAIL"], v["ai_slop_findings"], v["counts"]["REVIEW"]))
        for v in variants if v["complete"]
    ]
    # Equal points tie; a dominator must improve at least one count and worsen none.
    return [
        label for label, point in points
        if not any(
            other != point and all(a <= b for a, b in zip(other, point))
            for _, other in points
        )
    ]


def _build_rule_matrix(variants: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[str]]:
    priority = {"no_fault_observed": 0, "REVIEW": 1, "UNKNOWN": 2, "FAIL": 3}
    labels = [v["label"] for v in variants]
    rows: dict[str, dict[str, Any]] = {}
    for variant in variants:
        label = variant["label"]
        for finding in variant["findings"]:
            rid, status = finding["rule"], finding["status"]
            if not rid or status not in ("FAIL", "UNKNOWN", "REVIEW"):
                continue
            if rid not in rows:
                rows[rid] = {
                    "rule": rid,
                    "statuses": dict.fromkeys(labels, "no_fault_observed"),
                    "counts": dict.fromkeys(labels, 0),
                }
            row = rows[rid]
            row["counts"][label] += 1
            statuses = row["statuses"]
            if priority[status] > priority[statuses[label]]:
                statuses[label] = status

    matrix = [rows[rid] for rid in sorted(rows)]
    for row in matrix:
        row["differs"] = len(set(row["statuses"].values())) > 1
    return matrix, [row["rule"] for row in matrix if row["differs"]]


def _variant_row(
    target: str,
    label: str,
    m_counts: dict,
    raw_findings: Iterable[dict],
    active_must_rules: set[str] | None,
) -> dict[str, Any]:
    counts = {"FAIL": 0, "REVIEW": 0, "UNKNOWN": 0}
    rules: dict[str, set[str]] = {status: set() for status in counts}
    ai_slop_n = 0
    findings = []
    seen: set[tuple[str, ...]] = set()
    unknown_reasons: set[str] = set()
    for f in raw_findings:
        if not isinstance(f, dict) or self_verify._is_placeholder_finding(f):
            continue
        status, rule = f.get("status"), f.get("rule")
        reason = str(f.get("reason") or "")
        if status == "UNKNOWN":
            reason = reason or str(f.get("observed") or "unknown")
            unknown_reasons.add(reason)
        key = (
            str(rule or ""),
            str(f.get("audit") or ""),
            str(f.get("where") or ""),
            str(status or ""),
            str(f.get("scheme") or ""),
            str(f.get("state") or ""),
            reason,
            str(f.get("disposition") or ""),
            str(f.get("disposition_reason") or ""),
        )
        if key in seen:
            continue
        seen.add(key)
        findings.append(_compact_variant_finding(f))
        if self_verify._is_ai_slop_finding(f):
            ai_slop_n += 1
        if status in counts:
            counts[status] += 1
            if rule:
                rules[status].add(rule)
    text_unmeasured = m_counts["text_unmeasured"]
    targets_unmeasured = m_counts["targets_unmeasured"]
    row: dict[str, Any] = {
        "label": label,
        "target": target,
        "counts": counts,
        "complete": counts["UNKNOWN"] == 0 and text_unmeasured == 0 and targets_unmeasured == 0,
        "ai_slop_findings": ai_slop_n,
        "text_runs": m_counts["text_runs"],
        "text_unmeasured": text_unmeasured,
        "targets": m_counts["targets"],
        "targets_unmeasured": targets_unmeasured,
        "failed_rules": sorted(rules["FAIL"]),
        "review_rules": sorted(rules["REVIEW"]),
        "unknown_rules": sorted(rules["UNKNOWN"]),
        "unknown_reasons": sorted(unknown_reasons),
        "findings": findings,
    }
    if active_must_rules is not None:
        row["brief_active_must_failed"] = sorted(rules["FAIL"] & active_must_rules)
    return row


def run_compare(
    targets: list[str] | tuple[str, ...],
    *,
    root: str | None = None,
    brief_path: str | None = None,
    touch: bool = False,
    pixels: bool = False,
    live: bool = False,
    steps_path: str | None = None,
    include_ui: bool = True,
    intents_path: str | None = None,
    capture_screenshots: bool = False,
) -> dict[str, Any]:
    """Compare 2–6 candidate variants under identical automated checks (no composite score)."""
    target_list = [str(t) for t in (targets or ())]
    if not (2 <= len(target_list) <= 6):
        raise ValueError("Provide between 2 and 6 variant targets to compare.")
    if steps_path and not live:
        raise ValueError("steps_path requires live=True")
    if intents_path and not include_ui:
        raise ValueError("intents_path requires UI checks (include_ui=True).")

    bundle = catalog.load_bundle("default")
    profile, _, _, _, _, rules = bundle["catalog"]
    bounds = pagecheck.limits(profile["targets"], touch=touch)
    adopted_ids = frozenset(bundle["by_rule"])
    active_must_rules: set[str] | None = None
    if brief_path is not None:
        brief = dec_mod.load_brief(Path(brief_path))
        ctx = dec_mod.context_from(brief, bundle["decisions"])
        selected = dec_mod.select(ctx, bundle["decisions"])
        active_must_rules = {
            rid
            for d in selected
            if d["status"] == "active"
            for rid in d["rules"]
            if rules.get(rid, {}).get("level") == "must"
        }

    steps: list[dict] = []
    if steps_path:
        import livecheck

        steps = livecheck.load_steps(steps_path)
    intents_doc = ui_model.load_json_or_yaml(Path(intents_path)) if intents_path else None
    labels = _variant_labels(target_list)

    screenshots: dict[str, str] = {}

    async def measure_variant(browser, target: str, label: str) -> dict[str, Any]:
        if live:
            import livecheck

            measured = await livecheck._inspect_live_async(
                target, bounds, touch=touch, root=root, steps=steps, browser=browser,
            )
        else:
            kept = list(browser.contexts)
            try:
                measured = await asyncio.wait_for(
                    pagecheck._inspect(
                        browser, pagecheck._source(target, root), bounds,
                        touch=touch, pixels=pixels, screenshot=capture_screenshots,
                    ),
                    timeout=120.0,
                )
                if shot := measured.get("_screenshot"):
                    screenshots[label] = shot
            finally:
                for ctx in list(browser.contexts):
                    if ctx not in kept:
                        await chrome.close_async(context=ctx)

        findings = measured.get("findings") or ()
        if include_ui:
            snaps, beh = await ui_extract._extract_async(
                target, root=root, live=live, touch=touch, steps=steps, browser=browser,
            )
            ui_rep = ui_model.audit_ui_model(
                snaps, behavior=beh, intents=intents_doc, adopted_rules=adopted_ids,
            )
            ui_model.require_valid_audit(ui_rep)
            findings = chain(findings, ui_rep.get("findings") or ())
        return _variant_row(target, label, measured["counts"], findings, active_must_rules)

    async def measure_all() -> list[dict[str, Any]]:
        from playwright.async_api import async_playwright

        playwright = browser = None
        try:
            playwright = await async_playwright().start()
            offline = not any(t.lower().startswith("https://") for t in target_list)
            browser = await chrome.launch(playwright, offline=offline)
            return [
                await measure_variant(browser, target, label)
                for target, label in zip(target_list, labels)
            ]
        finally:
            await chrome.close_async(browser, playwright)

    chrome.wait_for_turn()
    touch, pixels, live = bool(touch), bool(pixels), bool(live)
    include_ui, capture_screenshots = bool(include_ui), bool(capture_screenshots)
    variants = asyncio.run(measure_all())
    rule_matrix, differing_rules = _build_rule_matrix(variants)
    out = self_verify._sanitize_json({
        "schema_version": "compare/1",
        "brief": str(brief_path) if brief_path is not None else None,
        "variant_count": len(variants),
        "variants": variants,
        "rule_matrix": rule_matrix,
        "differing_rules": differing_rules,
        "pareto_frontier": _compute_pareto_frontier(variants),
        "epistemic_boundary": EPISTEMIC_BOUNDARY,
    })
    if screenshots:
        out["_screenshots"] = screenshots
    return out
