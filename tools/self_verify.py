"""Closed-loop self-verification gate across formal ontology, public surfaces, live exploration, and repair convergence."""
from __future__ import annotations

import asyncio
import math
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

import benchmark
import catalog
import chrome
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
  input { min-height: 44px; padding: 8px; border: 1px solid #1a1f24; display: block; margin-top: 12px; }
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
      <input type="text" placeholder="Display name" aria-describedby="missing-account-hint">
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
  label { display: block; margin-top: 12px; margin-bottom: 4px; }
  input { font: inherit; min-height: 44px; padding: 8px; border: 1px solid #1a1f24; display: block; margin-bottom: 12px; width: 100%; box-sizing: border-box; }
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
      <label for="display-name">Display name</label>
      <input id="display-name" name="display-name" type="text" autocomplete="name" aria-describedby="display-name-hint">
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


def _sanitize_json(value: Any) -> Any:
    if isinstance(value, float):
        return None if not math.isfinite(value) else value
    if isinstance(value, dict):
        return {k: _sanitize_json(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_sanitize_json(v) for v in value]
    return value


def _compact_fail(finding: dict) -> dict[str, Any]:
    return {
        "rule": finding.get("rule"),
        "audit": finding.get("audit"),
        "where": finding.get("where"),
        "observed": finding.get("observed"),
        "next": finding.get("next"),
    }


def partition_waived_fails(
    page_rel: str,
    findings: list[dict] | tuple[dict, ...],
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
        matched_idx = None
        for idx, spec in enumerate(KNOWN_SPECIMENS):
            if used[idx] >= spec["max_count"]:
                continue
            if spec["page"] != norm_page:
                continue
            if spec["rule"] != f.get("rule"):
                continue
            if "observed" in spec and spec["observed"] != f.get("observed"):
                continue
            if "foreground" in spec and spec["foreground"] != f.get("foreground"):
                continue
            matched_idx = idx
            break
        if matched_idx is not None:
            used[matched_idx] += 1
            entry = dict(f)
            entry["waiver_reason"] = KNOWN_SPECIMENS[matched_idx]["reason"]
            if names and f.get("where") in names:
                entry["where_label"] = names[f["where"]]
            waived.append(entry)
        else:
            unwaived.append(f)
    return unwaived, waived


async def _inspect_page_shared(
    browser,
    target: Path,
    repo_root: Path | None,
    bounds: dict,
    *,
    pixels: bool = False,
    timeout_s: float = 240.0,
) -> dict:
    kept = list(browser.contexts)
    try:
        return await asyncio.wait_for(
            pagecheck._inspect(
                browser,
                pagecheck._source(str(target), str(repo_root) if repo_root is not None else None),
                bounds,
                pixels=pixels,
            ),
            timeout=timeout_s,
        )
    finally:
        for ctx in list(browser.contexts):
            if ctx not in kept:
                await chrome.close_async(context=ctx)


async def _audit_html_combined_async(
    browser, html_path: Path, bounds: dict, adopted_ids: frozenset[str]
) -> list[dict]:
    pc = await _inspect_page_shared(browser, html_path, None, bounds, pixels=False, timeout_s=120.0)
    snaps, _ = await ui_extract._extract_async(str(html_path), browser=browser)
    ui_rep = ui_model.audit_ui_model(snaps, adopted_rules=adopted_ids)
    ui_model.require_valid_audit(ui_rep)
    combined = list(pc.get("findings") or ()) + list(ui_rep.get("findings") or ())
    return [f for f in combined if f.get("status") == "FAIL"]


async def _run_repair_convergence_async(
    bounds: dict, adopted_ids: frozenset[str], *, browser=None
) -> dict[str, Any]:
    """Verify a deterministic 9-fault Flawed -> Diagnose -> Repair -> 0-FAIL convergence loop."""
    from playwright.async_api import async_playwright

    owns_browser = browser is None
    playwright = None
    try:
        if owns_browser:
            playwright = await async_playwright().start()
            browser = await chrome.launch(playwright, offline=True)
        with TemporaryDirectory(prefix="dv-converge-") as tmp:
            page = Path(tmp) / "specimen.html"
            page.write_text(_FLAWED_CONVERGENCE_HTML, encoding="utf-8")
            initial_fails = await _audit_html_combined_async(browser, page, bounds, adopted_ids)
            initial_rules = sorted({f["rule"] for f in initial_fails if f.get("rule")})
            missing_seeded = [r for r in _CONVERGENCE_SEEDED_RULES if r not in initial_rules]
            all_have_next = all(isinstance(f.get("next"), str) and f["next"].strip() for f in initial_fails)

            page.write_text(_REPAIRED_CONVERGENCE_HTML, encoding="utf-8")
            repaired_fails = await _audit_html_combined_async(browser, page, bounds, adopted_ids)
            repaired_rules = sorted({f["rule"] for f in repaired_fails if f.get("rule")})
    finally:
        if owns_browser:
            await chrome.close_async(browser, playwright)

    converged = (
        len(initial_fails) > 0
        and not missing_seeded
        and all_have_next
        and len(repaired_fails) == 0
    )
    out = {
        "passed": converged,
        "converged": converged,
        "seeded_rules": list(_CONVERGENCE_SEEDED_RULES),
        "missing_seeded_rules": missing_seeded,
        "all_initial_have_next": all_have_next,
        "initial_fail_count": len(initial_fails),
        "initial_failed_rules": initial_rules,
        "repaired_fail_count": len(repaired_fails),
        "repaired_failed_rules": repaired_rules,
        "repaired_fails": [_compact_fail(f) for f in repaired_fails],
    }
    return out


def run_repair_convergence_loop(profile: dict, adopted_ids: frozenset[str]) -> dict[str, Any]:
    """Sync wrapper for the deterministic 9-fault Flawed -> Diagnose -> Repair -> 0-FAIL convergence loop."""
    bounds = pagecheck.limits(profile["targets"])
    chrome.wait_for_turn()
    return asyncio.run(_run_repair_convergence_async(bounds, adopted_ids))


def _check_formal_ontology(root: Path) -> dict[str, Any]:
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
    from playwright.async_api import async_playwright

    # Loop 1: Formal ontology & self_intents validation.
    formal_loop, intents_doc = _check_formal_ontology(repo_root)

    playwright = browser = None
    try:
        playwright = await async_playwright().start()
        browser = await chrome.launch(playwright, offline=True)

        # Loop 2: All 8 public surfaces (pagecheck [+pixels] + ui_model + cross-page self_intents).
        surface_rows: list[dict[str, Any]] = []
        snapshots: list[dict[str, Any]] = []
        total_unwaived = 0
        total_waived = 0
        total_ai_slop = 0
        ai_slop_details: list[dict[str, Any]] = []
        for state_id, rel in SELF_PAGES:
            target = repo_root / rel
            if not target.is_file():
                surface_rows.append({
                    "state_id": state_id,
                    "page": rel,
                    "passed": False,
                    "error": f"Missing file: {rel}",
                    "unwaived_fails": 1,
                    "waived_specimens": 0,
                    "ai_slop_findings": 0,
                    "pagecheck_reviews": 0,
                    "ui_reviews": 0,
                    "details": [],
                })
                total_unwaived += 1
                continue

            timeout_s = 360.0 if rel == "views/examples.html" else 240.0
            pc = await _inspect_page_shared(
                browser, target, repo_root, bounds, pixels=pixels, timeout_s=timeout_s,
            )
            pc_findings = pc.get("findings") or ()
            pc_unwaived, pc_waived = partition_waived_fails(rel, pc_findings, pc.get("names"))
            pc_reviews = sum(1 for f in pc_findings if f.get("status") == "REVIEW")

            snaps, _ = await ui_extract._extract_async(str(target), root=str(repo_root), browser=browser)
            snap = snaps[0]
            snap["state_id"] = state_id
            snapshots.append(snap)
            ui_rep = ui_model.audit_ui_model([snap], adopted_rules=adopted_ids)
            ui_model.require_valid_audit(ui_rep)
            ui_findings = ui_rep.get("findings") or ()
            ui_unwaived, ui_waived = partition_waived_fails(rel, ui_findings)
            ui_reviews = sum(1 for f in ui_findings if f.get("status") == "REVIEW")

            page_slop = [f for f in (*pc_findings, *ui_findings) if _is_ai_slop_finding(f)]
            total_ai_slop += len(page_slop)
            for f in page_slop:
                ai_slop_details.append({
                    "page": rel,
                    "status": f.get("status"),
                    "rule": f.get("rule"),
                    "audit": f.get("audit"),
                    "where": f.get("where"),
                    "observed": f.get("observed"),
                    "next": f.get("next"),
                })

            unwaived = pc_unwaived + ui_unwaived
            waived = pc_waived + ui_waived
            total_unwaived += len(unwaived)
            total_waived += len(waived)
            surface_rows.append({
                "state_id": state_id,
                "page": rel,
                "passed": len(unwaived) == 0 and len(page_slop) == 0,
                "unwaived_fails": len(unwaived),
                "waived_specimens": len(waived),
                "ai_slop_findings": len(page_slop),
                "pagecheck_reviews": pc_reviews,
                "ui_reviews": ui_reviews,
                "waived": [_compact_fail(f) | {"waiver_reason": f["waiver_reason"]} for f in waived],
                "details": [_compact_fail(f) for f in unwaived],
            })

        cross_rep = ui_model.audit_ui_model(snapshots, intents=intents_doc, adopted_rules=adopted_ids)
        ui_model.require_valid_audit(cross_rep)
        cross_findings = cross_rep.get("findings") or ()
        unresolved = [f for f in cross_findings if f.get("audit") == "unresolved-touchpoint"]
        cross_slop = [
            f for f in cross_findings
            if f.get("audit") == "cross-view-nav-drift" and _is_ai_slop_finding(f)
        ]
        total_ai_slop += len(cross_slop)
        for f in cross_slop:
            ai_slop_details.append({
                "page": "cross-page",
                "status": f.get("status"),
                "rule": f.get("rule"),
                "audit": f.get("audit"),
                "where": f.get("where"),
                "observed": f.get("observed"),
                "next": f.get("next"),
            })
        surface_passed = (
            total_unwaived == 0
            and total_ai_slop == 0
            and len(unresolved) == 0
            and all(r["passed"] for r in surface_rows)
        )
        surface_loop = {
            "passed": surface_passed,
            "pixels_enabled": pixels,
            "pages_checked": len(snapshots),
            "unwaived_fails": total_unwaived,
            "waived_specimens": total_waived,
            "ai_slop_findings": total_ai_slop,
            "ai_slop_details": ai_slop_details,
            "unresolved_touchpoints": len(unresolved),
            "unresolved_details": [_compact_fail(f) for f in unresolved],
            "pages": surface_rows,
        }

        # Loop 3: Live probes + autonomous BFS state exploration.
        if live_explore:
            live_rows: list[dict[str, Any]] = []
            live_unwaived_total = 0
            live_waived_total = 0
            live_ai_slop_total = 0
            total_states = 0
            total_transitions = 0
            for rel in LIVE_EXPLORE_PAGES:
                target = repo_root / rel
                lc = await livecheck._inspect_live_async(
                    str(target), bounds, root=str(repo_root), browser=browser,
                )
                lc_findings = lc.get("findings") or ()
                lc_unwaived, lc_waived = partition_waived_fails(rel, lc_findings, lc.get("names"))
                snaps, beh = await ui_extract._extract_async(
                    str(target), root=str(repo_root), live=True, explore=True, max_states=max_states, browser=browser,
                )
                ex_rep = ui_model.audit_ui_model(snaps, behavior=beh, adopted_rules=adopted_ids)
                ui_model.require_valid_audit(ex_rep)
                ex_findings = ex_rep.get("findings") or ()
                ex_unwaived, ex_waived = partition_waived_fails(rel, ex_findings)
                page_slop = [f for f in (*lc_findings, *ex_findings) if _is_ai_slop_finding(f)]
                live_ai_slop_total += len(page_slop)
                unwaived = lc_unwaived + ex_unwaived
                waived = lc_waived + ex_waived
                tr_count = len((beh or {}).get("transitions") or ())
                live_unwaived_total += len(unwaived)
                live_waived_total += len(waived)
                total_states += len(snaps)
                total_transitions += tr_count
                live_rows.append({
                    "page": rel,
                    "passed": len(unwaived) == 0 and len(page_slop) == 0,
                    "states_explored": len(snaps),
                    "transitions_explored": tr_count,
                    "unwaived_fails": len(unwaived),
                    "waived_specimens": len(waived),
                    "ai_slop_findings": len(page_slop),
                    "details": [_compact_fail(f) for f in unwaived],
                })
            live_loop = {
                "enabled": True,
                "passed": live_unwaived_total == 0 and live_ai_slop_total == 0,
                "max_states": max_states,
                "states_explored": total_states,
                "transitions_explored": total_transitions,
                "unwaived_fails": live_unwaived_total,
                "waived_specimens": live_waived_total,
                "ai_slop_findings": live_ai_slop_total,
                "pages": live_rows,
            }
        else:
            live_loop = {
                "enabled": False,
                "passed": True,
                "max_states": max_states,
                "states_explored": 0,
                "transitions_explored": 0,
                "unwaived_fails": 0,
                "waived_specimens": 0,
                "ai_slop_findings": 0,
                "pages": [],
            }

        # Loop 4: Deterministic repair convergence loop.
        convergence_loop = await _run_repair_convergence_async(bounds, adopted_ids, browser=browser)

        # Loop 5 (optional): Held-out Gate #4 calibration benchmark.
        if with_benchmark:
            bench_res = await benchmark._run_benchmark_async(include_ui=True, browser=browser)
            bench_loop: dict[str, Any] = {
                "enabled": True,
                "passed": bool(bench_res["passed"]),
                "corpus_size": bench_res["corpus_size"],
                "aggregate": bench_res["aggregate"],
                "gate4": bench_res["gate4"],
                "regressions": bench_res["regressions"],
            }
        else:
            bench_loop = {"enabled": False, "passed": True}
    finally:
        await chrome.close_async(browser, playwright)

    all_passed = (
        formal_loop["passed"]
        and surface_loop["passed"]
        and live_loop["passed"]
        and convergence_loop["passed"]
        and bench_loop["passed"]
    )
    return _sanitize_json({
        "schema_version": "self-verify/1",
        "passed": all_passed,
        "loops": {
            "formal_ontology": formal_loop,
            "surface_audit": surface_loop,
            "live_explore": live_loop,
            "repair_convergence": convergence_loop,
            "gate4_benchmark": bench_loop,
        },
        "epistemic_boundary": EPISTEMIC_BOUNDARY,
    })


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
    chrome.wait_for_turn()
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
    if finding.get("rule") == "state-focus-visible" and finding.get("observed") == "keyboard interaction not exercised":
        return True
    if finding.get("rule") == "color-contrast" and finding.get("reason") == "skipped":
        return True
    return False


def _finding_key(finding: dict) -> tuple[str, str, str]:
    return (
        str(finding.get("rule") or ""),
        str(finding.get("audit") or ""),
        str(finding.get("where") or ""),
    )


def _extract_findings_from_report(report: dict) -> list[dict]:
    """Extract normalized findings from check, diagnose, ui, audit, or raw {findings} reports."""
    if not isinstance(report, dict):
        raise ValueError("before_report must be a JSON object")
    # A diagnosis already carries the merged observations, including the UI rows.
    diagnosis = report.get("diagnosis", report)
    if not isinstance(diagnosis, dict):
        raise ValueError("before_report diagnosis must be a JSON object")
    deduction = diagnosis.get("deduction")
    if isinstance(deduction, dict) and isinstance(deduction.get("findings"), list):
        findings = deduction["findings"]
    else:
        findings = report.get("findings")
        ui = diagnosis.get("ui_audit") or report.get("ui")
        if isinstance(ui, dict) and isinstance(ui.get("findings"), list):
            findings = [*findings, *ui["findings"]] if isinstance(findings, list) else ui["findings"]
        if findings is None and isinstance(report.get("rules"), list):
            findings = []
            for section in ("rules", "outside_failures"):
                for row in report.get(section, ()):
                    if not isinstance(row, dict) or not isinstance(row.get("findings"), list):
                        raise ValueError("before_report audit rows must contain measured findings")
                    findings.extend(row["findings"])
    if not isinstance(findings, list) or not all(isinstance(f, dict) for f in findings):
        raise ValueError("before_report must contain measured findings or audit rules")
    return findings


def compare_fix_findings(before_findings, after_findings, *, attempt: int = 1) -> dict[str, Any]:
    """Compare before/after findings to detect fixed faults, remaining faults, and regressions."""
    if not isinstance(attempt, int) or isinstance(attempt, bool) or attempt < 1:
        raise ValueError("attempt must be an integer >= 1")
    def _index(seq, status: str) -> dict[tuple[str, str, str], dict]:
        idx: dict[tuple[str, str, str], dict] = {}
        for f in seq or ():
            if not isinstance(f, dict) or f.get("status") != status or _is_placeholder_finding(f):
                continue
            key = _finding_key(f)
            if key not in idx:
                idx[key] = f
        return idx

    b_fail = _index(before_findings, "FAIL")
    a_fail = _index(after_findings, "FAIL")
    b_rev = _index(before_findings, "REVIEW")
    a_rev = _index(after_findings, "REVIEW")

    fixed_keys = sorted(set(b_fail) - set(a_fail))
    rem_keys = sorted(set(b_fail) & set(a_fail))
    reg_keys = sorted(set(a_fail) - set(b_fail))
    fixed_rev_keys = sorted(set(b_rev) - set(a_rev))
    reg_rev_keys = sorted(set(a_rev) - set(b_rev))

    before_cnt = len(b_fail)
    after_cnt = len(a_fail)
    no_regressions = len(reg_keys) == 0
    converged = after_cnt == 0 and no_regressions

    if before_cnt == 0 and after_cnt == 0:
        verdict = "clean"
    elif before_cnt > 0 and after_cnt == 0:
        verdict = "converged"
    elif not no_regressions:
        verdict = "regressed"
    elif after_cnt < before_cnt:
        verdict = "progressed"
    else:
        verdict = "unchanged"

    if attempt >= 2 and verdict in ("unchanged", "regressed"):
        premise_check: dict[str, Any] = {
            "triggered": True,
            "attempt": attempt,
            "stuck_rules": sorted({k[0] for k in a_fail}),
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
        "converged": converged,
        "no_regressions": no_regressions,
        "attempt": attempt,
        "premise_check": premise_check,
        "before_fail_count": before_cnt,
        "after_fail_count": after_cnt,
        "before_rules": sorted({k[0] for k in b_fail}),
        "after_rules": sorted({k[0] for k in a_fail}),
        "fixed_rules": sorted({k[0] for k in fixed_keys}),
        "regressed_rules": sorted({k[0] for k in reg_keys}),
        "fixed_fails": [_compact_fail(b_fail[k]) for k in fixed_keys],
        "remaining_fails": [_compact_fail(a_fail[k]) for k in rem_keys],
        "regressions": [_compact_fail(a_fail[k]) for k in reg_keys],
        "fixed_reviews": [_compact_fail(b_rev[k]) for k in fixed_rev_keys],
        "review_regressions": [_compact_fail(a_rev[k]) for k in reg_rev_keys],
    }


async def _measure_target_findings_async(
    browser,
    target: str,
    root: str | None,
    bounds: dict,
    adopted_ids: frozenset[str],
    *,
    pixels: bool = False,
    live: bool = False,
    steps: list[dict] = (),
    explore: bool = False,
    max_states: int = 8,
    include_ui: bool = True,
    intents_doc: dict | None = None,
) -> list[dict]:
    if live:
        measured = await livecheck._inspect_live_async(
            target, bounds, root=root, steps=steps, browser=browser,
        )
    else:
        target_path = Path(target)
        repo_root = Path(root).resolve() if root is not None else None
        measured = await _inspect_page_shared(
            browser, target_path, repo_root, bounds, pixels=pixels, timeout_s=120.0,
        )
    findings = list(measured.get("findings") or ())
    if include_ui:
        snaps, beh = await ui_extract._extract_async(
            target,
            root=root,
            live=live,
            steps=steps,
            explore=explore,
            max_states=max_states,
            browser=browser,
        )
        ui_rep = ui_model.audit_ui_model(
            snaps, behavior=beh, intents=intents_doc, adopted_rules=adopted_ids,
        )
        ui_model.require_valid_audit(ui_rep)
        findings.extend(ui_rep.get("findings") or ())
    return findings


async def _run_verify_fix_async(
    target: str,
    *,
    before_report: dict | None,
    before_target: str | None,
    root: str | None,
    bounds: dict,
    adopted_ids: frozenset[str],
    pixels: bool,
    live: bool,
    steps: list[dict],
    explore: bool,
    max_states: int,
    include_ui: bool,
    intents_doc: dict | None,
    attempt: int = 1,
) -> dict[str, Any]:
    from playwright.async_api import async_playwright

    playwright = browser = None
    try:
        playwright = await async_playwright().start()
        offline = not str(target).lower().startswith("https://")
        browser = await chrome.launch(playwright, offline=offline)
        if before_target is not None:
            before_findings = await _measure_target_findings_async(
                browser, before_target, root, bounds, adopted_ids,
                pixels=pixels, live=live, steps=steps, explore=explore,
                max_states=max_states, include_ui=include_ui, intents_doc=intents_doc,
            )
        else:
            before_findings = _extract_findings_from_report(before_report or {})
        after_findings = await _measure_target_findings_async(
            browser, target, root, bounds, adopted_ids,
            pixels=pixels, live=live, steps=steps, explore=explore,
            max_states=max_states, include_ui=include_ui, intents_doc=intents_doc,
        )
    finally:
        await chrome.close_async(browser, playwright)

    diff = compare_fix_findings(before_findings, after_findings, attempt=attempt)
    out = _sanitize_json({
        "schema_version": "verify-fix/1",
        "target": str(target),
        "before_source": str(before_target) if before_target is not None else "report",
        **diff,
        "epistemic_boundary": (
            "Per Constitution A1.1/A7.3, verify-fix confirms automated fault reduction and absence of "
            "automated regressions only. It does not substitute for independent blind verification "
            "or human comprehension testing."
        ),
    })
    return out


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
    if bool(before_report is not None) == bool(before_target is not None):
        raise ValueError("Provide exactly one of before_report or before_target.")
    if steps_path and not live:
        raise ValueError("steps_path requires live=True")
    if explore and not live:
        raise ValueError("explore requires live=True")
    if not isinstance(max_states, int) or isinstance(max_states, bool) or not (1 <= max_states <= 25):
        raise ValueError("max_states must be an integer between 1 and 25")

    bundle = catalog.load_bundle("default")
    profile = bundle["catalog"][0]
    bounds = pagecheck.limits(profile["targets"])
    adopted_ids = frozenset(bundle["by_rule"])
    steps = livecheck.load_steps(steps_path) if steps_path else []
    intents_doc = ui_model.load_json_or_yaml(Path(intents_path)) if intents_path else None
    chrome.wait_for_turn()
    return asyncio.run(_run_verify_fix_async(
        str(target),
        before_report=before_report,
        before_target=str(before_target) if before_target is not None else None,
        root=root,
        bounds=bounds,
        adopted_ids=adopted_ids,
        pixels=pixels,
        live=live,
        steps=steps,
        explore=explore,
        max_states=max_states,
        include_ui=include_ui,
        intents_doc=intents_doc,
        attempt=attempt,
    ))
