"""Closed-loop self-verification gate across formal ontology, public surfaces, live exploration, and repair convergence."""
from __future__ import annotations

import asyncio
from collections import Counter, defaultdict
from collections.abc import Iterable
from contextlib import asynccontextmanager
from hashlib import sha256
from itertools import chain
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from typing import Any

import benchmark
import catalog
import chrome
import intent
import livecheck
import measurement
import ontology
import pagecheck
import repair_visual
import ui_extract
import ui_model


ROOT = Path(__file__).resolve().parent.parent

SELF_PAGES: tuple[tuple[str, str], ...] = (
    ("state:home", "index.html"),
    ("state:audit", "audit.html"),
    ("state:constitution", "views/constitution.html"),
    ("state:rules", "views/rules.html"),
    ("state:cases", "views/cases.html"),
    ("state:examples", "views/examples.html"),
    ("state:references", "views/references.html"),
    ("state:lean", "views/lean.html"),
)

LIVE_EXPLORE_PAGES: tuple[str, ...] = (
    "index.html",
    "audit.html",
    "views/constitution.html",
)

# pagecheck's DesignVerify/site/v2 witness for <span id="sample">D-1042</span>
# in #chart-check > #contrast. It binds the caption, role and surrounding context;
# a duplicate ID yields no anchor. Review any change to the lesson before updating.
_HOME_SAMPLE_ANCHOR = "41400a639b4afdba2dcdbf551d15c6fb83a96215b185b6f73ae5a89e317e1441"

EPISTEMIC_BOUNDARY = (
    "Per Constitution A1.1/A7.3, closed-loop self-verification checks formal invariants, "
    "ontology consistency, sampled automated faults, and deterministic repair convergence. "
    "It does not certify a page or product. Human comprehension, usability judgment, and REVIEW items "
    "require independent human evidence."
)

AI_SLOP_RULES: frozenset[str] = frozenset({
    "state-aria-reference-integrity",
    "state-placeholder-content",
    "shape-false-affordance",
    "state-generative-consistency",
})

AI_SLOP_AUDITS: frozenset[str] = frozenset({
    "dangling-aria-ref",
    "placeholder-stub-text",
    "decorative-control-mimic",
    "tautological-alt",
    "generic-aria-label",
    "empty-hash-control",
    "unfocusable-aria-control",
    "nested-interactive",
    "aria-state-mismatch",
    "stub-click-handler",
    "placeholder-asset-url",
    "broken-image-live",
    "stale-aria-state",
    "dead-button-live",
    "stub-alert-control",
    "runtime-page-error",
    "broken-local-resource",
    "cross-view-nav-drift",
})


def _is_ai_slop_finding(finding: dict) -> bool:
    return (
        finding.get("status") in ("FAIL", "REVIEW")
        and (
            finding.get("rule") in AI_SLOP_RULES
            or finding.get("audit") in AI_SLOP_AUDITS
        )
    )


