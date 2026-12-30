"""Remeasure the reviewed changes in each web-example directory and publish the evidence."""
from __future__ import annotations

import asyncio
from collections import Counter
from datetime import datetime, timezone
from functools import partial
import json
from pathlib import Path
import sys

import yaml
from playwright.async_api import async_playwright

TOOLS_DIR = Path(__file__).resolve().parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import autofix  # noqa: E402
import calculus  # noqa: E402
import catalog  # noqa: E402
import chrome  # noqa: E402
import ci_report  # noqa: E402
import measurement  # noqa: E402
import ontology  # noqa: E402
import pagecheck  # noqa: E402
import preview_capture  # noqa: E402
import repair_visual  # noqa: E402


ROOT = TOOLS_DIR.parent
WEB_EXAMPLE = ROOT / "web-example"
_MAX_SHOT_HEIGHT = 4800

TARGETS: tuple[tuple[str, str, str], ...] = (
    ("ai-slop-demo", "NovaPulse AI (specimen)", str(WEB_EXAMPLE / "ai-slop-demo" / "index.html")),
    ("pypi", "PyPI", "https://pypi.org/"),
    ("eff", "EFF", "https://www.eff.org/"),
    ("git-scm", "Git", "https://git-scm.com/"),
    ("sqlite", "SQLite", "https://sqlite.org/"),
    ("hacker-news", "Hacker News", "https://news.ycombinator.com/"),
    ("gov-uk", "GOV.UK", "https://www.gov.uk/"),
)


def _require_verification(authored: list[dict], before: dict, after: dict, capture: dict | None) -> None:
    """Fail publication, not historical report rendering, if a reviewed step lacks evidence."""
    if not authored:
        return
    themes = {
        scheme for page in (before, after)
        for scheme in page.get("samples", {}).get("initial", {}).get("text", ())
    }
    visuals = (capture or {}).get("visuals")
    if not repair_visual.complete({"initial": visuals}) or not themes.issubset(visuals):
        raise ValueError("Incomplete original-to-preview screenshot comparison")
    themes.update(visuals)
    for action in authored:
        check = action.get("verification")
        if (not isinstance(check, dict) or check.get("regressions") != []
                or any(ci_report._step_counts(check.get(side)) is None for side in ("before", "after"))
                or not repair_visual.complete({"initial": check.get("visuals")})
                or not themes.issubset(check["visuals"])):
            raise ValueError(f"Missing or unsuccessful verification for reviewed change: {action['rule']}")


def _compact_report(report: dict, diag: dict, af_res: dict, target_url: str, *, site_name: str) -> dict:
    strip = {"observations", "_screenshot", "_screenshot_size", "_screenshot_mime"}
    out = {k: v for k, v in report.items() if k not in strip}
    out["target"] = target_url
    out["site_name"] = site_name
    fail_n = int((report.get("counts") or {}).get("FAIL", 0))
    deduction = diag.get("deduction", {})
    verdict = deduction.get("overall_verdict") or deduction.get("verdict") or "unverified"
    out["verdict"] = "failed" if fail_n > 0 else verdict
    out["diagnosis"] = diag
    out["measurement"] = report.get("measurement") or measurement.summarize(report)
    after = af_res["after_report"]
    authored = [a for a in af_res["actions"] if a.get("source") == "llm"]
    _require_verification(authored, report, after, af_res.get("capture"))
    saved_after = {k: after[k] for k in ("scope", "counts", "findings", "names", "settings", "samples") if k in after}
    saved_after["measurement"] = after.get("measurement") or measurement.summarize(after)
    preview = {
        "delta": af_res["delta"],
        "after_report": saved_after,
        "remeasured": af_res.get("remeasured", []),
        "action_count": len(af_res["actions"]),
        "authored_changes": authored,
        "mechanical_changes": [a for a in af_res["actions"] if a.get("source") != "llm"],
        "rejected_changes": af_res.get("rejected", []),
        "screenshot_size": af_res["before_size"],
        "after_screenshot_size": af_res["after_size"],
        "screenshot_mime": af_res["screenshot_mime"],
    }
    if "capture" in af_res:
        preview["capture"] = af_res["capture"]
    # Two different files justify showing the curtain, not claiming an edit is visible.
    if af_res.get("before_screenshot") and af_res.get("after_screenshot"):
        preview["screenshots_differ"] = not ci_report._same_capture(
            af_res["before_screenshot"], af_res["after_screenshot"]
        )
    out["autofix"] = preview
    return out


def _compact_snapshot(report: dict) -> dict:
    """Trim a published web example without changing the source report or its diagnosis."""
    out = report.copy()
    diagnosis = report["diagnosis"]
    deduction = diagnosis.get("deduction", {})
    findings = report["findings"]
    nested = deduction.get("findings")
    # Live reports share the list. For saved reports, distinguish JSON booleans from numbers.
    if nested is not None and (
        nested is findings or json.dumps(nested, sort_keys=True) == json.dumps(findings, sort_keys=True)
    ):
        deduction = {k: v for k, v in deduction.items() if k != "findings"}
        out["diagnosis"] = diagnosis | {"deduction": deduction}

    preview = report["autofix"]
    groups = (
        findings, deduction.get("findings", ()), preview["after_report"].get("findings", ()),
        preview["authored_changes"], preview.get("mechanical_changes", ()), preview["rejected_changes"],
    )
    used = {row.get("rule") for group in groups for row in group}
    used.update(deduction.get("rule_truths", ()))
    used.update(deduction.get("compromised_downstream", ()))
    used.update(probe["target_rule"] for probe in diagnosis.get("analogy", {}).get("analogical_probes", ()))
    out["rules"] = {rid: meta for rid, meta in report["rules"].items() if rid in used}
    return out


