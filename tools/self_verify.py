"""Closed-loop self-verification gate across formal ontology, public surfaces, live exploration, and repair convergence."""
from __future__ import annotations

import asyncio
from collections import defaultdict
from collections.abc import Iterable
from contextlib import asynccontextmanager
from hashlib import sha256
from itertools import chain
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

import benchmark
import catalog
import chrome
import intent
import livecheck
import ontology
import pagecheck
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

KNOWN_SPECIMENS: tuple[dict[str, Any], ...] = (
    {
        "page": "index.html",
        "rule": "color-contrast",
        "observed": "2.85:1",
        "foreground": "#999999",
        "max_count": 1,
        "reason": "Intentional 2.85:1 contrast counterexample specimen (#sample D-1042) for the interactive landing slider.",
    },
)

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
    <div class="big">Account Settings</div>
    <p class="muted">Important security notice rendered too faintly.</p>
    <p>Ordinary paragraph copy for median typography measurement.</p>
    <p>Second paragraph copy for median typography measurement.</p>
    <p>Lorem ipsum dolor sit amet for {{account.tier}} preview.</p>
    <p><a href="javascript:void(0)">Reset preferences</a></p>
    <form>
      <span>Display name</span>
      <div role="textbox" aria-readonly="true" tabindex="0" aria-describedby="missing-account-hint">Alex Chen</div>
      <div class="fake" onclick="void 0">Save changes</div>
      <div role="button">Manage tokens</div>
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
    <h1>Account Settings</h1>
    <p>Important security notice rendered at readable contrast.</p>
    <p>Ordinary paragraph copy for median typography measurement.</p>
    <p>Second paragraph copy for median typography measurement.</p>
    <p>Account tier details load from the active workspace settings.</p>
    <form>
      <span id="display-label">Display name</span>
      <div role="textbox" aria-readonly="true" tabindex="0" aria-labelledby="display-label display-value"
           aria-describedby="display-name-hint"><span id="display-value">Alex Chen</span></div>
      <span id="display-name-hint">Shown on team activity logs.</span>
      <button type="submit">Save changes</button>
      <button type="button">Reset preferences</button>
      <button type="button">Manage tokens</button>
    </form>
    <p>Important diagnostic identifier shown completely without truncation.</p>
  </main>