# A read-only textbox has measurable DOM text. Native input paint would
# make both static renderings incomplete, irrespective of the label fix.
_FLAWED_CONVERGENCE_HTML = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Convergence Specimen</title>
<style>
  body { margin: 0; font-family: Arial, sans-serif; font-size: 16px; line-height: 1.5; color: #1a1f24; background: #ffffff; }
  main { max-width: 720px; margin: 0 auto; padding: 24px; }
  .muted { color: #9a9a9a; background: #ffffff; }
  .big { font-size: 28px; font-weight: 700; margin: 0 0 12px; }
  .fake { cursor: pointer; display: inline-block; padding: 12px 16px; border: 1px solid #1a1f24; }
  [role=textbox] { padding: 12px; border: 1px solid #1a1f24; margin-bottom: 12px; }
</style></head>
<body>
  <main>
    <div id="settings-title" class="big">Account Settings</div>
    <p id="security-notice" class="muted">Important security notice rendered too faintly.</p>
    <p>Ordinary paragraph copy for median typography measurement.</p>
    <p>Second paragraph copy for median typography measurement.</p>
    <p id="account-tier">Lorem ipsum dolor sit amet for {{account.tier}} preview.</p>
    <p><a id="reset-preferences" href="javascript:void(0)">Reset preferences</a></p>
    <form>
      <span>Display name</span>
      <div id="display-name" role="textbox" aria-readonly="true" tabindex="0" aria-describedby="missing-account-hint">Alex Chen</div>
      <div id="save-changes" class="fake" onclick="void 0">Save changes</div>
      <div id="manage-tokens" role="button">Manage tokens</div>
    </form>
  </main>
</body></html>"""

_REPAIRED_CONVERGENCE_HTML = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Convergence Specimen</title>
<style>
  body { margin: 0; font-family: Arial, sans-serif; font-size: 16px; line-height: 1.5; color: #1a1f24; background: #ffffff; }
  main { max-width: 720px; margin: 0 auto; padding: 24px; }
  h1 { font-size: 28px; font-weight: 700; line-height: 1.25; margin: 0 0 12px; }
  [role=textbox] { padding: 12px; border: 1px solid #1a1f24; margin-bottom: 12px; }
  button { font: inherit; min-height: 44px; min-width: 44px; padding: 8px 16px; border: 1px solid #1a1f24; background: #f2f5f7; color: #1a1f24; cursor: pointer; }
  .panel { background: #f2f5f7; padding: 16px; border: 1px solid #7b8794; margin-top: 12px; }
</style></head>
<body>
  <main>
    <h1 id="settings-title">Account Settings</h1>
    <p id="security-notice">Changing your password signs out other devices.</p>
    <p>Ordinary paragraph copy for median typography measurement.</p>
    <p>Second paragraph copy for median typography measurement.</p>
    <p id="account-tier">Account tier details load from the active workspace settings.</p>
    <form>
      <span id="display-label">Display name</span>
      <div id="display-name" role="textbox" aria-readonly="true" tabindex="0" aria-labelledby="display-label display-value"
           aria-describedby="display-name-hint"><span id="display-value">Alex Chen</span></div>
      <span id="display-name-hint">Shown on team activity logs.</span>
      <button id="save-changes" type="submit">Save changes</button>
      <button id="reset-preferences" type="button">Reset preferences</button>
      <button id="manage-tokens" type="button">Manage tokens</button>
    </form>
    <p>Important diagnostic identifier shown completely without truncation.</p>
  </main>
</body></html>"""

# The nine-rule detector specimen deliberately rewrites content and replaces
# actions. Test repair attribution separately on an actual same-content edit.
_REPLAY_CONVERGENCE_HTML = _REPAIRED_CONVERGENCE_HTML.replace(
    '<p id="security-notice">', '<p id="security-notice" style="color:#999">',
).replace(">Save changes</button>", "></button>")

_CONVERGENCE_SEEDED_RULES: tuple[str, ...] = (
    "color-contrast",
    "shape-signifiers",
    "state-semantic-structure",
    "state-forms",
    "state-accessible-names",
    "state-aria-reference-integrity",
    "state-placeholder-content",
    "state-dead-controls",
    "state-keyboard",
)


def _compact_finding(finding: dict, where: str | None = None) -> dict[str, Any]:
    out = {k: finding.get(k) for k in ("status", "rule", "audit", "where", "observed", "next")}
    if where is not None:
        out["where"] = where
    for key in ("reason", "scheme", "state", "entity_id"):
        if key in finding:
            out[key] = finding[key]
    out["disposition"] = intent.disposition(finding)
    out["disposition_reason"] = intent.explain(finding)
    return out


def partition_waived_fails(
    page_rel: str,
    findings: Iterable[dict],
    samples: dict | None = None,
) -> tuple[list[dict], list[dict]]:
    """Set aside only the landing lesson's independently identified initial failure."""
    failures = [f for f in findings if f.get("status") == "FAIL"]
    if page_rel != "index.html" or not samples:
        return failures, []
    anchors = samples.get("initial", {}).get("anchors", {})
    sites = [path for path, anchor in anchors.items() if anchor == _HOME_SAMPLE_ANCHOR]
    if len(sites) != 1:
        return failures, []

    # Flat runs always carry a scheme; the initial state omits its name.
    # An identical dark run is deduplicated by the sampler, not a second waiver.
    where = f"{sites[0]} [childNodes[0]]"
    matches = [
        i for i, f in enumerate(failures)
        if f.get("where") == where and f.get("rule") == "color-contrast"
        and "audit" not in f and "places" not in f and "entity_id" not in f
        and f.get("state", "initial") == "initial" and f.get("scheme") == "light"
        and f.get("foreground") == "#999999" and f.get("background") == ["#ffffff"]
        and f.get("observed") == "2.85:1" and f.get("limit") == 4.5
    ]
    if len(matches) != 1:
        return failures, []
    waived = [failures.pop(matches[0]) | {
        "waiver_reason": "Intentional 2.85:1 contrast counterexample specimen (#sample D-1042) for the interactive landing slider.",
    }]
    intent.annotate(waived)
    return failures, waived


@asynccontextmanager
async def _browser(*, live=False, targets=()):
    from playwright.async_api import async_playwright

    # Static HTTPS goes through pagecheck's bounded reader, never Chrome's network.
    offline = not live or not any(t.lower().startswith(("https://", "http://")) for t in targets if t)
    playwright = browser = None
    try:
        playwright = await async_playwright().start()
        browser = await chrome.launch(playwright, offline=offline)
        yield browser
    finally:
        await chrome.close_async(browser, playwright)


async def _inspect_page_shared(browser, target, root, bounds, *, timeout_s=120.0, **options):
    return await asyncio.wait_for(
        pagecheck._inspect(browser, pagecheck._source(target, root), bounds, **options),
        timeout=timeout_s,
    )


async def _measure_target_async(
    browser, target, root, bounds, adopted_ids, *, include_page=True, include_ui=True,
    live=False, steps=(), explore=False, max_states=8, intents_doc=None,
    touch=False, pixels=False, screenshot=False, looks=(), ax=False, evidence=None, collect_rules=False, visuals=None,
):
    """Keep the two detectors separate: a saved report may cover just one of them."""
    page, ui = {}, {}
    if include_page:
        if live:
            page = await livecheck._inspect_live_async(
                target, bounds, root=root, touch=touch, steps=steps, browser=browser, looks=looks, evidence=evidence,
                visuals=visuals,
            )
        else:
            capture = {"anchors": {}} if evidence is not None else None
            page = await _inspect_page_shared(
                browser, target, root, bounds, touch=touch, pixels=pixels, screenshot=screenshot, looks=looks, ax=ax,
                inject_result=capture, visuals=visuals,
            )
            if capture is not None:
                evidence["initial"] = capture
        if visuals is not None:
            # Even a capture missing on *both* sides must stay in the denominator.
            for state, sample in page["samples"].items():
                shots = visuals.setdefault(state, {})
                for scheme in sample["text"]:
                    shots.setdefault(scheme, (None, None))
        page["settings"] = measurement.settings(live=live, touch=touch, pixels=pixels, ax=ax, steps=steps)
        if collect_rules:
            page["sampled_rules"] = pagecheck.sampled_rules(page)
        # Discard geometry and labels before opening a second rendering.
        page.pop("observations", None)
        page.pop("names", None)
    if include_ui:
        snaps, behavior = await ui_extract._extract_async(
            target, root=root, live=live, touch=touch, steps=steps, explore=explore,
            max_states=max_states, browser=browser,
        )
        ui = ui_model.audit_ui_model(snaps, behavior=behavior, intents=intents_doc, adopted_rules=adopted_ids)
        ui_model.require_valid_audit(ui)
        ui.pop("closure")
        ui.pop("obligations")
        if not include_page:
            ui["settings"] = measurement.ui_settings(live=live, touch=touch, steps=steps)
        if evidence is not None:
            ui["_nodes"] = {snap["state_id"]: Counter(n["kind"] for n in snap["nodes"]) for snap in snaps}
            ui["states"] = list(ui["_nodes"])  # Static snapshots have no behaviour graph.
            ui["_controls"] = {snap["state_id"]: tuple(ui_extract._control_sites(snap)) for snap in snaps}
            ui["_unnamed"] = {}
            ui["_anchors"] = ui_model._node_anchors(snaps, unnamed=ui["_unnamed"])
    return page, ui


def _findings(page, ui):
    return chain(page.get("findings") or (), ui.get("findings", ()) if ui else ())


def _complete(report):
    counts = report.get("counts") or {}
    return (
        isinstance(report.get("findings"), list) and counts.get("complete") is True
        and not (counts.get("UNKNOWN") or counts.get("text_unmeasured") or counts.get("targets_unmeasured"))
    )


async def _run_repair_convergence_async(
    bounds: dict, adopted_ids: frozenset[str], *, browser
) -> dict[str, Any]:
    """Check detector sensitivity, genuine repairs and rejection of a rewritten specimen."""
    async def audit(html):
        path.write_text(html, encoding="utf-8")
        sites, visuals = {}, {}
        page, ui = await _measure_target_async(
            browser, str(path), None, bounds, adopted_ids, evidence=sites, visuals=visuals,
        )
        return page, ui, sites, visuals

    with TemporaryDirectory(prefix="dv-converge-") as tmp:
        path = Path(tmp) / "specimen.html"
        seeded = await audit(_FLAWED_CONVERGENCE_HTML)
        comparable = await audit(_REPLAY_CONVERGENCE_HTML)
        repaired = await audit(_REPAIRED_CONVERGENCE_HTML)

    edits, before_measurement, after_measurement = await _compare_measurements(browser, comparable, repaired)
    rewritten, _, _ = await _compare_measurements(browser, seeded, repaired)
    initial_fails = [f for f in _findings(*seeded[:2]) if f["status"] == "FAIL"]
    repaired_fails = [f for f in _findings(*repaired[:2]) if f["status"] == "FAIL"]
    initial_complete = all(map(_complete, seeded[:2]))
    repaired_complete = all(map(_complete, repaired[:2]))

    initial_rules = sorted({f["rule"] for f in initial_fails})
    missing_seeded = [r for r in _CONVERGENCE_SEEDED_RULES if r not in initial_rules]
    all_have_next = all(isinstance(f.get("next"), str) and f["next"].strip() for f in initial_fails)
    converged = (
        initial_complete and repaired_complete and not missing_seeded and all_have_next and not repaired_fails
        and edits["verdict"] == "converged" and {"color-contrast", "state-accessible-names"} <= set(edits["fixed_rules"])
        and rewritten["visuals_complete"] and rewritten["verdict"] == "incomplete" and bool(rewritten["unverified_fails"])
    )
    return {
        "passed": converged,
        "converged": converged,
        "seeded_rules": list(_CONVERGENCE_SEEDED_RULES),
        "missing_seeded_rules": missing_seeded,
        "same_site_repairs": edits["fixed_rules"],
        "before_measurement": before_measurement,
        "after_measurement": after_measurement,
        "no_regressions": edits["no_regressions"],
        "visuals": edits["visuals"],
        "visuals_complete": edits["visuals_complete"],
        "visual_scope": "Same-site repair replay. " + edits["visual_scope"],
        "incomplete_reasons": edits["incomplete_reasons"],
        "review_regressions": edits["review_regressions"],
        "rewritten_specimen": rewritten["verdict"],
        "rewritten_visuals": rewritten["visuals"],
        "rewritten_visuals_complete": rewritten["visuals_complete"],
        "all_initial_have_next": all_have_next,
        "initial_fail_count": len(initial_fails),
        "initial_failed_rules": initial_rules,
        "repaired_fail_count": len(repaired_fails),
        "repaired_failed_rules": sorted({f["rule"] for f in repaired_fails}),
        "repaired_fails": [_compact_finding(f) for f in repaired_fails],
        "initial_complete": initial_complete,
        "repaired_complete": repaired_complete,
    }


def run_repair_convergence_loop(profile: dict, adopted_ids: frozenset[str]) -> dict[str, Any]:
    """Sync wrapper for the deterministic 9-fault Flawed -> Diagnose -> Repair -> 0-FAIL convergence loop."""
    async def run():
        async with _browser() as browser:
            return await _run_repair_convergence_async(pagecheck.limits(profile["targets"]), adopted_ids, browser=browser)

    with chrome.wait_for_turn():
        return asyncio.run(run())


def _check_formal_ontology(root: Path) -> tuple[dict[str, Any], dict]:
    ont = ontology.load_ontology()
    rule_errors = ontology.validate_ontology(ont)
    ui_ont = ui_model.load_ui_ontology()
    ui_errors = ui_model.validate_ui_ontology(ui_ont)
    intents_path = root / "graph" / "self_intents.yaml"
    intents_doc = ui_model.load_json_or_yaml(intents_path)
    intent_errors = ui_model.validate_intents(intents_doc)
    passed = not rule_errors and not ui_errors and not intent_errors
    out: dict[str, Any] = {
        "passed": passed,
        "rulebook_errors": list(rule_errors),
        "ui_ontology_errors": list(ui_errors),
        "self_intents_errors": list(intent_errors),
        "intents_count": len(intents_doc.get("intentions") or ()),
        "journeys_count": len(intents_doc.get("journeys") or ()),
    }
    return out, intents_doc


def _surface_report(checks, ui_findings, pixels, home_samples=None):
    """One UI audit covers both state-scoped page findings and declared journeys."""
    by_page = defaultdict(list)
    journeys, unresolved, slop = [], [], []
    for f in ui_findings:
        # Snapshot entities are state::node or state itself. A journey can
        # name a page as its entry state without being a fault on that page.
        owner = f["entity_id"].partition("::")[0]
        if f["audit"] == "cross-view-nav-drift" and _is_ai_slop_finding(f):
            slop.append({"page": "cross-page", **_compact_finding(f)})
        elif owner in checks:
            by_page[owner].append(f)
        else:
            detail = _compact_finding(f)
            if f["status"] == "FAIL":
                journeys.append(detail)
            if f["audit"] == "unresolved-touchpoint":
                unresolved.append(detail)

    pages = []
    for state_id, rel in SELF_PAGES:
        page = checks.get(state_id, ())
        ui = by_page.get(state_id, ())
        unwaived, waived = partition_waived_fails(rel, chain(page, ui), home_samples)
        start = len(slop)
        slop.extend({"page": rel, **_compact_finding(f)} for f in chain(page, ui) if _is_ai_slop_finding(f))
        row = {
            "state_id": state_id,
            "page": rel,
            "passed": not unwaived and len(slop) == start,
            "unwaived_fails": len(unwaived),
            "waived_specimens": len(waived),
            "ai_slop_findings": len(slop) - start,
            "pagecheck_reviews": sum(f["status"] == "REVIEW" for f in page),
            "ui_reviews": sum(f["status"] == "REVIEW" for f in ui),
            "waived": waived,
            "details": [_compact_finding(f) for f in unwaived],
        }
        if state_id not in checks:
            row.update(passed=False, error=f"Missing file: {rel}", unwaived_fails=1)
        pages.append(row)

    failures = len(journeys) + sum(p["unwaived_fails"] for p in pages)
    return {
        "passed": not (failures or slop or unresolved),
        "pixels_enabled": pixels,
        "pages_checked": len(checks),
        "unwaived_fails": failures,
        "waived_specimens": sum(p["waived_specimens"] for p in pages),
        "ai_slop_findings": len(slop),
        "ai_slop_details": slop,
        "unresolved_touchpoints": len(unresolved),
        "unresolved_details": unresolved,
        "journey_details": journeys,
        "pages": pages,
    }


async def _audit_surfaces(browser, root, bounds, adopted_ids, intents_doc, pixels):
    checks, snapshots = {}, []
    home_samples = None
    for state_id, rel in SELF_PAGES:
        target = root / rel
        if not target.is_file():
            continue
        report = await _inspect_page_shared(
            browser, str(target), str(root), bounds, pixels=pixels,
            timeout_s=360.0 if rel == "views/examples.html" else 240.0,
        )
        checks[state_id] = report["findings"]
        if rel == "index.html":
            home_samples = report.get("samples")
        del report
        snaps, _ = await ui_extract._extract_async(
            str(target), root=str(root), browser=browser, initial_state_id=state_id,
        )
        snapshots.append(snaps[0])

    ui = ui_model.audit_ui_model(snapshots, intents=intents_doc, adopted_rules=adopted_ids)
    ui_model.require_valid_audit(ui)
    return _surface_report(checks, ui["findings"], pixels, home_samples)


async def _audit_live(browser, root, bounds, adopted_ids, enabled, max_states):
    pages = []
    for rel in LIVE_EXPLORE_PAGES if enabled else ():
        page, ui = await _measure_target_async(
            browser, str(root / rel), str(root), bounds, adopted_ids, live=True, explore=True, max_states=max_states,
        )
        unwaived, waived = partition_waived_fails(rel, _findings(page, ui), page.get("samples"))
        slop = sum(_is_ai_slop_finding(f) for f in _findings(page, ui))
        pages.append({
            "page": rel,
            "passed": not unwaived and not slop,
            "states_explored": ui["stats"]["snapshots"],
            "transitions_explored": ui["stats"]["transitions"],
            "unwaived_fails": len(unwaived),
            "waived_specimens": len(waived),
            "waived": waived,
            "ai_slop_findings": slop,
            "details": [_compact_finding(f) for f in unwaived],
        })
    totals = ("states_explored", "transitions_explored", "unwaived_fails", "waived_specimens", "ai_slop_findings")
    return {
        "enabled": enabled, "passed": all(p["passed"] for p in pages), "max_states": max_states, "pages": pages,
        **{k: sum(p[k] for p in pages) for k in totals},
    }


async def _run_self_verification_async(
    repo_root: Path,
    bounds: dict,
    adopted_ids: frozenset[str],
    *,
    pixels: bool = True,
    live_explore: bool = True,
    max_states: int = 6,
    with_benchmark: bool = False,
) -> dict[str, Any]:
    formal, intents_doc = _check_formal_ontology(repo_root)
    async with _browser() as browser:
        loops = {
            "formal_ontology": formal,
            "surface_audit": await _audit_surfaces(browser, repo_root, bounds, adopted_ids, intents_doc, pixels),
            "live_explore": await _audit_live(browser, repo_root, bounds, adopted_ids, live_explore, max_states),
            "repair_convergence": await _run_repair_convergence_async(bounds, adopted_ids, browser=browser),
        }
        if with_benchmark:
            bench = await benchmark._run_benchmark_async(include_ui=True, browser=browser)
            keys = ("passed", "corpus_size", "aggregate", "gate4", "regressions")
            loops["gate4_benchmark"] = {"enabled": True, **{key: bench[key] for key in keys}}
        else:
            loops["gate4_benchmark"] = {"enabled": False, "passed": True}
    return {
        "schema_version": "self-verify/1",
        "passed": all(loop["passed"] for loop in loops.values()),
        "loops": loops,
        "epistemic_boundary": EPISTEMIC_BOUNDARY,
    }


def run_self_verification(
    *,
    root: Path | None = None,
    pixels: bool = True,
    live_explore: bool = True,
    max_states: int = 6,
    with_benchmark: bool = False,
) -> dict[str, Any]:
    """Run DesignVerify's closed-loop self-verification across formal, surface, live/explore, and repair loops."""
    if not isinstance(max_states, int) or isinstance(max_states, bool) or not (1 <= max_states <= 25):
        raise ValueError("max_states must be an integer between 1 and 25")
    repo_root = (root or ROOT).resolve()
    bundle = catalog.load_bundle("default")
    profile = bundle["catalog"][0]
    bounds = pagecheck.limits(profile["targets"])
    adopted_ids = frozenset(bundle["by_rule"])
    with chrome.wait_for_turn():
        return asyncio.run(_run_self_verification_async(
            repo_root,
            bounds,
            adopted_ids,
            pixels=pixels,
            live_explore=live_explore,
            max_states=max_states,
            with_benchmark=with_benchmark,
        ))


# ---------------------------------------------------------------------------
# Regression-guarded fix verification (`designverify verify-fix` / `verify_fix`)
# ---------------------------------------------------------------------------

def _is_placeholder_finding(finding: dict) -> bool:
    return finding.get("status") == "REVIEW" and (
        finding.get("rule") == "state-focus-visible" and finding.get("observed") == "keyboard interaction not exercised"
        or finding.get("rule") == "color-contrast" and finding.get("reason") == "skipped"
    )


def _before_evidence(report):
    """Return observations and the page/UI scopes to replay, without counting merged rows twice."""
    if not isinstance(report, dict):
        raise ValueError("before_report must be a JSON object")
    diagnosis = report.get("diagnosis", report)
    if not isinstance(diagnosis, dict):
        raise ValueError("before_report diagnosis must be a JSON object")
    deduction = diagnosis.get("deduction")
    merged = isinstance(deduction, dict) and isinstance(deduction.get("findings"), list)
    rows = deduction["findings"] if merged else report.get("findings")
    if rows is None and isinstance(report.get("rules"), list):
        rows = []
        for rule in chain(report["rules"], report.get("outside_failures", ())):
            if not isinstance(rule, dict) or not isinstance(rule.get("findings"), list):
                raise ValueError("before_report audit rows must contain measured findings")
            rows.extend(rule["findings"])
    ui = diagnosis.get("ui_audit", report.get("ui_audit", report.get("ui")))
    if ui is not None and not isinstance(ui, dict):
        raise ValueError("before_report UI audit must be a JSON object")
    if rows is None and isinstance(deduction, dict):
        raise ValueError("The diagnosis omits measured findings. Use full diagnosis JSON or --before-page ORIGINAL.html.")
    if rows is None and ui is not None and isinstance(ui.get("findings"), list):
        return ui["findings"], None, ui
    if not isinstance(rows, list):
        raise ValueError("before_report must contain measured findings or audit rules")
    if report.get("schema_version") == "ui-audit/1":
        return rows, None, report
    if ui is None:
        # Bare findings may be the only record of the UI detector.
        entities = sum(1 for f in rows if isinstance(f, dict) and f.get("entity_id")
                       and (not report.get("scope") or "::" in str(f["entity_id"])))
        if entities:
            sample = diagnosis.get("measurement") or report.get("measurement") or {}
            page = report if entities != len(rows) or sample.get("page") else None
            return rows, page, {"findings": rows}
    if ui is not None and isinstance(deduction, dict) and "findings" not in ui:
        ui = ui | {"findings": rows}
    elif ui is not None and not merged:
        if not isinstance(ui.get("findings"), list):
            raise ValueError("before_report UI audit must contain measured findings")
        rows = [*rows, *ui["findings"]]
    return rows, report, ui


def _validated_findings(rows):
    for row in rows:
        if (not isinstance(row, dict) or not isinstance(row.get("rule"), str) or not row["rule"]
                or row.get("status") not in ("FAIL", "REVIEW", "UNKNOWN")):
            raise ValueError("before_report must contain measured findings with a rule ID and status")
        yield row


def _omitted_failures(report, rows, page, ui):
    """Detector totals count rows; a compact row can represent several places."""
    page_count = ui_count = 0
    for row in _validated_findings(rows):
        if row["status"] != "FAIL":
            continue
        occurrences = len(row.get("places") or (None,))
        if page is None or ui is not None and row.get("entity_id"):
            ui_count += occurrences
        else:
            page_count += occurrences

    def exceeds(source, available):
        return (source.get("counts") or {}).get("FAIL", 0) > available

    if ui and (exceeds(ui, ui_count) or exceeds(ui.get("measurement") or {}, ui_count)):
        return True
    for source in (report, report.get("diagnosis") or {}):
        sample = source.get("measurement") or {}
        # Diagnosis counts cover the merged rows; a check wrapping that
        # diagnosis and a page report with a separate UI audit count only page rows.
        page_only = (page is not None and "deduction" not in source and not sample.get("ui")
                     and (sample.get("page") or "diagnosis" in source or "ui_audit" in source or "ui" in source))
        available = page_count if page_only else page_count + ui_count
        if (exceeds(source, available) or exceeds(sample, available)
                or (source.get("page_counts") or {}).get("FAIL", 0) > page_count):
            return True
    return False


def _occurrence_keys(row):
    for where in row.get("places") or (None,):
        yield intent.finding_key(row, where=where)


def _site(key):
    # A gap can have a different audit/reason from the measurement it replaced.
    return (key[0], *key[2:6])


def _valid_anchor(value):
    return isinstance(value, str) and re.fullmatch("[0-9a-f]{64}", value) is not None


def _saved_samples(report, previous):
    return previous.get("samples") or (report.get("measurement") or {}).get("samples") or report.get("samples", {})


def _saved_sites(report, previous):
    """Combine state-specific failure anchors with the full report's initial observations."""
    sites = {}
    samples = _saved_samples(report, previous)
    if not isinstance(samples, dict):
        raise ValueError("before_report samples must be grouped by state")
    for state, sample in samples.items():
        if not isinstance(sample, dict) or not isinstance(sample.get("text"), dict):
            raise ValueError("before_report must contain per-state measurement counts")
        anchors = sample.get("anchors", {})
        targets = sample.get("target_sites", [])
        if (not isinstance(anchors, dict) or not isinstance(targets, list)
                or any(not isinstance(path, str) for path in targets)):
            raise ValueError("before_report contains invalid measurement anchors")
        if anchors:
            sites[state] = {"anchors": anchors, "targets": set(targets), "sampled_text": set()}

    obs = report.get("observations") or {}
    if obs:
        initial = sites.setdefault("initial", {"targets": set(), "sampled_text": set()})
        text = initial["sampled_text"]
        text.update((r.get("scheme", "light"), r["where"]) for r in obs.get("text_runs", ()))
        text.update((r.get("scheme", "light"), r["id"]) for r in obs.get("pixel_runs", ()))
        initial["targets"].update(r["where"] for r in obs.get("targets", ()))
    return sites


def _correspondence(previous, current, *, nodes=False, unnamed=None):
    """A unique anchor can move. A known different occupant cannot inherit a failure."""
    def index(anchors):
        sites = {}
        for path, anchor in anchors.items():
            if isinstance(path, str) and path and _valid_anchor(anchor):
                key = (path.rpartition("::")[0], anchor) if nodes else anchor
                sites[key] = None if key in sites else path
        return sites

    matches = {}
    if not previous:
        return matches
    now = index(current)
    if unnamed:
        for key, path in index(unnamed).items():
            if path in current and _valid_anchor(current[path]):
                now[key] = None if key in now else path
    for key, path in index(previous).items():
        if path is None:
            continue
        if moved := now.get(key):
            matches[path] = moved
        elif _valid_anchor(current.get(path)) and current[path] != previous[path]:
            matches[path] = None
    return matches


def _site_replay(previous, current, before_ui, ui):
    """Return a key for detecting persistence and whether it can also establish a repair."""
    paths = {
        state: _correspondence(sample["anchors"], current[state]["anchors"], unnamed=current[state].get("unnamed"))
        for state, sample in previous.items() if sample.get("anchors") and current.get(state, {}).get("anchors")
    }
    old_nodes = {}
    for row in _validated_findings((before_ui or {}).get("findings", ())):
        entity, anchor = row.get("entity_id"), row.get("anchor")
        if row["status"] == "FAIL" and isinstance(entity, str) and _valid_anchor(anchor):
            if old_nodes.setdefault(entity, anchor) != anchor:
                old_nodes[entity] = None
    nodes = _correspondence(old_nodes, ui.get("_anchors", {}), nodes=True, unnamed=ui.get("_unnamed"))

    def replay(key, row):
        rule, audit, where, scheme, state, entity, status, disposition = key
        naming = rule in ("state-accessible-names", "state-forms") and (
            audit.endswith("-name") or audit in ("label", "placeholder-only", "unlabelled-input")
        )
        if entity:
            scope = entity.rpartition("::")[0]
            # Journeys also qualify step IDs with "::", but these aren't snapshot nodes.
            if (scope.startswith(("journey:", "transition:", "intent:"))
                    or audit in ("error-step-no-recovery", "unresolved-touchpoint")):
                return key, True
            if scope:
                state = state or scope
                known = state == scope and entity in nodes and row.get("anchor") == old_nodes[entity]
                moved = nodes[entity] if known else entity
                if moved is None:
                    return None, False
                if not where or where == entity:
                    where = moved
                if naming and known:
                    known = ui.get("_unnamed", {}).get(moved) == old_nodes[entity]
                return (rule, audit, where, scheme, state, moved, status, disposition), known

        name = state or "initial"
        old, new = previous.get(name, {}), current.get(name, {})
        base, sep, child = where.partition(" [childNodes[")
        text = bool(sep) or (scheme or "light", where) in old.get("sampled_text", ()) or (
            rule == "color-contrast" and audit in ("", "contrast", "pixel-contrast")
        )
        target = rule == "state-target-size" or where in old.get("targets", ())
        if not text and not target and (
            where in ("document", "html") or where.endswith(" viewport")
            or (not where or where == entity) and entity.startswith(("state:", "transition:", "intent:", "journey:"))
        ):
            return key, True
        matches = paths.get(name, {})
        if base not in matches:
            return key, False
        if matches[base] is None:
            return None, False
        where = matches[base] + sep + child
        run = scheme or "light", where
        measured = not target or where in new.get("targets", ())
        if naming:
            # A reference to an empty label can silence a markup probe
            # without adding any name to the observed control.
            measured = measured and new.get("unnamed", {}).get(matches[base]) == old["anchors"][base]
        if text:
            measured = measured and run in new.get("sampled_text", ()) and matches[base] not in new.get("mutable", ())
            if rule == "color-contrast" and run in new.get("indirect", ()):
                measured = False
        return (rule, audit, where, scheme, state, entity, status, disposition), measured

    return replay


def compare_fix_findings(
    before_findings, after_findings, *, attempt: int = 1, incomplete_reasons=(), replay=None, visuals=None,
) -> dict[str, Any]:
    """Compare individual occurrences; missing observations are not evidence of a repair."""
    if not isinstance(attempt, int) or isinstance(attempt, bool) or attempt < 1:
        raise ValueError("attempt must be an integer >= 1")
    reasons = set(incomplete_reasons)
    if visuals is None:
        visuals = {}
    visuals_complete = repair_visual.complete(visuals)
    if not visuals_complete:
        reasons.add("Visual comparison is incomplete: every measured state and colour scheme needs two readable screenshots. "
                    "Saved reports cannot supply them. Use --before-page ORIGINAL.html (MCP: before_target).")
    before, uncertain = defaultdict(list), defaultdict(list)
    before_rules, after_rules = set(), set()
    for f in _validated_findings(before_findings):
        if f["status"] == "FAIL":
            before_rules.add(f["rule"])
        elif f["status"] == "UNKNOWN":
            reasons.add("Some observations on the original page are unknown.")
            continue
        elif _is_placeholder_finding(f) or intent.disposition(f) != "unresolved":
            # Removing an exempt or intentional observation is not a repair.
            continue
        for key in _occurrence_keys(f):
            where = key[2]
            measured = True
            if replay is not None:
                key, measured = replay(key, f)
            (before if measured else uncertain)[key].append((f, where))
    if after_findings is None:
        reasons.add("No findings were supplied for the repaired page.")
    remaining, regressions, new_reviews = [], [], []
    reviewed, failed = set(), set()
    for f in after_findings or ():
        if not isinstance(f, dict) or f.get("status") not in ("FAIL", "REVIEW"):
            reasons.add("Some observations on the repaired page are unknown.")
            continue
        failure = f["status"] == "FAIL"
        advisory = not failure and (_is_placeholder_finding(f) or intent.disposition(f) != "unresolved")
        if failure:
            after_rules.add(f["rule"])
        elif advisory and f["rule"] not in before_rules:
            continue
        for key in _occurrence_keys(f):
            (failed if failure else reviewed).add(_site(key))
            # A failure can still be present at a legacy location. Its absence
            # there, unlike a replay with matching evidence, proves no repair.
            if previous := before.get(key) or uncertain.get(key):
                previous.pop()
                if failure:
                    remaining.append(_compact_finding(f, key[2]))
            elif failure:
                regressions.append(_compact_finding(f, key[2]))
            elif not advisory:
                new_reviews.append(_compact_finding(f, key[2]))

    unverified = [_compact_finding(f, where) for group in uncertain.values() for f, where in group if f["status"] == "FAIL"]
    missing_sites = bool(unverified)
    fixed, fixed_reviews = [], []
    for key, unmatched in before.items():
        if not unmatched:
            continue
        if key[-2] == "FAIL":
            bucket = unverified if reasons or _site(key) in reviewed else fixed
        elif not reasons and _site(key) not in failed:
            bucket = fixed_reviews
        else:
            continue
        bucket.extend(_compact_finding(f, where) for f, where in unmatched)
    if missing_sites:
        reasons.add("A previously failing site lacks a unique match or comparable measurement in the same state "
                    "and colour scheme. For older reports, remeasure the original with --before-page ORIGINAL.html.")
    elif unverified and not reasons:
        reasons.add("A previous failure now needs review instead of a conclusive measurement.")

    before_cnt = len(fixed) + len(unverified) + len(remaining)
    after_cnt = len(remaining) + len(regressions)
    regressed_rules = {f["rule"] for f in chain(regressions, new_reviews)}
    if regressions:
        verdict = "regressed"
    elif reasons and (not after_cnt or unverified):
        verdict = "incomplete"
    elif new_reviews:
        verdict = "regressed"
    elif not after_cnt:
        verdict = "converged" if before_cnt else "clean"
    else:
        verdict = "progressed" if fixed else "unchanged"

    if attempt >= 2 and verdict in ("unchanged", "regressed"):
        premise_check: dict[str, Any] = {
            "triggered": True,
            "attempt": attempt,
            "stuck_rules": sorted(after_rules | regressed_rules),
            "reason": (
                "Repeated fix attempt introduced regressions."
                if verdict == "regressed"
                else "Repeated fix attempt left automated FAILs unresolved."
            ),
            "action": (
                "Stop retrying tactical edits. Write down the shared assumption behind attempts "
                "1..N, run `designverify diagnose PAGE.html --json --summary` to inspect abductive "
                "mechanisms and discriminating tests, and test the premise directly before editing again."
            ),
        }
    else:
        premise_check = {"triggered": False, "attempt": attempt}

    return {
        "verdict": verdict,
        "converged": verdict in ("clean", "converged"),
        "no_regressions": not (regressed_rules or reasons),
        "incomplete_reasons": sorted(reasons),
        "visuals": visuals,
        "visuals_complete": visuals_complete,
        "visual_scope": (
            "Overlapping viewport pixels per colour scheme, initially and after named steps, not UI exploration. "
            "Pixel changes do not establish improvement."
        ),
        "attempt": attempt,
        "premise_check": premise_check,
        "before_fail_count": before_cnt,
        "after_fail_count": after_cnt,
        "before_rules": sorted(before_rules),
        "after_rules": sorted(after_rules),
        "fixed_rules": sorted(before_rules - after_rules - regressed_rules - {f["rule"] for f in unverified}),
        "regressed_rules": sorted(regressed_rules),
        "fixed_fails": fixed,
        "unverified_fails": unverified,
        "remaining_fails": remaining,
        "regressions": regressions,
        "fixed_reviews": fixed_reviews,
        "review_regressions": new_reviews,
    }


def _saved_settings(report, summary):
    """Older reports only recorded some modes, in the audit version, scope or raw observations."""
    if settings := summary.get("settings") or report.get("settings"):
        return settings
    mode = (report.get("version") or {}).get("mode")
    scope = report.get("scope") or ""
    obs = report.get("observations") or {}
    settings = {}
    if "live" in report or mode or "without its scripts" in scope:
        settings["live"] = bool(report.get("live") or mode == "live")
    if "control boxes (touch," in scope:
        settings["touch"] = True
    if "ax_tree" in obs or "CDP accessibility tree" in scope:
        settings["ax"] = True
    if mode == "pixels" or obs.get("pixel_runs") or "Composited pixel contrast" in scope:
        settings["pixels"] = True
    return settings


def _reduced(previous, current, keys):
    return any((previous.get(k) or 0) > (current.get(k) or 0) for k in keys)


def _lost_controls(old, new, anchors, controls):
    """The only allowed change of signature is filling a previously observed name gap."""
    if not _valid_anchor(old) or not _valid_anchor(new):
        return True
    if old == new:
        return False
    prior = {value for value in anchors if _valid_anchor(value)}
    return not prior or not controls or pagecheck._control_digest(controls, prior) != old


def _changed_outcomes(old, new):
    return (not isinstance(old, dict) or old.keys() != new.keys()
            or any(not _valid_anchor(value) or new[key] != value for key, value in old.items()))


def _coverage_gaps(before_page, before_ui, page, ui, *, previous, current, steps_hash, before_sites=None, after_sites=None):
    source = before_page if before_page is not None else before_ui
    if previous.get("complete") is not True:
        yield "The original measurements are incomplete."
    if (source.get("baseline") or {}).get("suppressed"):
        yield "The before report is a filtered baseline, not a full record of the previous findings."
    if previous.get("ui") and before_ui is None:
        yield "The before report omits the UI evidence needed to repeat its UI checks."
    old, new = previous.get("settings") or {}, current["settings"]
    if old.get("live", False) != new.get("live", False):
        yield "The before and after reports use different static/live checks."
    if "pixels" in old and old["pixels"] != new.get("pixels"):
        yield "The before and after reports use different pixel checks."
    if old.get("assets") != new.get("assets"):
        yield "The before and after reports use different --asset inputs."
    raw_digest = (source.get("version") or {}).get("steps")
    if raw_digest and not old.get("steps"):
        if raw_digest != steps_hash:
            yield "The previous audit's interaction steps were not repeated."
    elif old and old.get("steps") != new.get("steps"):
        yield "The before and after reports use different interaction steps."
    if before_page is not None:
        if not _complete(page):
            yield "Page measurements are incomplete."
        states = previous.get("states") or before_page.get("states")
        if states and states != (current.get("states") or page.get("states")):
            yield "The same live states were not exercised."
        rules = previous.get("live_rules") or before_page.get("live_rules") or ()
        if not set(rules).issubset(page.get("live_rules", ())):
            yield "Some previous live checks were not exercised."
        counts = before_page.get("counts") or {}
        for measured, missing in (("text_runs", "text_unmeasured"), ("targets", "targets_unmeasured")):
            old_count = previous.get(measured, counts.get(measured)) or 0
            old_gaps = previous.get(missing, counts.get(missing)) or 0
            if (current.get(measured) or 0) < old_count + old_gaps:
                yield "Fewer text runs or controls were measured than were in scope before."
                break
        # The public text total is a union across schemes, and live totals
        # sum states. Neither can detect a loss in just one of them.
        samples = current.get("samples") or {}
        prior_samples = _saved_samples(before_page, previous)
        if not prior_samples and (previous.get("targets") or counts.get("targets")):
            yield "The before report lacks enabled control evidence. Remeasure the original with --before-page."
        if not prior_samples and before_sites:
            # A legacy report's unfolded rows give lower bounds, not totals
            # that we could publish for unreported states or identical themes.
            prior_samples = {
                name: {"text": Counter(scheme for scheme, _ in sites["sampled_text"]), "targets": len(sites["targets"])}
                for name, sites in before_sites.items()
            }
        if _changed_outcomes(
            {state: sample["outcome"] for state, sample in prior_samples.items() if "outcome" in sample},
            {state: sample["outcome"] for state, sample in samples.items() if "outcome" in sample},
        ):
            yield "The measured outcome of an interaction step changed or is missing."
        for state, prior in prior_samples.items():
            now = samples.get(state, {})
            if (not now or _reduced(prior, now, ("targets", "images", "dark_images"))
                    or _reduced(prior["text"], now["text"], prior["text"])):
                yield "Text, control or image measurements were lost in a previously sampled state or colour scheme."
            if (prior.get("targets") or "controls" in prior) and _lost_controls(
                prior.get("controls"), now.get("controls"), prior.get("anchors", {}).values(),
                (after_sites or {}).get(state, {}).get("controls"),
            ):
                yield "An enabled control, its name, context or action changed or lacks comparable evidence."
            old_ax, new_ax = prior.get("ax_tree") or {}, now.get("ax_tree") or {}
            if old_ax.get("available") and (not new_ax.get("available") or _reduced(old_ax, new_ax, ("interactive",))):
                yield "Previously observed interactive accessibility-tree coverage was lost."
        looks = counts.get("looks") or {}
        if _reduced(looks, page.get("counts", {}).get("looks", {}), looks):
            yield "Some previously measured look checks were not repeated."
    if before_ui is not None:
        if not ui or not _complete(ui):
            yield "The previous UI checks are missing or incomplete."
            return
        prior = before_ui.get("stats") or {}
        controls = prior.get("controls") or {}
        new_controls = ui["stats"].get("controls") or {}
        if not isinstance(controls, dict) or not controls and (before_ui.get("counts") or {}).get("targets"):
            yield "The before report lacks enabled UI control evidence. Remeasure the original with --before-page."
        elif controls != new_controls:
            for state, old in controls.items():
                anchors = (f.get("anchor") for f in before_ui.get("findings", ()) if f.get("state") == state)
                if _lost_controls(old, new_controls.get(state), anchors, ui.get("_controls", {}).get(state)):
                    yield "An enabled UI control, its name, context or action changed or lacks comparable evidence."
                    break
        if _changed_outcomes(prior.get("step_outcomes") or {}, ui["stats"].get("step_outcomes") or {}):
            yield "The measured outcome of a UI interaction step changed or is missing."
        reach = before_ui.get("reachability") or {}
        if any(not set(reach.get(key, ())).issubset(ui["reachability"].get(key, ()))
               for key in ("reachable_states", "reachable_outcomes")):
            yield "A previously reachable UI state or task outcome is no longer reachable."
        states = previous.get("ui_states") or ()
        if not set(states).issubset(current.get("ui_states") or ui["reachability"]["reachable_states"]) or _reduced(
            prior, ui["stats"], ("snapshots", "transitions", "intents", "journeys")
        ):
            yield "The UI audit did not cover the previous states, transitions, intents or journeys."
        if (_reduced(prior, ui["stats"], ("nodes",))
                or _reduced(before_ui.get("counts") or {}, ui["counts"], ("text_runs", "targets"))):
            yield "Fewer UI nodes, text items or controls were measured than before."
        elif len(before_ui.get("_nodes", {})) > 1:
            for state, nodes in before_ui["_nodes"].items():
                now = ui["_nodes"].get(state, {})
                if sum(now.values()) < sum(nodes.values()) or _reduced(nodes, now, ("UIContent", "UIControl")):
                    yield "Fewer UI nodes, text items or controls were measured in a previous state."
                    break


async def _compare_measurements(browser, before, after, *, rows=None, previous=None, attempt=1, steps_hash=None, report_gaps=()):
    """Use the same guarded replay in self-verification and verify-fix."""
    old_page, old_ui, before_sites, before_visuals = before
    page, ui, after_sites, after_visuals = after
    if rows is None:
        rows = _findings(old_page, old_ui)
    if previous is None:
        previous = measurement.summarize(old_page, old_ui)
    current = measurement.summarize(page, ui)
    diff = compare_fix_findings(
        rows, _findings(page or {}, ui), attempt=attempt,
        visuals=await repair_visual.compare(browser, before_visuals, after_visuals),
        incomplete_reasons=chain(report_gaps, _coverage_gaps(
            old_page, old_ui, page, ui, previous=previous, current=current, steps_hash=steps_hash,
            before_sites=before_sites, after_sites=after_sites,
        )),
        replay=_site_replay(before_sites, after_sites, old_ui, ui or {}),
    )
    return diff, previous, current


def run_verify_fix(
    target: str,
    *,
    before_report: dict | None = None,
    before_target: str | None = None,
    root: str | None = None,
    pixels: bool = False,
    live: bool = False,
    steps_path: str | None = None,
    explore: bool = False,
    max_states: int = 8,
    include_ui: bool = True,
    intents_path: str | None = None,
    attempt: int = 1,
) -> dict[str, Any]:
    """Verify that fixing a page resolved automated FAILs without introducing new regressions."""
    if not isinstance(attempt, int) or isinstance(attempt, bool) or attempt < 1:
        raise ValueError("attempt must be an integer >= 1")
    if (before_report is None) == (before_target is None):
        raise ValueError("Provide exactly one of before_report or before_target.")
    if steps_path and not live:
        raise ValueError("steps_path requires live=True")
    if explore and not live:
        raise ValueError("explore requires live=True")
    if not isinstance(max_states, int) or isinstance(max_states, bool) or not (1 <= max_states <= 25):
        raise ValueError("max_states must be an integer between 1 and 25")

    target = str(target)
    settings = {}
    report_gaps = []
    if before_target is not None:
        before_target = str(before_target)
        include_page, looks = True, ()
    else:
        prior, prior_page, prior_ui = _before_evidence(before_report)
        if measurement.asset_digest(before_report) is not None:
            raise ValueError("verify-fix cannot replay --asset inputs from a saved report. "
                             "Use check --pixels with the same explicit --asset URLs on both pages.")
        if _omitted_failures(before_report, prior, prior_page, prior_ui):
            report_gaps.append("The before report omits some recorded FAILs. Supply unfiltered JSON or --before-page ORIGINAL.html.")
        include_page = prior_page is not None
        include_ui = include_ui and prior_ui is not None
        diagnosis = before_report.get("diagnosis") or before_report
        saved = (diagnosis.get("measurement") or before_report.get("measurement")
                 or measurement.summarize(prior_page, prior_ui, findings=_validated_findings(prior)))
        settings = _saved_settings(before_report, saved)
        if settings and not saved.get("settings"):
            saved = saved | {"settings": settings}
        scope = (diagnosis.get("deduction") or {}).get("scope_closure") or {}
        looks = scope.get("active_looks") or tuple(row["id"] for row in before_report.get("looks", ()) if row.get("claim"))
    if not include_ui and (intents_path or explore):
        raise ValueError("intents_path and exploration require UI checks in both reports")

    async def run():
        bundle = catalog.load_bundle("default")
        touch = settings.get("touch") is True
        bounds = pagecheck.limits(bundle["catalog"][0]["targets"], touch=touch)
        adopted_ids = frozenset(bundle["by_rule"]) if include_ui else None
        steps_hash = None
        if steps_path and not settings.get("steps") and before_report and (before_report.get("version") or {}).get("steps"):
            data = pagecheck.local_path(Path(steps_path), (".yaml", ".yml")).read_bytes()
            steps = livecheck.parse_steps(data)
            steps_hash = sha256(data).hexdigest()
        else:
            steps = livecheck.load_steps(steps_path) if steps_path else ()
        intents_doc = ui_model.load_json_or_yaml(Path(intents_path)) if intents_path else None
        async with _browser(live=live, targets=(target, before_target)) as browser:
            async def measure(path):
                sites, visuals = {}, {}
                page, ui = await _measure_target_async(
                    browser, path, root, bounds, adopted_ids, include_page=include_page, include_ui=include_ui,
                    live=live, steps=steps, explore=explore, max_states=max_states, intents_doc=intents_doc,
                    pixels=pixels, looks=looks, ax=settings.get("ax") is True, touch=touch, evidence=sites, visuals=visuals,
                )
                return page if include_page else None, ui if include_ui else None, sites, visuals

            if before_target is not None:
                before = await measure(before_target)
                rows = previous = None
            else:
                rows, previous = prior, saved
                # A report supplies observations, never pixels or authority to reopen its source.
                before = prior_page, prior_ui, _saved_sites(prior_page, saved) if prior_page else {}, {}
            return await _compare_measurements(
                browser, before, await measure(target), rows=rows, previous=previous, attempt=attempt,
                steps_hash=steps_hash, report_gaps=report_gaps,
            )

    if include_page or include_ui:
        with chrome.wait_for_turn():
            diff, previous, current = asyncio.run(run())
    else:
        report_gaps.append("UI checks were excluded.")
        diff = compare_fix_findings(prior, None, attempt=attempt, incomplete_reasons=report_gaps)
        previous, current = saved, measurement.summarize(None, None)
    return {
        "schema_version": "verify-fix/1",
        "target": target,
        "before_source": before_target if before_target is not None else "report",
        "before_measurement": previous,
        "after_measurement": current,
        **diff,
        "epistemic_boundary": (
            "Per Constitution A1.1/A7.3, verify-fix compares sampled automated findings and coverage only. "
            "It does not substitute for independent blind verification or human comprehension testing."
        ),
    }
