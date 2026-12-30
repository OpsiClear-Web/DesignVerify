"""Multi-variant HTML comparison for prototype bakeoffs (Exhaust the Design Space).

Compares 2–6 candidate pages under identical automated checks (and optional brief
scope) with zero composite quality scores: reports per-variant fault counts,
AI-slop hits, rule-level diffs, and the automated Pareto non-dominated frontier.
"""
from __future__ import annotations

import asyncio
from collections import Counter
from pathlib import Path
from typing import Any

import catalog
import chrome
import decisions as dec_mod
import intent
import livecheck
import measurement
import pagecheck
import self_verify
import ui_model


EPISTEMIC_BOUNDARY = (
    "Per Constitution A1.1/A7.3, variant comparison reports automated fault counts, "
    "AI-slop hits, and the Pareto frontier across FAIL, adverse AI-slop and unresolved REVIEW. "
    "Supported intentional and exempt reviews stay in the totals but count against neither "
    "the REVIEW nor the AI-slop measure. "
    "Only variants with complete automated measurements enter the frontier: no UNKNOWN "
    "findings and no unmeasured text or targets. A cell without findings is UNKNOWN unless "
    "the variant is complete and that rule was sampled. No fault observed is not a PASS. "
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
        (v["label"], (v["counts"]["FAIL"], v["adverse_ai_slop_findings"], v["measurement"]["reviews"]["unresolved"]))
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
                    "statuses": {},
                    "counts": dict.fromkeys(labels, 0),
                    "reviews": {},
                }
            row = rows[rid]
            row["counts"][label] += 1
            if status == "REVIEW":
                reviews = row["reviews"].setdefault(label, {})
                decision = intent.disposition(finding)
                reviews[decision] = reviews.get(decision, 0) + 1
            statuses = row["statuses"]
            if priority[status] > priority.get(statuses.get(label), 0):
                statuses[label] = status

    # Keep real findings, including REVIEWs, even on incomplete variants.
    # UNKNOWN without a finding is a coverage gap, not another counted fault.
    for variant in variants:
        label = variant["label"]
        sampled = variant.get("sampled_rules", ()) if variant["complete"] else ()
        for rid, row in rows.items():
            if label not in row["statuses"]:
                row["statuses"][label] = "no_fault_observed" if rid in sampled else "UNKNOWN"
    matrix = [rows[rid] for rid in sorted(rows)]
    for row in matrix:
        statuses, reviews = row["statuses"], row["reviews"]
        first_status, first_reviews = statuses[labels[0]], reviews.get(labels[0])
        row["differs"] = any(
            statuses[label] != first_status or reviews.get(label) != first_reviews for label in labels
        )
    return matrix, [row["rule"] for row in matrix if row["differs"]]


def _variant_row(
    target: str,
    label: str,
    page: dict,
    ui: dict | None,
    active_must_rules: set[str] | None,
) -> dict[str, Any]:
    rules: dict[str, set[str]] = {status: set() for status in ("FAIL", "REVIEW", "UNKNOWN")}
    ai_slop_n = 0
    adverse_ai_slop_n = 0
    findings = []
    seen: set[tuple[str, ...]] = set()
    unknown_reasons: set[str] = set()
    for f in self_verify._findings(page, ui):
        if not isinstance(f, dict) or self_verify._is_placeholder_finding(f):
            continue
        status, rule = f.get("status"), f.get("rule")
        reason = str(f.get("reason") or "")
        if status == "UNKNOWN":
            reason = reason or str(f.get("observed") or "unknown")
            unknown_reasons.add(reason)
        key = (*intent.finding_key(f), reason, str(f.get("disposition_reason") or ""))
        if key in seen:
            continue
        seen.add(key)
        findings.append(self_verify._compact_finding(f))
        if self_verify._is_ai_slop_finding(f):
            ai_slop_n += 1
            if status == "FAIL" or intent.disposition(f) == "unresolved":
                adverse_ai_slop_n += 1
        if status in rules and rule:
            rules[status].add(rule)
    summary = measurement.summarize(page, ui, findings=findings)
    row: dict[str, Any] = {
        "label": label,
        "target": target,
        "measurement": summary,
        "sampled_rules": sorted(page["sampled_rules"]),
        "counts": summary["counts"],
        "complete": summary["complete"],
        "ai_slop_findings": ai_slop_n,
        "adverse_ai_slop_findings": adverse_ai_slop_n,
        "text_runs": summary["text_runs"],
        "text_unmeasured": summary["text_unmeasured"],
        "text_skipped": summary["text_skipped"],
        "targets": summary["targets"],
        "targets_unmeasured": summary["targets_unmeasured"],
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

    steps = livecheck.load_steps(steps_path) if steps_path else ()
    intents_doc = ui_model.load_json_or_yaml(Path(intents_path)) if intents_path else None
    screenshots: dict[str, str] = {}

    async def measure_all():
        variants = []
        async with self_verify._browser(live=live, targets=target_list) as browser:
            for target, label in zip(target_list, _variant_labels(target_list)):
                page, ui = await self_verify._measure_target_async(
                    browser, target, root, bounds, adopted_ids, touch=touch, pixels=pixels, live=live, steps=steps,
                    include_ui=include_ui, intents_doc=intents_doc, screenshot=capture_screenshots, collect_rules=True,
                )
                if shot := page.get("_screenshot"):
                    screenshots[label] = shot
                variants.append(_variant_row(target, label, page, ui if include_ui else None, active_must_rules))
        return variants

    with chrome.wait_for_turn():
        variants = asyncio.run(measure_all())
    rule_matrix, differing_rules = _build_rule_matrix(variants)
    out = {
        "schema_version": "compare/1",
        "brief": str(brief_path) if brief_path is not None else None,
        "variant_count": len(variants),
        "variants": variants,
        "rule_matrix": rule_matrix,
        "differing_rules": differing_rules,
        "pareto_frontier": _compute_pareto_frontier(variants),
        "epistemic_boundary": EPISTEMIC_BOUNDARY,
    }
    if screenshots:
        out["_screenshots"] = screenshots
    return out