</body></html>"""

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
    for key in ("reason", "scheme", "state", "entity_id", "disposition", "disposition_reason"):
        if key in finding:
            out[key] = finding[key]
    return out


def partition_waived_fails(
    page_rel: str,
    findings: Iterable[dict],
    names: dict[str, str] | None = None,
) -> tuple[list[dict], list[dict]]:
    """Split FAIL findings into (unwaived, waived) using strictly bounded KNOWN_SPECIMENS."""
    norm_page = page_rel.replace("\\", "/")
    used = [0] * len(KNOWN_SPECIMENS)
    unwaived: list[dict] = []
    waived: list[dict] = []
    for f in findings:
        if f.get("status") != "FAIL":
            continue
        for idx, spec in enumerate(KNOWN_SPECIMENS):
            if used[idx] >= spec["max_count"] or spec["page"] != norm_page or spec["rule"] != f.get("rule"):
                continue
            if any(k in spec and spec[k] != f.get(k) for k in ("observed", "foreground")):
                continue
            used[idx] += 1
            entry = f | {"waiver_reason": spec["reason"]}
            if names and f.get("where") in names:
                entry["where_label"] = names[f["where"]]
            waived.append(entry)
            break
        else:
            unwaived.append(f)
    return unwaived, waived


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
    touch=False, pixels=False, screenshot=False, looks=(), ax=False,
):
    """Keep the two detectors separate: a saved report may cover just one of them."""
    page, ui = {}, {}
    if include_page:
        if live:
            page = await livecheck._inspect_live_async(
                target, bounds, root=root, touch=touch, steps=steps, browser=browser, looks=looks,
            )
        else:
            page = await _inspect_page_shared(
                browser, target, root, bounds, touch=touch, pixels=pixels, screenshot=screenshot, looks=looks, ax=ax,
            )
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
    return page, ui


def _findings(page, ui):
    return chain(page.get("findings") or (), ui.get("findings") or ())


def _complete(report):
    counts = report.get("counts") or {}
    return (
        isinstance(report.get("findings"), list) and counts.get("complete") is True
        and not (counts.get("UNKNOWN") or counts.get("text_unmeasured") or counts.get("targets_unmeasured"))
    )


async def _run_repair_convergence_async(
    bounds: dict, adopted_ids: frozenset[str], *, browser
) -> dict[str, Any]:
    """Verify a deterministic 9-fault Flawed -> Diagnose -> Repair -> 0-FAIL convergence loop."""
    async def audit(html):
        path.write_text(html, encoding="utf-8")
        page, ui = await _measure_target_async(browser, str(path), None, bounds, adopted_ids)
        fails = [f for f in _findings(page, ui) if f["status"] == "FAIL"]
        return fails, _complete(page) and _complete(ui)

    with TemporaryDirectory(prefix="dv-converge-") as tmp:
        path = Path(tmp) / "specimen.html"
        initial_fails, initial_complete = await audit(_FLAWED_CONVERGENCE_HTML)
        repaired_fails, repaired_complete = await audit(_REPAIRED_CONVERGENCE_HTML)

    initial_rules = sorted({f["rule"] for f in initial_fails})
    missing_seeded = [r for r in _CONVERGENCE_SEEDED_RULES if r not in initial_rules]
    all_have_next = all(isinstance(f.get("next"), str) and f["next"].strip() for f in initial_fails)
    converged = initial_complete and repaired_complete and not missing_seeded and all_have_next and not repaired_fails
    return {
        "passed": converged,
        "converged": converged,
        "seeded_rules": list(_CONVERGENCE_SEEDED_RULES),
        "missing_seeded_rules": missing_seeded,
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


def _surface_report(checks, ui_findings, pixels):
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
        unwaived, waived = partition_waived_fails(rel, chain(page, ui))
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
            "waived": [_compact_finding(f) | {"waiver_reason": f["waiver_reason"]} for f in waived],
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
    for state_id, rel in SELF_PAGES:
        target = root / rel
        if not target.is_file():
            continue
        report = await _inspect_page_shared(
            browser, str(target), str(root), bounds, pixels=pixels,
            timeout_s=360.0 if rel == "views/examples.html" else 240.0,
        )
        checks[state_id] = report["findings"]
        del report
        snaps, _ = await ui_extract._extract_async(str(target), root=str(root), browser=browser)
        snap = snaps[0]
        snap["state_id"] = state_id
        snapshots.append(snap)

    ui = ui_model.audit_ui_model(snapshots, intents=intents_doc, adopted_rules=adopted_ids)
    ui_model.require_valid_audit(ui)
    return _surface_report(checks, ui["findings"], pixels)


async def _audit_live(browser, root, bounds, adopted_ids, enabled, max_states):
    pages = []
    for rel in LIVE_EXPLORE_PAGES if enabled else ():
        page, ui = await _measure_target_async(
            browser, str(root / rel), str(root), bounds, adopted_ids, live=True, explore=True, max_states=max_states,
        )
        unwaived, waived = partition_waived_fails(rel, _findings(page, ui))
        slop = sum(_is_ai_slop_finding(f) for f in _findings(page, ui))
        pages.append({
            "page": rel,
            "passed": not unwaived and not slop,
            "states_explored": ui["stats"]["snapshots"],
            "transitions_explored": ui["stats"]["transitions"],
            "unwaived_fails": len(unwaived),
            "waived_specimens": len(waived),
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
    if rows is None and ui is not None and isinstance(ui.get("findings"), list):
        return ui["findings"], None, ui
    if not isinstance(rows, list):
        raise ValueError("before_report must contain measured findings or audit rules")
    if report.get("schema_version") == "ui-audit/1":
        return rows, None, report
    if ui is None and "scope" not in report:
        # Bare findings may be the only record of the UI detector.
        entities = sum(isinstance(f, dict) and bool(f.get("entity_id")) for f in rows)
        if entities:
            return rows, report if entities != len(rows) else None, {}
    if ui is not None and not merged:
        if not isinstance(ui.get("findings"), list):
            raise ValueError("before_report UI audit must contain measured findings")
        rows = chain(rows, ui["findings"])
    return rows, report, ui


def _occurrence_keys(row):
    for where in row.get("places") or (None,):
        yield intent.finding_key(row, where=where)


def _site(key):
    # A gap can have a different audit/reason from the measurement it replaced.
    return (key[0], *key[2:6])


def compare_fix_findings(before_findings, after_findings, *, attempt: int = 1, incomplete_reasons=()) -> dict[str, Any]:
    """Compare individual occurrences; missing observations are not evidence of a repair."""
    if not isinstance(attempt, int) or isinstance(attempt, bool) or attempt < 1:
        raise ValueError("attempt must be an integer >= 1")
    before = defaultdict(list)
    before_rules, after_rules = set(), set()
    for f in before_findings:
        if (not isinstance(f, dict) or not isinstance(f.get("rule"), str) or not f["rule"]
                or f.get("status") not in ("FAIL", "REVIEW", "UNKNOWN")):
            raise ValueError("before_report must contain measured findings with a rule ID and status")
        if f.get("status") == "FAIL":
            before_rules.add(f["rule"])
        elif f.get("status") != "REVIEW" or _is_placeholder_finding(f):
            continue
        for key in _occurrence_keys(f):
            before[key].append(f)

    reasons = set(incomplete_reasons)
    if after_findings is None:
        reasons.add("No findings were supplied for the repaired page.")
    remaining, regressions, new_reviews = [], [], []
    reviewed, failed = set(), set()
    for f in after_findings or ():
        if not isinstance(f, dict) or f.get("status") not in ("FAIL", "REVIEW"):
            reasons.add("Some observations on the repaired page are unknown.")
            continue
        failure = f["status"] == "FAIL"
        placeholder = not failure and _is_placeholder_finding(f)
        if failure:
            after_rules.add(f["rule"])
        elif placeholder and f["rule"] not in before_rules:
            continue
        for key in _occurrence_keys(f):
            (failed if failure else reviewed).add(_site(key))
            if previous := before.get(key):
                previous.pop()
                if failure:
                    remaining.append(_compact_finding(f, key[2]))
            elif failure:
                regressions.append(_compact_finding(f, key[2]))
            elif not placeholder:
                new_reviews.append(_compact_finding(f, key[2]))

    fixed, unverified, fixed_reviews = [], [], []
    for key, unmatched in before.items():
        if not unmatched:
            continue
        if key[-2] == "FAIL":
            bucket = unverified if reasons or _site(key) in reviewed else fixed
        elif not reasons and _site(key) not in failed:
            bucket = fixed_reviews
        else:
            continue
        bucket.extend(_compact_finding(f, key[2]) for f in unmatched)
    if unverified and not reasons:
        reasons.add("A previous failure now needs review instead of a conclusive measurement.")

    before_cnt = len(fixed) + len(unverified) + len(remaining)
    after_cnt = len(remaining) + len(regressions)
    if regressions:
        verdict = "regressed"
    elif reasons and (not after_cnt or unverified):
        verdict = "incomplete"
    elif not after_cnt:
        verdict = "converged" if before_cnt else "clean"
    else:
        verdict = "progressed" if fixed else "unchanged"

    if attempt >= 2 and verdict in ("unchanged", "regressed"):
        premise_check: dict[str, Any] = {
            "triggered": True,
            "attempt": attempt,
            "stuck_rules": sorted(after_rules),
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
        "no_regressions": not (regressions or reasons),
        "incomplete_reasons": sorted(reasons),
        "attempt": attempt,
        "premise_check": premise_check,
        "before_fail_count": before_cnt,
        "after_fail_count": after_cnt,
        "before_rules": sorted(before_rules),
        "after_rules": sorted(after_rules),
        "fixed_rules": sorted(before_rules - after_rules - {f["rule"] for f in unverified}),
        "regressed_rules": sorted({f["rule"] for f in regressions}),
        "fixed_fails": fixed,
        "unverified_fails": unverified,
        "remaining_fails": remaining,
        "regressions": regressions,
        "fixed_reviews": fixed_reviews,
        "review_regressions": new_reviews,
    }


def _coverage_gaps(before_page, before_ui, page, ui, *, pixels, steps_hash):
    if before_page is not None:
        if not _complete(page):
            yield "Page measurements are incomplete."
        version = before_page.get("version") or {}
        mode = version.get("mode")
        if version.get("steps") and version["steps"] != steps_hash:
            yield "The previous audit's interaction steps were not repeated."
        if bool(before_page.get("live") or mode == "live") != bool(page.get("live")):
            yield "The before and after reports use different static/live checks."
        if before_page.get("states") and before_page["states"] != page.get("states"):
            yield "The same live states were not exercised."
        if not set(before_page.get("live_rules", ())).issubset(page.get("live_rules", ())):
            yield "Some previous live checks were not exercised."
        previous = before_page.get("counts") or {}
        measured = page.get("counts") or {}
        if any(previous.get(k) and not measured.get(k) for k in ("text_runs", "targets")):
            yield "A previously sampled class of text or controls is now unmeasured."
        if not pixels and not page.get("live"):
            if mode == "pixels" or (before_page.get("observations") or {}).get("pixel_runs"):
                yield "The previous pixel check was not repeated."
    if before_ui is not None:
        if not _complete(ui):
            yield "The previous UI checks are missing or incomplete."
            return
        previous = before_ui.get("stats") or {}
        states = (before_ui.get("reachability") or {}).get("reachable_states", ())
        if not set(states).issubset(ui["reachability"]["reachable_states"]) or any(
            previous.get(k, 0) > ui["stats"][k] for k in ("snapshots", "transitions", "intents", "journeys")
        ):
            yield "The UI audit did not cover the previous states, transitions, intents or journeys."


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
    if before_target is not None:
        before_target = str(before_target)
        include_page, looks, ax = True, (), False
    else:
        prior, prior_page, prior_ui = _before_evidence(before_report)
        include_page = prior_page is not None
        include_ui = include_ui and prior_ui is not None
        ax = "ax_tree" in (before_report.get("observations") or {})
        scope = (before_report.get("deduction") or {}).get("scope_closure") or {}
        looks = scope.get("active_looks") or tuple(row["id"] for row in before_report.get("looks", ()) if row.get("claim"))
    if not include_ui and (intents_path or explore):
        raise ValueError("intents_path and exploration require UI checks in both reports")

    async def run():
        bundle = catalog.load_bundle("default")
        bounds = pagecheck.limits(bundle["catalog"][0]["targets"])
        adopted_ids = frozenset(bundle["by_rule"]) if include_ui else None
        steps_hash = None
        if steps_path and before_report is not None and (before_report.get("version") or {}).get("steps"):
            data = pagecheck.local_path(Path(steps_path), (".yaml", ".yml")).read_bytes()
            steps = livecheck.parse_steps(data)
            steps_hash = sha256(data).hexdigest()
        else:
            steps = livecheck.load_steps(steps_path) if steps_path else ()
        intents_doc = ui_model.load_json_or_yaml(Path(intents_path)) if intents_path else None
        async with _browser(live=live, targets=(target, before_target)) as browser:
            async def measure(path):
                return await _measure_target_async(
                    browser, path, root, bounds, adopted_ids, include_page=include_page, include_ui=include_ui,
                    live=live, steps=steps, explore=explore, max_states=max_states, intents_doc=intents_doc,
                    pixels=pixels, looks=looks, ax=ax,
                )

            if before_target is not None:
                old_page, old_ui = await measure(before_target)
                rows = _findings(old_page, old_ui)
                if not include_ui:
                    old_ui = None
            else:
                rows, old_page, old_ui = prior, prior_page, prior_ui
            page, ui = await measure(target)
            return compare_fix_findings(
                rows, _findings(page, ui), attempt=attempt,
                incomplete_reasons=_coverage_gaps(old_page, old_ui, page, ui, pixels=pixels, steps_hash=steps_hash),
            )

    if include_page or include_ui:
        with chrome.wait_for_turn():
            diff = asyncio.run(run())
    else:
        diff = compare_fix_findings(prior, None, attempt=attempt, incomplete_reasons=("UI checks were excluded.",))
    return {
        "schema_version": "verify-fix/1",
        "target": target,
        "before_source": before_target if before_target is not None else "report",
        **diff,
        "epistemic_boundary": (
            "Per Constitution A1.1/A7.3, verify-fix confirms automated fault reduction and absence of "
            "automated regressions only. It does not substitute for independent blind verification "
            "or human comprehension testing."
        ),
    }