async def _generate_one(
    browser, slug: str, site_name: str, target: str, bounds: dict, ont_data: dict, rules_meta: dict,
) -> None:
    out_dir = WEB_EXAMPLE / slug
    proposals = yaml.safe_load((out_dir / "fixes.yaml").read_text(encoding="utf-8"))
    if not isinstance(proposals, list):
        raise ValueError(f"Expected a list of reviewed changes in {slug}/fixes.yaml")
    source = pagecheck._source(target, None)
    collected = datetime.now(timezone.utc).isoformat(timespec="seconds")
    target_url = target if target.startswith("http") else f"web-example/{slug}/index.html"
    settings = measurement.settings(pixels=True)
    af_res = await autofix.run_before_after_async(
        browser,
        source,
        bounds,
        pixels=settings["pixels"],
        ax=settings["ax"],
        full_page=True,
        max_shot_height=_MAX_SHOT_HEIGHT,
        shot_format="webp",
        keyboard=True,
        proposals=proposals,
        archive=partial(preview_capture.collect, slug=slug, collected=collected),
    )
    before = af_res["before_report"]
    after = af_res["after_report"]
    before["settings"] = after["settings"] = settings
    before["measurement"] = measurement.summarize(before)
    if after is not before:
        after["measurement"] = measurement.summarize(after)

    diag = calculus.diagnose(ont_data, findings=before.get("findings") or (), check_result=before)
    before = before | {"diagnosis": diag}
    compact = _compact_report(before, diag, af_res, target_url, site_name=site_name)
    compact["rules"] = rules_meta
    preview = compact["autofix"]

    html_out = ci_report.render_html_report(
        before,
        target_url,
        screenshot_b64=af_res["before_screenshot"],
        screenshot_size=af_res["before_size"],
        screenshot_mime=af_res["screenshot_mime"],
        rules_meta=rules_meta,
        after_report=after,
        after_screenshot_b64=af_res["after_screenshot"],
        after_screenshot_size=af_res["after_size"],
        autofix_meta={"archive": True, "patch_css": af_res["patch_css"], "actions": af_res["actions"],
                      "author": "llm" if preview["authored_changes"] else "mechanical",
                      "rejected": preview["rejected_changes"], "remeasured": preview["remeasured"],
                      "capture": preview["capture"], "dark_screenshots": af_res["dark_screenshots"]},
    )

    html_path = out_dir / "report.html"
    json_path = out_dir / "report.json"
    html_path.write_text(html_out, encoding="utf-8", newline="\n")

    json_path.write_text(
        json.dumps(_compact_snapshot(compact), separators=(",", ":"), ensure_ascii=False, allow_nan=False) + "\n",
        encoding="utf-8", newline="\n",
    )

    for rejected in preview["rejected_changes"]:
        print(f"  Not applied: {rejected['rule']}: {rejected['reason']}", flush=True)
    d = af_res["delta"]
    counts = before.get("counts") or {}
    size = af_res["before_size"]
    dimensions = f"{size[0]}x{size[1]}" if size else "original screenshot unavailable"
    remaining = Counter()
    for finding in after.get("findings") or ():
        label = f"{finding.get('status')}:{finding.get('rule')}"
        reason = finding.get("audit") or finding.get("reason")
        remaining[f"{label}({reason})" if reason else label] += 1
    print(
        f"  Saved {slug} ({compact['measurement']['status']}): {d['fail_before']}F/{d['review_before']}R/{d['unknown_before']}U "
        f"-> {d['fail_after']}F/{d['review_after']}R/{d['unknown_after']}U | {dimensions} "
        f"| html={html_path.stat().st_size / 1024:.1f}KB json={json_path.stat().st_size / 1024:.1f}KB\n"
        f"  text_runs={counts.get('text_runs')} coverage={counts.get('text_coverage')} "
        f"| targets={counts.get('targets')} coverage={counts.get('target_coverage')}\n"
        f"  rules_no_longer_observed={json.dumps(d['resolved_rules'])} remaining={json.dumps(remaining)}",
        flush=True,
    )


async def main() -> int:
    ont_data = ontology.load_ontology()
    rules_meta = {
        rid: {key: rule.get(key) for key in ("title", "level", "tier", "axiom")}
        for rid, rule in ont_data["entities"]["rules"].items()
    }
    bounds = pagecheck.limits(catalog.load(catalog.PROFILES / "default.yaml")["targets"], touch=False)

    generated = 0
    playwright = await async_playwright().start()
    browser = None
    try:
        browser = await chrome.launch(playwright, offline=True)
        for slug, site_name, target in TARGETS:
            print(f"Generating {slug} ({site_name}) ...", flush=True)
            try:
                await _generate_one(browser, slug, site_name, target, bounds, ont_data, rules_meta)
                generated += 1
            except Exception as exc:
                print(f"  ERROR {slug}: {exc}", flush=True)
    finally:
        await chrome.close_async(browser, playwright)

    print(f"Generated {generated}/{len(TARGETS)} reports.")
    return 0 if generated == len(TARGETS) else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
